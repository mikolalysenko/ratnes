#!/usr/bin/env python3
"""Recompute every countable status figure in README.md, docs/comparison.md,
docs/properties.md, and docs/media/progress-dashboard.svg from the tree.

Usage:
    python3 tools/status.py           # print key<TAB>value lines
    python3 tools/status.py --check   # verify the four pages match the tree

Counting rules (matching tests/test_rules.py and README.md commit c9f2d4c):
- Source lines (`rt_lines`, `spec_lines`, `proof_lines`, `py_lines`, `md_lines`):
  raw newline count (`wc -l`, i.e. `data.count(b"\\n")`).
- Function count (`fns`): lines (with `//` comments stripped) matching
  `^\\s*(?:pub(?:\\([^)]*\\))?\\s+)?(?:const\\s+)?fn\\s+\\w+`.
- `#[partial]` count: lines matching `^\\s*#\\[partial\\]` (comments stripped).
- `ensures`: scanned in each function's header (after `fn <name>`'s parameter
  list and before the body `{` or `;`), skipping balanced `{...}` blocks of
  contract clauses (`requires`, `ensures`, `decreases`, `mutates`).
  `ensures_fns` is how many functions carry at least one `ensures` clause;
  `ensures_clauses` is the total number of `ensures` clauses.
- `UNPINNED`: occurrences of whole word `UNPINNED` in `.rt` files under each
  crate (`unpinned_antt` counts `.antt` files separately).
- Expectation verdicts (`tests/expected/{blargg,onscreen,pictures,accuracycoin}.txt`):
  first whitespace-separated token in column 2 (`pass`, `fail`, `unsupported`,
  `unreadable`). Judged = `pass + fail`.
- TASVideos NESAccuracyTests (156 rows): fetched verbatim from
  https://tasvideos.org/EmulatorResources/NESAccuracyTests (page last edited
  2026-09-15 16:13:49 UTC by carmiker; fetched 2026-12-20). All 156 rows live
  in `TASVIDEOS_ROWS` as `(category, row_name, targets, unmatched_reason)`,
  where `targets` is a tuple of `(expected_file, rom_path)` pairs or `None`.
  Rule for multi-ROM rows: a row counts as `pass` only if every listed ROM
  passes (otherwise `fail` if any fails, `unsupported` if any is unsupported,
  or `unmatched` if any is missing/unreadable). Detail-table category sizes:
  APU (40), CPU (50), Mapper (13), PPU/graphics (47), Misc (3), Demos (3).
"""

import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

EXPECTED_SUITES = ("blargg", "onscreen", "pictures", "accuracycoin", "audio")
VERDICT_SUITES = ("blargg", "onscreen", "pictures")
VERDICTS = ("pass", "fail", "unsupported", "unreadable")

FN_RE = re.compile(r"^(\s*)(?:pub(?:\([^)]*\))?\s+)?(?:const\s+)?fn\s+(\w+)")
PARTIAL_RE = re.compile(r"(?m)^\s*#\[partial\]")
UNPINNED_RE = re.compile(r"\bUNPINNED\b")
CONTRACT_KW_RE = re.compile(r"(requires|ensures|decreases|mutates)\b")
LABEL_RE = re.compile(r"\s+([A-Za-z_]\w*)\s*(?=\{)")
WS_TO_BRACE_RE = re.compile(r"\s*(?=\{)")
AXIOM_RE = re.compile(r"(?m)^\s*(?:axiom|postulate)\b")
PUB_THEOREM_RE = re.compile(r"(?m)^pub [A-Za-z0-9_-]+ :")

# Property suite groups summarised in docs/properties.md.
PROPERTY_SUITE_GROUPS = {
    "instr": ("instr_test-v5", "instr_test-v3", "nes_instr_test", "instr_misc", "instr_timing"),
    "cpu_misc": ("cpu_reset", "cpu_dummy_writes", "cpu_dummy_reads", "cpu_exec_space", "branch_timing_tests"),
    "cpu_interrupts": ("cpu_interrupts_v2",),
    "apu": ("apu_test", "apu_reset", "apu_mixer", "blargg_apu_2005.07.30"),
    "sprdma": ("sprdma_and_dmc_dma",),
    "ppu_core": ("ppu_vbl_nmi", "vbl_nmi_timing", "ppu_open_bus", "ppu_read_buffer", "oam_read", "oam_stress"),
    "sprites": ("sprite_hit_tests_2005.10.05", "sprite_overflow_tests"),
    "blargg_ppu": ("blargg_ppu_tests_2005.09.15b",),
    "mmc3": ("mmc3_test", "mmc3_test_2", "mmc3_irq_tests"),
    "pal_apu": ("pal_apu_tests",),
}

# TASVideos NESAccuracyTests detail-table categories and sizes (total = 156).
TASVIDEOS_CATEGORIES = ("apu", "cpu", "mapper", "ppu", "misc", "demo")
TASVIDEOS_CATEGORY_LABELS = {
    "apu": "APU tests",
    "cpu": "CPU tests",
    "mapper": "Mapper-specific tests",
    "ppu": "PPU/graphics tests",
    "misc": "Miscellaneous tests",
    "demo": "Demos that require accuracy",
}
TASVIDEOS_CATEGORY_SIZES = {
    "apu": 40,
    "cpu": 50,
    "mapper": 13,
    "ppu": 47,
    "misc": 3,
    "demo": 3,
}

# All 156 rows from https://tasvideos.org/EmulatorResources/NESAccuracyTests
# (detail table, page last edited 2026-09-15, fetched 2026-12-20).
# Each entry: (category, row_name, targets_or_None, unmatched_reason)
# where targets is a tuple of (expected_file, rom_path) pairs.
# Rule: if a row maps to multiple ROMs, it passes only if every ROM passes.
TASVIDEOS_ROWS = [
    # APU tests
    ('apu', 'apu_mixer/dmc', (('blargg.txt', 'apu_mixer/dmc.nes'),), None),
    ('apu', 'apu_mixer/noise', (('blargg.txt', 'apu_mixer/noise.nes'),), None),
    ('apu', 'apu_mixer/square', (('blargg.txt', 'apu_mixer/square.nes'),), None),
    ('apu', 'apu_mixer/triangle', (('blargg.txt', 'apu_mixer/triangle.nes'),), None),
    ('apu', 'apu_reset/4015_cleared', (('blargg.txt', 'apu_reset/4015_cleared.nes'),), None),
    ('apu', 'apu_reset/4017_timing', (('blargg.txt', 'apu_reset/4017_timing.nes'),), None),
    ('apu', 'apu_reset/4017_written', (('blargg.txt', 'apu_reset/4017_written.nes'),), None),
    ('apu', 'apu_reset/irq_flag_cleared', (('blargg.txt', 'apu_reset/irq_flag_cleared.nes'),), None),
    ('apu', 'apu_reset/len_ctrs_enabled', (('blargg.txt', 'apu_reset/len_ctrs_enabled.nes'),), None),
    ('apu', 'apu_reset/works_immediately', (('blargg.txt', 'apu_reset/works_immediately.nes'),), None),
    ('apu', 'apu_test/rom_singles/1-len_ctr', (('blargg.txt', 'apu_test/rom_singles/1-len_ctr.nes'),), None),
    ('apu', 'apu_test/rom_singles/2-len_table', (('blargg.txt', 'apu_test/rom_singles/2-len_table.nes'),), None),
    ('apu', 'apu_test/rom_singles/3-irq_flag', (('blargg.txt', 'apu_test/rom_singles/3-irq_flag.nes'),), None),
    ('apu', 'apu_test/rom_singles/4-jitter', (('blargg.txt', 'apu_test/rom_singles/4-jitter.nes'),), None),
    ('apu', 'apu_test/rom_singles/5-len_timing', (('blargg.txt', 'apu_test/rom_singles/5-len_timing.nes'),), None),
    ('apu', 'apu_test/rom_singles/6-irq_flag_timing', (('blargg.txt', 'apu_test/rom_singles/6-irq_flag_timing.nes'),), None),
    ('apu', 'apu_test/rom_singles/7-dmc_basics', (('blargg.txt', 'apu_test/rom_singles/7-dmc_basics.nes'),), None),
    ('apu', 'apu_test/rom_singles/8-dmc_rates', (('blargg.txt', 'apu_test/rom_singles/8-dmc_rates.nes'),), None),
    ('apu', 'blargg_apu_2005.07.30/01.len_ctr', (('onscreen.txt', 'blargg_apu_2005.07.30/01.len_ctr.nes'),), None),
    ('apu', 'blargg_apu_2005.07.30/02.len_table', (('onscreen.txt', 'blargg_apu_2005.07.30/02.len_table.nes'),), None),
    ('apu', 'blargg_apu_2005.07.30/03.irq_flag', (('onscreen.txt', 'blargg_apu_2005.07.30/03.irq_flag.nes'),), None),
    ('apu', 'blargg_apu_2005.07.30/04.clock_jitter', (('onscreen.txt', 'blargg_apu_2005.07.30/04.clock_jitter.nes'),), None),
    ('apu', 'blargg_apu_2005.07.30/05.len_timing_mode0', (('onscreen.txt', 'blargg_apu_2005.07.30/05.len_timing_mode0.nes'),), None),
    ('apu', 'blargg_apu_2005.07.30/06.len_timing_mode1', (('onscreen.txt', 'blargg_apu_2005.07.30/06.len_timing_mode1.nes'),), None),
    ('apu', 'blargg_apu_2005.07.30/07.irq_flag_timing', (('onscreen.txt', 'blargg_apu_2005.07.30/07.irq_flag_timing.nes'),), None),
    ('apu', 'blargg_apu_2005.07.30/08.irq_timing', (('onscreen.txt', 'blargg_apu_2005.07.30/08.irq_timing.nes'),), None),
    ('apu', 'blargg_apu_2005.07.30/09.reset_timing', (('onscreen.txt', 'blargg_apu_2005.07.30/09.reset_timing.nes'),), None),
    ('apu', 'blargg_apu_2005.07.30/10.len_halt_timing', (('onscreen.txt', 'blargg_apu_2005.07.30/10.len_halt_timing.nes'),), None),
    ('apu', 'blargg_apu_2005.07.30/11.len_reload_timing', (('onscreen.txt', 'blargg_apu_2005.07.30/11.len_reload_timing.nes'),), None),
    ('apu', 'dmc_dma_during_read4/dma_2007_read', (('onscreen.txt', 'dmc_dma_during_read4/dma_2007_read.nes'),), None),
    ('apu', 'dmc_dma_during_read4/dma_2007_write', (('onscreen.txt', 'dmc_dma_during_read4/dma_2007_write.nes'),), None),
    ('apu', 'dmc_dma_during_read4/dma_4016_read', (('onscreen.txt', 'dmc_dma_during_read4/dma_4016_read.nes'),), None),
    ('apu', 'dmc_dma_during_read4/double_2007_read', (('onscreen.txt', 'dmc_dma_during_read4/double_2007_read.nes'),), None),
    ('apu', 'dmc_dma_during_read4/read_write_2007', (('onscreen.txt', 'dmc_dma_during_read4/read_write_2007.nes'),), None),
    ('apu', 'dmc_tests/buffer_retained', (('audio.txt', 'dmc_tests/buffer_retained.nes'),), None),
    ('apu', 'dmc_tests/latency', (('audio.txt', 'dmc_tests/latency.nes'),), None),
    ('apu', 'dmc_tests/status_irq', (('audio.txt', 'dmc_tests/status_irq.nes'),), None),
    ('apu', 'dmc_tests/status', (('audio.txt', 'dmc_tests/status.nes'),), None),
    ('apu', 'dpcmletterbox/dpcmletterbox', (('pictures.txt', 'dpcmletterbox/dpcmletterbox.nes'),), None),
    ('apu', 'volume_tests/volumes', (('audio.txt', 'volume_tests/volumes.nes'),), None),
    # CPU tests
    ('cpu', 'blargg_nes_cpu_test5/cpu', (('onscreen.txt', 'blargg_nes_cpu_test5/cpu.nes'),), None),
    ('cpu', 'blargg_nes_cpu_test5/official', (('onscreen.txt', 'blargg_nes_cpu_test5/official.nes'),), None),
    ('cpu', 'branch_timing_tests/1.Branch_Basics', (('onscreen.txt', 'branch_timing_tests/1.Branch_Basics.nes'),), None),
    ('cpu', 'branch_timing_tests/2.Backward_Branch', (('onscreen.txt', 'branch_timing_tests/2.Backward_Branch.nes'),), None),
    ('cpu', 'branch_timing_tests/3.Forward_Branch', (('onscreen.txt', 'branch_timing_tests/3.Forward_Branch.nes'),), None),
    ('cpu', 'cpu_dummy_reads/cpu_dummy_reads', (('onscreen.txt', 'cpu_dummy_reads/cpu_dummy_reads.nes'),), None),
    ('cpu', 'cpu_dummy_writes/cpu_dummy_writes_oam', (('blargg.txt', 'cpu_dummy_writes/cpu_dummy_writes_oam.nes'),), None),
    ('cpu', 'cpu_dummy_writes/cpu_dummy_writes_ppumem', (('blargg.txt', 'cpu_dummy_writes/cpu_dummy_writes_ppumem.nes'),), None),
    ('cpu', 'cpu_exec_space/test_cpu_exec_space_apu', (('blargg.txt', 'cpu_exec_space/test_cpu_exec_space_apu.nes'),), None),
    ('cpu', 'cpu_exec_space/test_cpu_exec_space_ppuio', (('blargg.txt', 'cpu_exec_space/test_cpu_exec_space_ppuio.nes'),), None),
    ('cpu', 'cpu_interrupts_v2/cpu_interrupts', (('blargg.txt', 'cpu_interrupts_v2/cpu_interrupts.nes'),), None),
    ('cpu', 'cpu_interrupts_v2/rom_singles/1-cli_latency', (('blargg.txt', 'cpu_interrupts_v2/rom_singles/1-cli_latency.nes'),), None),
    ('cpu', 'cpu_interrupts_v2/rom_singles/2-nmi_and_brk', (('blargg.txt', 'cpu_interrupts_v2/rom_singles/2-nmi_and_brk.nes'),), None),
    ('cpu', 'cpu_interrupts_v2/rom_singles/3-nmi_and_irq', (('blargg.txt', 'cpu_interrupts_v2/rom_singles/3-nmi_and_irq.nes'),), None),
    ('cpu', 'cpu_interrupts_v2/rom_singles/4-irq_and_dma', (('blargg.txt', 'cpu_interrupts_v2/rom_singles/4-irq_and_dma.nes'),), None),
    ('cpu', 'cpu_interrupts_v2/rom_singles/5-branch_delays_irq', (('blargg.txt', 'cpu_interrupts_v2/rom_singles/5-branch_delays_irq.nes'),), None),
    ('cpu', 'cpu_reset/ram_after_reset', (('blargg.txt', 'cpu_reset/ram_after_reset.nes'),), None),
    ('cpu', 'cpu_reset/registers', (('blargg.txt', 'cpu_reset/registers.nes'),), None),
    ('cpu', 'cpu_timing_test6/cpu_timing_test', (('onscreen.txt', 'cpu_timing_test6/cpu_timing_test.nes'),), None),
    ('cpu', 'instr_misc/instr_misc', (('blargg.txt', 'instr_misc/instr_misc.nes'),), None),
    ('cpu', 'instr_test-v3/rom_singles/01-implied', (('blargg.txt', 'instr_test-v3/rom_singles/01-implied.nes'),), None),
    ('cpu', 'instr_test-v3/rom_singles/02-immediate', (('blargg.txt', 'instr_test-v3/rom_singles/02-immediate.nes'),), None),
    ('cpu', 'instr_test-v3/rom_singles/03-zero_page', (('blargg.txt', 'instr_test-v3/rom_singles/03-zero_page.nes'),), None),
    ('cpu', 'instr_test-v3/rom_singles/04-zp_xy', (('blargg.txt', 'instr_test-v3/rom_singles/04-zp_xy.nes'),), None),
    ('cpu', 'instr_test-v3/rom_singles/05-absolute', (('blargg.txt', 'instr_test-v3/rom_singles/05-absolute.nes'),), None),
    ('cpu', 'instr_test-v3/rom_singles/06-abs_xy', (('blargg.txt', 'instr_test-v3/rom_singles/06-abs_xy.nes'),), None),
    ('cpu', 'instr_test-v3/rom_singles/07-ind_x', (('blargg.txt', 'instr_test-v3/rom_singles/07-ind_x.nes'),), None),
    ('cpu', 'instr_test-v3/rom_singles/08-ind_y', (('blargg.txt', 'instr_test-v3/rom_singles/08-ind_y.nes'),), None),
    ('cpu', 'instr_test-v3/rom_singles/09-branches', (('blargg.txt', 'instr_test-v3/rom_singles/09-branches.nes'),), None),
    ('cpu', 'instr_test-v3/rom_singles/10-stack', (('blargg.txt', 'instr_test-v3/rom_singles/10-stack.nes'),), None),
    ('cpu', 'instr_test-v3/rom_singles/11-jmp_jsr', (('blargg.txt', 'instr_test-v3/rom_singles/11-jmp_jsr.nes'),), None),
    ('cpu', 'instr_test-v3/rom_singles/12-rts', (('blargg.txt', 'instr_test-v3/rom_singles/12-rts.nes'),), None),
    ('cpu', 'instr_test-v3/rom_singles/13-rti', (('blargg.txt', 'instr_test-v3/rom_singles/13-rti.nes'),), None),
    ('cpu', 'instr_test-v3/rom_singles/14-brk', (('blargg.txt', 'instr_test-v3/rom_singles/14-brk.nes'),), None),
    ('cpu', 'instr_test-v3/rom_singles/15-special', (('blargg.txt', 'instr_test-v3/rom_singles/15-special.nes'),), None),
    ('cpu', 'instr_test-v3/all_instrs', (('blargg.txt', 'instr_test-v3/all_instrs.nes'),), None),
    ('cpu', 'instr_test-v3/official_only', (('blargg.txt', 'instr_test-v3/official_only.nes'),), None),
    ('cpu', 'instr_timing/instr_timing', (('blargg.txt', 'instr_timing/instr_timing.nes'),), None),
    ('cpu', 'other/nestest', (('onscreen.txt', 'other/nestest.nes'),), None),
    ('cpu', 'nes_instr_test/rom_singles/01-implied', (('blargg.txt', 'nes_instr_test/rom_singles/01-implied.nes'),), None),
    ('cpu', 'nes_instr_test/rom_singles/02-immediate', (('blargg.txt', 'nes_instr_test/rom_singles/02-immediate.nes'),), None),
    ('cpu', 'nes_instr_test/rom_singles/03-zero_page', (('blargg.txt', 'nes_instr_test/rom_singles/03-zero_page.nes'),), None),
    ('cpu', 'nes_instr_test/rom_singles/04-zp_xy', (('blargg.txt', 'nes_instr_test/rom_singles/04-zp_xy.nes'),), None),
    ('cpu', 'nes_instr_test/rom_singles/05-absolute', (('blargg.txt', 'nes_instr_test/rom_singles/05-absolute.nes'),), None),
    ('cpu', 'nes_instr_test/rom_singles/06-abs_xy', (('blargg.txt', 'nes_instr_test/rom_singles/06-abs_xy.nes'),), None),
    ('cpu', 'nes_instr_test/rom_singles/07-ind_x', (('blargg.txt', 'nes_instr_test/rom_singles/07-ind_x.nes'),), None),
    ('cpu', 'nes_instr_test/rom_singles/08-ind_y', (('blargg.txt', 'nes_instr_test/rom_singles/08-ind_y.nes'),), None),
    ('cpu', 'nes_instr_test/rom_singles/09-branches', (('blargg.txt', 'nes_instr_test/rom_singles/09-branches.nes'),), None),
    ('cpu', 'nes_instr_test/rom_singles/10-stack', (('blargg.txt', 'nes_instr_test/rom_singles/10-stack.nes'),), None),
    ('cpu', 'nes_instr_test/rom_singles/11-special', (('blargg.txt', 'nes_instr_test/rom_singles/11-special.nes'),), None),
    # Mapper-specific tests
    ('mapper', 'exram/mmc5exram', (('pictures.txt', 'exram/mmc5exram.nes'),), None),
    ('mapper', 'mmc3_irq_tests/1.Clocking', (('onscreen.txt', 'mmc3_irq_tests/1.Clocking.nes'),), None),
    ('mapper', 'mmc3_irq_tests/2.Details', (('onscreen.txt', 'mmc3_irq_tests/2.Details.nes'),), None),
    ('mapper', 'mmc3_irq_tests/3.A12_clocking', (('onscreen.txt', 'mmc3_irq_tests/3.A12_clocking.nes'),), None),
    ('mapper', 'mmc3_irq_tests/4.Scanline_timing', (('onscreen.txt', 'mmc3_irq_tests/4.Scanline_timing.nes'),), None),
    ('mapper', 'mmc3_irq_tests/5.MMC3_rev_A', (('onscreen.txt', 'mmc3_irq_tests/5.MMC3_rev_A.nes'),), None),
    ('mapper', 'mmc3_irq_tests/6.MMC3_rev_B', (('onscreen.txt', 'mmc3_irq_tests/6.MMC3_rev_B.nes'),), None),
    ('mapper', 'mmc3_test/1-clocking', (('blargg.txt', 'mmc3_test/1-clocking.nes'),), None),
    ('mapper', 'mmc3_test/2-details', (('blargg.txt', 'mmc3_test/2-details.nes'),), None),
    ('mapper', 'mmc3_test/3-A12_clocking', (('blargg.txt', 'mmc3_test/3-A12_clocking.nes'),), None),
    ('mapper', 'mmc3_test/4-scanline_timing', (('blargg.txt', 'mmc3_test/4-scanline_timing.nes'),), None),
    ('mapper', 'mmc3_test/5-MMC3', (('blargg.txt', 'mmc3_test/5-MMC3.nes'),), None),
    ('mapper', 'mmc3_test/6-MMC6', (('blargg.txt', 'mmc3_test/6-MMC6.nes'),), None),
    # PPU/graphics tests
    ('ppu', 'blargg_ppu_tests_2005.09.15b/palette_ram', (('onscreen.txt', 'blargg_ppu_tests_2005.09.15b/palette_ram.nes'),), None),
    ('ppu', 'blargg_ppu_tests_2005.09.15b/power_up_palette', (('onscreen.txt', 'blargg_ppu_tests_2005.09.15b/power_up_palette.nes'),), None),
    ('ppu', 'blargg_ppu_tests_2005.09.15b/sprite_ram', (('onscreen.txt', 'blargg_ppu_tests_2005.09.15b/sprite_ram.nes'),), None),
    ('ppu', 'blargg_ppu_tests_2005.09.15b/vbl_clear_time', (('onscreen.txt', 'blargg_ppu_tests_2005.09.15b/vbl_clear_time.nes'),), None),
    ('ppu', 'blargg_ppu_tests_2005.09.15b/vram_access', (('onscreen.txt', 'blargg_ppu_tests_2005.09.15b/vram_access.nes'),), None),
    ('ppu', 'nmi_sync/demo_ntsc', (('pictures.txt', 'nmi_sync/demo_ntsc.nes'),), None),
    ('ppu', 'oam_read/oam_read', (('blargg.txt', 'oam_read/oam_read.nes'),), None),
    ('ppu', 'oam_stress/oam_stress', (('blargg.txt', 'oam_stress/oam_stress.nes'),), None),
    ('ppu', 'ppu_open_bus/ppu_open_bus', (('blargg.txt', 'ppu_open_bus/ppu_open_bus.nes'),), None),
    ('ppu', 'ppu_vbl_nmi/rom_singles/01-vbl_basics', (('blargg.txt', 'ppu_vbl_nmi/rom_singles/01-vbl_basics.nes'),), None),
    ('ppu', 'ppu_vbl_nmi/rom_singles/02-vbl_set_time', (('blargg.txt', 'ppu_vbl_nmi/rom_singles/02-vbl_set_time.nes'),), None),
    ('ppu', 'ppu_vbl_nmi/rom_singles/03-vbl_clear_time', (('blargg.txt', 'ppu_vbl_nmi/rom_singles/03-vbl_clear_time.nes'),), None),
    ('ppu', 'ppu_vbl_nmi/rom_singles/04-nmi_control', (('blargg.txt', 'ppu_vbl_nmi/rom_singles/04-nmi_control.nes'),), None),
    ('ppu', 'ppu_vbl_nmi/rom_singles/05-nmi_timing', (('blargg.txt', 'ppu_vbl_nmi/rom_singles/05-nmi_timing.nes'),), None),
    ('ppu', 'ppu_vbl_nmi/rom_singles/06-suppression', (('blargg.txt', 'ppu_vbl_nmi/rom_singles/06-suppression.nes'),), None),
    ('ppu', 'ppu_vbl_nmi/rom_singles/07-nmi_on_timing', (('blargg.txt', 'ppu_vbl_nmi/rom_singles/07-nmi_on_timing.nes'),), None),
    ('ppu', 'ppu_vbl_nmi/rom_singles/08-nmi_off_timing', (('blargg.txt', 'ppu_vbl_nmi/rom_singles/08-nmi_off_timing.nes'),), None),
    ('ppu', 'ppu_vbl_nmi/rom_singles/09-even_odd_frames', (('blargg.txt', 'ppu_vbl_nmi/rom_singles/09-even_odd_frames.nes'),), None),
    ('ppu', 'ppu_vbl_nmi/rom_singles/10-even_odd_timing', (('blargg.txt', 'ppu_vbl_nmi/rom_singles/10-even_odd_timing.nes'),), None),
    ('ppu', 'scanline/scanline', (('pictures.txt', 'scanline/scanline.nes'),), None),
    ('ppu', 'scrolltest/scroll', (('pictures.txt', 'scrolltest/scroll.nes'),), None),
    ('ppu', 'sprdma_and_dmc_dma/sprdma_and_dmc_dma_512', (('blargg.txt', 'sprdma_and_dmc_dma/sprdma_and_dmc_dma_512.nes'),), None),
    ('ppu', 'sprdma_and_dmc_dma/sprdma_and_dmc_dma', (('blargg.txt', 'sprdma_and_dmc_dma/sprdma_and_dmc_dma.nes'),), None),
    ('ppu', 'sprite_hit_tests_2005.10.05/01.basics', (('onscreen.txt', 'sprite_hit_tests_2005.10.05/01.basics.nes'),), None),
    ('ppu', 'sprite_hit_tests_2005.10.05/02.alignment', (('onscreen.txt', 'sprite_hit_tests_2005.10.05/02.alignment.nes'),), None),
    ('ppu', 'sprite_hit_tests_2005.10.05/03.corners', (('onscreen.txt', 'sprite_hit_tests_2005.10.05/03.corners.nes'),), None),
    ('ppu', 'sprite_hit_tests_2005.10.05/04.flip', (('onscreen.txt', 'sprite_hit_tests_2005.10.05/04.flip.nes'),), None),
    ('ppu', 'sprite_hit_tests_2005.10.05/05.left_clip', (('onscreen.txt', 'sprite_hit_tests_2005.10.05/05.left_clip.nes'),), None),
    ('ppu', 'sprite_hit_tests_2005.10.05/06.right_edge', (('onscreen.txt', 'sprite_hit_tests_2005.10.05/06.right_edge.nes'),), None),
    ('ppu', 'sprite_hit_tests_2005.10.05/07.screen_bottom', (('onscreen.txt', 'sprite_hit_tests_2005.10.05/07.screen_bottom.nes'),), None),
    ('ppu', 'sprite_hit_tests_2005.10.05/08.double_height', (('onscreen.txt', 'sprite_hit_tests_2005.10.05/08.double_height.nes'),), None),
    ('ppu', 'sprite_hit_tests_2005.10.05/09.timing_basics', (('onscreen.txt', 'sprite_hit_tests_2005.10.05/09.timing_basics.nes'),), None),
    ('ppu', 'sprite_hit_tests_2005.10.05/10.timing_order', (('onscreen.txt', 'sprite_hit_tests_2005.10.05/10.timing_order.nes'),), None),
    ('ppu', 'sprite_hit_tests_2005.10.05/11.edge_timing', (('onscreen.txt', 'sprite_hit_tests_2005.10.05/11.edge_timing.nes'),), None),
    ('ppu', 'sprite_overflow_tests/1.Basics', (('onscreen.txt', 'sprite_overflow_tests/1.Basics.nes'),), None),
    ('ppu', 'sprite_overflow_tests/2.Details', (('onscreen.txt', 'sprite_overflow_tests/2.Details.nes'),), None),
    ('ppu', 'sprite_overflow_tests/3.Timing', (('onscreen.txt', 'sprite_overflow_tests/3.Timing.nes'),), None),
    ('ppu', 'sprite_overflow_tests/4.Obscure', (('onscreen.txt', 'sprite_overflow_tests/4.Obscure.nes'),), None),
    ('ppu', 'sprite_overflow_tests/5.Emulator', (('onscreen.txt', 'sprite_overflow_tests/5.Emulator.nes'),), None),
    ('ppu', 'tvpassfail/tv', (('pictures.txt', 'tvpassfail/tv.nes'),), None),
    ('ppu', 'vbl_nmi_timing/1.frame_basics', (('onscreen.txt', 'vbl_nmi_timing/1.frame_basics.nes'),), None),
    ('ppu', 'vbl_nmi_timing/2.vbl_timing', (('onscreen.txt', 'vbl_nmi_timing/2.vbl_timing.nes'),), None),
    ('ppu', 'vbl_nmi_timing/3.even_odd_frames', (('onscreen.txt', 'vbl_nmi_timing/3.even_odd_frames.nes'),), None),
    ('ppu', 'vbl_nmi_timing/4.vbl_clear_timing', (('onscreen.txt', 'vbl_nmi_timing/4.vbl_clear_timing.nes'),), None),
    ('ppu', 'vbl_nmi_timing/5.nmi_suppression', (('onscreen.txt', 'vbl_nmi_timing/5.nmi_suppression.nes'),), None),
    ('ppu', 'vbl_nmi_timing/6.nmi_disable', (('onscreen.txt', 'vbl_nmi_timing/6.nmi_disable.nes'),), None),
    ('ppu', 'vbl_nmi_timing/7.nmi_timing', (('onscreen.txt', 'vbl_nmi_timing/7.nmi_timing.nes'),), None),
    # Miscellaneous tests
    ('misc', 'PaddleTest3/PaddleTest', (('pictures.txt', 'PaddleTest3/PaddleTest.nes'),), None),
    ('misc', 'read_joy3/test_buttons', (('onscreen.txt', 'read_joy3/test_buttons.nes'),), None),
    ('misc', 'read_joy3/thorough_test', (('onscreen.txt', 'read_joy3/thorough_test.nes'),), None),
    # Demos that require accuracy
    ('demo', 'full_palette/flowing_palette', (('pictures.txt', 'full_palette/flowing_palette.nes'),), None),
    ('demo', 'full_palette/full_palette_smooth', (('pictures.txt', 'full_palette/full_palette_smooth.nes'),), None),
    ('demo', 'full_nes_palette', None, 'not in test collection (separate Dropbox ROM; not equated to full_palette/full_palette.nes)'),
]


def read_text(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def count_lines(path):
    with open(path, "rb") as f:
        return f.read().count(b"\n")


def strip_line_comments(text):
    return [re.sub(r"//.*", "", line) for line in text.splitlines()]


def walk_files(top, ext):
    if not os.path.isdir(top):
        return []
    found = []
    for folder, dirs, names in os.walk(top):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d != "__pycache__")
        for name in sorted(names):
            if name.endswith(ext):
                found.append(os.path.join(folder, name))
    return sorted(found)


def scan_fn_header_ensures(text, start):
    """Return (ensures_clauses, ensures_sem_clauses) for the fn starting at `start`.

    `start` must point immediately after `fn <name>` so `pub(crate)` parens
    cannot be mistaken for the parameter list.
    """
    pos = start
    depth_p = 0
    saw_p = False
    n_ens = 0
    n_sem = 0
    length = len(text)
    while pos < length:
        ch = text[pos]
        if ch == "(":
            depth_p += 1
            saw_p = True
        elif ch == ")":
            depth_p -= 1
        elif depth_p == 0 and saw_p:
            if ch in ";{":
                break
            match = CONTRACT_KW_RE.match(text, pos)
            if match:
                kw = match.group(1)
                pos = match.end()
                label = None
                lm = LABEL_RE.match(text, pos)
                if lm:
                    label = lm.group(1)
                    pos = lm.end()
                else:
                    sm = WS_TO_BRACE_RE.match(text, pos)
                    if sm:
                        pos = sm.end()
                if kw == "ensures":
                    n_ens += 1
                    if label == "sem":
                        n_sem += 1
                if pos < length and text[pos] == "{":
                    pos = skip_braces(text, pos)
                    continue
        pos += 1
    return n_ens, n_sem


def skip_braces(text, pos):
    depth = 0
    while pos < len(text):
        ch = text[pos]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return pos + 1
        pos += 1
    return pos


def analyze_rt_file(path):
    """Count lines, functions, #[partial], ensures, and UNPINNED in a .rt file."""
    raw = read_text(path)
    line_count = raw.count("\n")
    unpinned = len(UNPINNED_RE.findall(raw))
    lines = strip_line_comments(raw)
    joined = "\n".join(lines)
    partial = len(PARTIAL_RE.findall(joined))
    fns = 0
    ensures_fns = 0
    ensures_clauses = 0
    ensures_sem = 0
    offset = 0
    for line in lines:
        match = FN_RE.match(line)
        if match:
            fns += 1
            clauses, sem = scan_fn_header_ensures(joined, offset + match.end())
            if clauses:
                ensures_fns += 1
                ensures_clauses += clauses
                ensures_sem += sem
        offset += len(line) + 1
    return {
        "rt_lines": line_count,
        "fns": fns,
        "partial": partial,
        "ensures_fns": ensures_fns,
        "ensures_clauses": ensures_clauses,
        "ensures_sem": ensures_sem,
        "unpinned": unpinned,
    }


def load_expected(path):
    """Return dict mapping rom_or_test_name -> verdict token."""
    entries = {}
    if not os.path.isfile(path):
        return entries
    with open(path, encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if not line:
                continue
            parts = line.split("\t")
            key = parts[0]
            verdict = parts[1].split()[0] if len(parts) > 1 else ""
            entries[key] = verdict
    return entries


def count_verdicts(entries):
    counts = {v: 0 for v in VERDICTS}
    for verdict in entries.values():
        if verdict in counts:
            counts[verdict] += 1
    counts["total"] = len(entries)
    counts["judged"] = counts["pass"] + counts["fail"]
    return counts


def count_screen_file(path):
    total = 0
    unjudged = 0
    bare = 0
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            for raw in f:
                line = raw.rstrip("\n")
                if not line.strip():
                    continue
                total += 1
                if "\t" in line:
                    unjudged += 1
                else:
                    bare += 1
    return {"total": total, "unjudged": unjudged, "bare": bare}


def classify_tasvideos_row(expected_by_file, targets):
    """Classify one TASVideos row from its mapped (expected_file, rom_path) pairs.

    A multi-ROM row counts as `pass` only if every listed ROM passes.
    """
    if not targets:
        return "unmatched"
    verdicts = [expected_by_file.get(exp_file, {}).get(rom_path) for exp_file, rom_path in targets]
    if all(v == "pass" for v in verdicts):
        return "pass"
    if any(v == "fail" for v in verdicts):
        return "fail"
    if any(v == "unsupported" for v in verdicts):
        return "unsupported"
    return "unmatched"


def compute_tasvideos(expected_by_file, rows=TASVIDEOS_ROWS):
    cats = {
        c: {"pass": 0, "fail": 0, "unsupported": 0, "unmatched": 0}
        for c in TASVIDEOS_CATEGORIES
    }
    for cat, _name, targets, _reason in rows:
        outcome = classify_tasvideos_row(expected_by_file, targets)
        cats[cat][outcome] += 1
    totals = {"pass": 0, "fail": 0, "unsupported": 0, "unmatched": 0}
    for cat in TASVIDEOS_CATEGORIES:
        d = cats[cat]
        d["total"] = d["pass"] + d["fail"] + d["unsupported"] + d["unmatched"]
        for k in totals:
            totals[k] += d[k]
    totals["matched"] = totals["pass"] + totals["fail"] + totals["unsupported"]
    totals["judged"] = totals["pass"] + totals["fail"]
    totals["total"] = totals["matched"] + totals["unmatched"]
    return cats, totals


def format_tasvideos_details(root=ROOT, rows=TASVIDEOS_ROWS):
    """Render the collapsed row-by-row Markdown block for docs/comparison.md."""
    exp_dir = os.path.join(root, "tests", "expected")
    expected_by_file = {
        suite + ".txt": load_expected(os.path.join(exp_dir, suite + ".txt"))
        for suite in EXPECTED_SUITES
    }
    lines = [
        "<details>",
        "<summary>Row-by-row TASVideos mapping (156 rows, generated by <code>tools/status.py --tasvideos-md</code>)</summary>",
        "",
        "| Category | TASVideos row | Outcome | Source / reason |",
        "| --- | --- | --- | --- |",
    ]
    for cat, name, targets, reason in rows:
        outcome = classify_tasvideos_row(expected_by_file, targets)
        if targets:
            src = ", ".join(f"`{ef}:{rp}`" for ef, rp in targets)
        else:
            src = reason or "unmatched"
        lines.append(f"| {TASVIDEOS_CATEGORY_LABELS[cat]} | `{name}` | `{outcome}` | {src} |")
    lines.append("")
    lines.append("</details>")
    return "\n".join(lines)


def collect_crate_stats(crates_dir):
    stats = {}
    if not os.path.isdir(crates_dir):
        return stats
    for name in sorted(os.listdir(crates_dir)):
        cdir = os.path.join(crates_dir, name)
        if not os.path.isdir(cdir):
            continue
        row = {
            "rt_lines": 0,
            "fns": 0,
            "partial": 0,
            "ensures_fns": 0,
            "ensures_clauses": 0,
            "ensures_sem": 0,
            "spec_lines": 0,
            "proof_lines": 0,
            "unpinned": 0,
            "unpinned_antt": 0,
            "axioms": 0,
        }
        for path in walk_files(cdir, ".rt"):
            part = analyze_rt_file(path)
            for k in ("rt_lines", "fns", "partial", "ensures_fns", "ensures_clauses", "ensures_sem", "unpinned"):
                row[k] += part[k]
        for path in walk_files(os.path.join(cdir, "specs"), ".antt"):
            text = read_text(path)
            row["spec_lines"] += text.count("\n")
            row["unpinned_antt"] += len(UNPINNED_RE.findall(text))
            row["axioms"] += len(AXIOM_RE.findall(text))
        for path in walk_files(os.path.join(cdir, "proofs"), ".antt"):
            text = read_text(path)
            row["proof_lines"] += text.count("\n")
            row["unpinned_antt"] += len(UNPINNED_RE.findall(text))
            row["axioms"] += len(AXIOM_RE.findall(text))
        build_path = os.path.join(cdir, "BUILD.bazel")
        if os.path.isfile(build_path) and "axioms" in read_text(build_path):
            row["axioms"] += 1
        row["antt_lines"] = row["spec_lines"] + row["proof_lines"]
        stats[name] = row
    return stats


def git_commit_count(root):
    try:
        out = subprocess.check_output(
            ["git", "-C", root, "rev-list", "--count", "HEAD"],
            text=True,
            stderr=subprocess.DEVNULL,
        )
        return int(out.strip())
    except (OSError, subprocess.CalledProcessError, ValueError):
        return None


def collect_metrics(root=ROOT):
    metrics = {}
    exp_dir = os.path.join(root, "tests", "expected")
    expected_by_file = {}
    for suite in EXPECTED_SUITES:
        fname = suite + ".txt"
        entries = load_expected(os.path.join(exp_dir, fname))
        expected_by_file[fname] = entries
        counts = count_verdicts(entries)
        for k in ("pass", "fail", "unsupported", "unreadable", "total", "judged"):
            metrics[f"expected.{suite}.{k}"] = counts[k]

    verdict_totals = {k: 0 for k in ("pass", "fail", "unsupported", "unreadable", "total", "judged")}
    for suite in VERDICT_SUITES:
        for k in verdict_totals:
            verdict_totals[k] += metrics[f"expected.{suite}.{k}"]
    for k, v in verdict_totals.items():
        metrics[f"verdict.{k}"] = v

    screen = count_screen_file(os.path.join(exp_dir, "screen.txt"))
    for k, v in screen.items():
        metrics[f"expected.screen.{k}"] = v

    all_verdicts = {}
    for suite in VERDICT_SUITES:
        all_verdicts.update(expected_by_file[suite + ".txt"])
    for group, suites in PROPERTY_SUITE_GROUPS.items():
        vals = [v for k, v in all_verdicts.items() if k.split("/")[0] in suites]
        metrics[f"suite.{group}.pass"] = sum(1 for v in vals if v == "pass")
        metrics[f"suite.{group}.fail"] = sum(1 for v in vals if v == "fail")
        metrics[f"suite.{group}.total"] = len(vals)

    tv_cats, tv_tot = compute_tasvideos(expected_by_file)
    for cat in TASVIDEOS_CATEGORIES:
        for k in ("pass", "fail", "unsupported", "unmatched", "total"):
            metrics[f"tasvideos.{cat}.{k}"] = tv_cats[cat][k]
    for k in ("pass", "fail", "unsupported", "unmatched", "matched", "judged", "total"):
        metrics[f"tasvideos.total.{k}"] = tv_tot[k]
    metrics["tasvideos.total.pct_total"] = f"{(100.0 * tv_tot['pass'] / tv_tot['total']):.1f}%"
    metrics["tasvideos.total.pct_matched"] = f"{(100.0 * tv_tot['pass'] / tv_tot['matched']):.1f}%"

    crate_stats = collect_crate_stats(os.path.join(root, "crates"))
    metrics["crates.count"] = len(crate_stats)
    agg_keys = (
        "rt_lines", "fns", "partial", "ensures_fns", "ensures_clauses",
        "spec_lines", "proof_lines", "antt_lines", "unpinned", "unpinned_antt", "axioms",
    )
    agg = {k: 0 for k in agg_keys}
    for cname, crow in crate_stats.items():
        for k in agg_keys:
            metrics[f"crate.{cname}.{k}"] = crow[k]
            agg[k] += crow[k]
    for k, v in agg.items():
        metrics[f"crates.{k}"] = v

    if "apu" in crate_stats:
        metrics["crate.apu.ensures_sem"] = crate_stats["apu"]["ensures_sem"]
    board_dir = os.path.join(root, "crates", "cart", "src", "board")
    if os.path.isdir(board_dir):
        names = {n[:-3] for n in os.listdir(board_dir) if n.endswith(".rt")}
        # `paged_irq.rt` and its like are parts of the board `paged.rt`, not boards.
        metrics["crate.cart.boards"] = len([n for n in names if n.split("_")[0] not in names - {n}])
    # The console's public proof terms: in proofs/Theorems.antt, and in specs/Facts.antt, where
    # they have to live to be importable from other crates.
    nes_thm_files = [
        os.path.join(root, "crates", "nes", "proofs", "Theorems.antt"),
        os.path.join(root, "crates", "nes", "specs", "Facts.antt"),
    ]
    if any(os.path.isfile(p) for p in nes_thm_files):
        metrics["crate.nes.pub_theorems"] = sum(
            len(PUB_THEOREM_RE.findall(read_text(p))) for p in nes_thm_files if os.path.isfile(p)
        )

    src_rt = sum(count_lines(p) for p in walk_files(os.path.join(root, "src"), ".rt"))
    tools_rt = sum(count_lines(p) for p in walk_files(os.path.join(root, "tools"), ".rt"))
    tools_antt = sum(count_lines(p) for p in walk_files(os.path.join(root, "tools"), ".antt"))
    py_lines = sum(count_lines(p) for p in walk_files(root, ".py"))
    docs_md = sum(count_lines(p) for p in walk_files(os.path.join(root, "docs"), ".md"))

    metrics["src.rt_lines"] = src_rt
    metrics["tools.rt_lines"] = tools_rt
    metrics["tools.proof_lines"] = tools_antt
    metrics["repo.rt_lines"] = agg["rt_lines"] + src_rt + tools_rt
    metrics["repo.antt_lines"] = agg["antt_lines"] + tools_antt
    metrics["repo.py_lines"] = py_lines
    metrics["docs.md_lines"] = docs_md
    metrics["repo.total_lines"] = metrics["repo.rt_lines"] + metrics["repo.antt_lines"] + py_lines + docs_md

    commits = git_commit_count(root)
    if commits is not None:
        metrics["git.commits"] = commits
    return metrics


def fmt_int(n):
    return f"{n:,}"


def fmt_k(n):
    return f"{n / 1000:.1f}k"


def check_regex(issues, rel_path, text, label, pattern, expected, flags=re.MULTILINE):
    match = re.search(pattern, text, flags)
    if not match:
        issues.append(f"{rel_path}: {label}: pattern not found (expected {expected})")
        return
    found = re.sub(r"\s+", " ", match.group(1) if match.groups() else match.group(0))
    if found != expected:
        line_no = text.count("\n", 0, match.start()) + 1
        issues.append(f"{rel_path}:{line_no}: {label}: found {found!r}, expected {expected!r}")


def check_readme(issues, root, m):
    rel = "README.md"
    text = read_text(os.path.join(root, rel))
    v_pass, v_judged = m["verdict.pass"], m["verdict.judged"]
    tv_p, tv_t = m["tasvideos.total.pass"], m["tasvideos.total.total"]
    tv_m, tv_pm = m["tasvideos.total.matched"], m["tasvideos.total.pct_matched"]
    ac_p, ac_t = m["expected.accuracycoin.pass"], m["expected.accuracycoin.total"]

    check_regex(issues, rel, text, "status verdict", r"(\d+ of \d+) pass \(`\d+ / \d+` on TASVideos", f"{v_pass} of {v_judged}")
    check_regex(issues, rel, text, "status TASVideos", r"pass \(`(\d+ / \d+)` on TASVideos", f"{tv_p} / {tv_t}")
    check_regex(issues, rel, text, "status TASVideos pct", r"TASVideos NESAccuracyTests, `(\d+\.\d+%` of \d+ judged)", f"{tv_pm}` of {tv_m} judged")
    check_regex(issues, rel, text, "status AccuracyCoin", r"all (\d+ of \d+) AccuracyCoin tests pass", f"{ac_p} of {ac_t}")
    check_regex(
        issues, rel, text, "proved crates count",
        r"Every function of all (\w+) (?:machine )?crates",
        {7: "seven", 8: "eight", 9: "nine", 10: "ten"}.get(m["crates.count"], str(m["crates.count"])),
    )
    check_regex(issues, rel, text, "proved fns", r"machine crates \(`([\d,]+)` functions", fmt_int(m["crates.fns"]))
    check_regex(issues, rel, text, "proved partial", r"functions, `(\d+ #\[partial\])`\)", f"{m['crates.partial']} #[partial]")
    check_regex(issues, rel, text, "proved antt lines", r"proved in `([\d,]+)` lines of AnTT", fmt_int(m["repo.antt_lines"]))
    check_regex(
        issues, rel, text, "proved axioms",
        r"with (\w+) axioms",
        "zero" if m["crates.axioms"] == 0 else str(m["crates.axioms"]),
    )
    check_regex(issues, rel, text, "table AccuracyCoin", r"\| \*\*AccuracyCoin\*\* \| \*\*(\d+ / \d+)\*\*", f"{ac_p} / {ac_t}")
    check_regex(issues, rel, text, "table TASVideos", r"\| \*\*TASVideos NESAccuracyTests\*\* \| \*\*(\d+ / \d+)\*\*", f"{tv_p} / {tv_t}")
    check_regex(issues, rel, text, "table TASVideos pct", r"TASVideos NESAccuracyTests\*\* \| \*\*\d+ / \d+\*\* \(`(\d+\.\d+%` of \d+ judged)", f"{tv_pm}` of {tv_m} judged")
    check_regex(issues, rel, text, "table verdict ROMs", r"\| \*\*Hardware verdict test ROMs\*\* \| \*\*(\d+ / \d+)\*\* judged", f"{v_pass} / {v_judged}")
    check_regex(issues, rel, text, "table verdict breakdown", r"judged \(`(\d+` blargg · `\d+` onscreen · `\d+` picture)\)", f"{m['expected.blargg.pass']}` blargg · `{m['expected.onscreen.pass']}` onscreen · `{m['expected.pictures.pass']}` picture")
    check_regex(issues, rel, text, "table unsupported count", r"\| `(\d+)` additional ROMs need unsupported mappers", str(m["expected.blargg.unsupported"]))
    check_regex(issues, rel, text, "repo commits", r"Built across `(\d+)` commits", str(m["git.commits"]))
    check_regex(issues, rel, text, "repo total lines", r"commits \(`([\d,]+)` total lines:", fmt_int(m["repo.total_lines"]))
    check_regex(issues, rel, text, "repo rt lines", r"`([\d,]+)` Rattle `\.rt`", fmt_int(m["repo.rt_lines"]))
    check_regex(issues, rel, text, "repo antt lines", r"`([\d,]+)` AnTT specs & proofs", fmt_int(m["repo.antt_lines"]))
    check_regex(issues, rel, text, "repo py lines", r"`([\d,]+)` Python", fmt_int(m["repo.py_lines"]))
    check_regex(issues, rel, text, "repo docs lines", r"`([\d,]+)` docs\):", fmt_int(m["docs.md_lines"]))
    for cname in sorted(k.split(".")[1] for k in m if k.startswith("crate.") and k.endswith(".rt_lines")):
        exp_row = (
            f"{fmt_int(m[f'crate.{cname}.rt_lines'])} | "
            f"{fmt_int(m[f'crate.{cname}.spec_lines'])} | "
            f"{fmt_int(m[f'crate.{cname}.proof_lines'])} | "
            f"{m[f'crate.{cname}.fns']} (`{m[f'crate.{cname}.partial']}`)"
        )
        check_regex(
            issues, rel, text, f"crate row {cname}",
            rf"\| `crates/{cname}` \| ([\d,]+ \| [\d,]+ \| [\d,]+ \| \d+ \(`\d+`\)) \|",
            exp_row,
        )
    exp_tot = (
        f"**{fmt_int(m['crates.rt_lines'])}** | "
        f"**{fmt_int(m['crates.spec_lines'])}** | "
        f"**{fmt_int(m['crates.proof_lines'])}** | "
        f"**{m['crates.fns']} (`{m['crates.partial']}`)**"
    )
    check_regex(
        issues, rel, text, "crates total row",
        r"\| \*\*Total \(`crates/`\)\*\* \| (\*\*[\d,]+\*\* \| \*\*[\d,]+\*\* \| \*\*[\d,]+\*\* \| \*\*\d+ \(`\d+`\)\*\*) \|",
        exp_tot,
    )
    check_regex(issues, rel, text, "host src rt lines", r"\+ ([\d,]+)` host `src/\*\.rt`", fmt_int(m["src.rt_lines"]))
    check_regex(issues, rel, text, "tools rt lines", r"src/\*\.rt`, `([\d,]+)` `tools/\*\.rt`", fmt_int(m["tools.rt_lines"]))
    check_regex(issues, rel, text, "tools proof lines", r"`tools/\*\.rt`, `([\d,]+)` tool proof lines", fmt_int(m["tools.proof_lines"]))
    check_regex(issues, rel, text, "nes theorems", r"memory map \(`(\d+)` theorems\)", str(m["crate.nes.pub_theorems"]))
    check_regex(issues, rel, text, "apu methods", r"sound unit \(`(\d+)` methods", str(m["crate.apu.ensures_sem"]))
    check_regex(issues, rel, text, "cart boards", r"cartridge boards \(`(\d+)` board modules", str(m["crate.cart.boards"]))
    check_regex(issues, rel, text, "formal stmt totality", r"\*\*Proved\*\* \((\d+/\d+ crates, \d+ fns)\)", f"{m['crates.count']}/{m['crates.count']} crates, {m['crates.fns']} fns")


def check_comparison(issues, root, m):
    rel = "docs/comparison.md"
    text = read_text(os.path.join(root, rel))
    exp_cats = " | ".join(
        f"**{m[f'tasvideos.{c}.pass']}**" + ("*" if c in ("ppu", "misc", "demo") else "")
        for c in TASVIDEOS_CATEGORIES
    )
    check_regex(
        issues, rel, text, "ratnes TASVideos categories",
        r"\| \*\*ratnes\*\* .*? \| (\*\*\d+\*\* \| \*\*\d+\*\* \| \*\*\d+\*\* \| \*\*\d+\*\*?\*? \| \*\*\d+\*\*?\*? \| \*\*\d+\*\*?\*?) \|",
        exp_cats,
    )
    check_regex(
        issues, rel, text, "ratnes TASVideos total",
        r"\| \*\*ratnes\*\* .*? \| \*\*(\d+ / \d+)\*\* \|",
        f"{m['tasvideos.total.pass']} / {m['tasvideos.total.total']}",
    )
    exp_grade = f"{m['tasvideos.total.pct_total']} ({m['tasvideos.total.pct_matched']} of {m['tasvideos.total.matched']} judged)"
    check_regex(
        issues, rel, text, "ratnes TASVideos grade",
        r"\| \*\*ratnes\*\* .*? \| (\d+\.\d+% \(\d+\.\d+% of \d+ judged\)) \|",
        exp_grade,
    )
    check_regex(
        issues, rel, text, "ratnes breakdown",
        r"In `ratnes`, (\*\*\d+ pass\*\*).*?(\*\*\d+ fail\*\*).*?(\*\*\d+ is unsupported\*\*)",
        f"**{m['tasvideos.total.pass']} pass**",
        flags=re.MULTILINE | re.DOTALL,
    )
    check_regex(
        issues, rel, text, "ratnes fail count",
        r"In `ratnes`, \*\*\d+ pass\*\*.*?(\*\*\d+ fail\*\*)",
        f"**{m['tasvideos.total.fail']} fail**",
        flags=re.MULTILINE | re.DOTALL,
    )
    check_regex(
        issues, rel, text, "ratnes unsupported count",
        r"In `ratnes`, \*\*\d+ pass\*\*.*?\*\*\d+ fail\*\*.*?(\*\*\d+ is unsupported\*\*)",
        f"**{m['tasvideos.total.unsupported']} is unsupported**",
        flags=re.MULTILINE | re.DOTALL,
    )
    check_regex(
        issues, rel, text, "ratnes unmatched",
        r"and \*\*(\d+) are not matched/unjudged\*\*",
        str(m["tasvideos.total.unmatched"]),
    )
    check_regex(
        issues, rel, text, "libretro ratnes blargg",
        r"\| \*\*ratnes\*\* \(`tests/expected/`\) \| — \| \*\*(\d+/\d+)\*\*",
        f"{m['expected.blargg.pass']}/{m['expected.blargg.total'] - m['expected.blargg.unsupported'] - m['expected.blargg.unreadable']}",
    )
    check_regex(
        issues, rel, text, "libretro ratnes onscreen",
        r"\| \*\*ratnes\*\* \(`tests/expected/`\) \| — \| \*\*\d+/\d+\*\* \([^)]+\) \| \*\*(\d+/\d+)\*\*",
        f"{m['expected.onscreen.pass']}/{m['expected.onscreen.total']}",
    )
    check_regex(
        issues, rel, text, "libretro ratnes AccuracyCoin",
        r"\| \*\*ratnes\*\* \(`tests/expected/`\) \| — \| \*\*\d+/\d+\*\* \([^)]+\) \| \*\*\d+/\d+\*\* \([^)]+\) \| \*\*(\d+/\d+)\*\*",
        f"{m['expected.accuracycoin.pass']}/{m['expected.accuracycoin.total']}",
    )
    check_regex(
        issues, rel, text, "AccuracyCoin pass line",
        r"- \*\*Pass:\*\* \*\*(\d+ / \d+)\*\*",
        f"{m['expected.accuracycoin.pass']} / {m['expected.accuracycoin.total']}",
    )
    expected_block = format_tasvideos_details(root)
    if expected_block not in text:
        issues.append(f"{rel}: TASVideos row-by-row <details> block: missing or differs from tools/status.py --tasvideos-md")


def check_properties(issues, root, m):
    rel = "docs/properties.md"
    text = read_text(os.path.join(root, rel))
    for cname in ("cpu", "apu", "cart", "movie", "ppu", "nes", "search", "exact"):
        if f"crate.{cname}.fns" not in m:
            continue
        check_regex(
            issues, rel, text, f"totality row {cname}",
            rf"\| `crates/{cname}` \| [^|]+\| (\d+ \| \d+) \|",
            f"{m[f'crate.{cname}.fns']} | {m[f'crate.{cname}.partial']}",
        )
    check_regex(
        issues, rel, text, "blargg summary",
        r"blargg\.txt`\]\([^)]+\)\s*\(verdicts that a ROM leaves in memory: (\d+ of \d+ pass, \d+ unsupported(?:, \d+ unreadable)?)\)",
        f"{m['expected.blargg.pass']} of {m['expected.blargg.total']} pass, {m['expected.blargg.unsupported']} unsupported, {m['expected.blargg.unreadable']} unreadable",
    )
    check_regex(
        issues, rel, text, "onscreen summary",
        r"onscreen\.txt`\]\([^)]+\)\s*\(verdicts read off the screen: (\d+\s+of \d+ pass)",
        f"{m['expected.onscreen.pass']} of {m['expected.onscreen.total']} pass",
        flags=re.MULTILINE | re.DOTALL,
    )
    check_regex(
        issues, rel, text, "pictures summary",
        r"pictures\.txt`\]\([^)]+\)\s*\(pixel checks: (\d+ of \d+ pass)",
        f"{m['expected.pictures.pass']} of {m['expected.pictures.total']} pass",
    )
    check_regex(
        issues, rel, text, "screen unjudged",
        r"Other ROMs that report only on screen or by sound \((\d+) of them\)",
        str(m["expected.screen.unjudged"]),
    )
    check_regex(
        issues, rel, text, "accuracycoin gate",
        r"AccuracyCoin passes whole, (\d+ of \d+)",
        f"{m['expected.accuracycoin.pass']} of {m['expected.accuracycoin.total']}",
    )
    check_regex(
        issues, rel, text, "mmc3 suite",
        r"mmc3_irq_tests` \| [^|]+\| (?:\*\*)?(all \d+(?: of \d+)?|\d+ of \d+)(?:\*\*)?",
        f"all {m['suite.mmc3.pass']}",
    )
    check_regex(
        issues, rel, text, "pal_apu suite",
        r"pal_apu_tests` \| [^|]+\| (?:\*\*)?(all \d+(?: of \d+)?|\d+ of \d+)(?:\*\*)?",
        f"all {m['suite.pal_apu.pass']}",
    )


def check_svg(issues, root, m):
    rel = "docs/media/progress-dashboard.svg"
    text = read_text(os.path.join(root, rel))
    check_regex(issues, rel, text, "header LoC", r">([\d,]+) LoC · \d+ commits", fmt_int(m["repo.total_lines"]))
    check_regex(issues, rel, text, "header commits", r"LoC · (\d+) commits", str(m["git.commits"]))
    check_regex(issues, rel, text, "header axioms", r"commits · (\d+) axioms", str(m["crates.axioms"]))
    check_regex(issues, rel, text, "KPI AccuracyCoin", r">(\d+ / \d+)</text>\s*<text[^>]*>AccuracyCoin", f"{m['expected.accuracycoin.pass']} / {m['expected.accuracycoin.total']}")
    check_regex(issues, rel, text, "KPI total fns", r">(\d+ / \d+)</text>\s*<text[^>]*>Total functions", f"{m['crates.fns']} / {m['crates.fns']}")
    check_regex(issues, rel, text, "KPI crates count", r"Total functions \((\d+/\d+) crates\)", f"{m['crates.count']}/{m['crates.count']}")
    check_regex(issues, rel, text, "KPI AnTT LoC", r">([\d,]+) LoC</text>\s*<text[^>]*>AnTT specs", fmt_int(m["repo.antt_lines"]))
    check_regex(issues, rel, text, "KPI AnTT split", r">AnTT specs \(([\d.]+k\) \+ proofs \([\d.]+k)\)</text>", f"{fmt_k(m['crates.spec_lines'])}) + proofs ({fmt_k(m['crates.proof_lines'])}")
    check_regex(issues, rel, text, "TASVideos pct", r">(\d+\.\d+% of \d+ judged)</text>", f"{m['tasvideos.total.pct_matched']} of {m['tasvideos.total.matched']} judged")
    check_regex(
        issues, rel, text, "TASVideos ratnes bar",
        r"ratnes \(today\)</text>.*?font-weight=\"800\"[^>]*>(\d+/\d+)</text>",
        f"{m['tasvideos.total.pass']}/{m['tasvideos.total.total']}",
        flags=re.MULTILINE | re.DOTALL,
    )
    check_regex(issues, rel, text, "verdict ROMs", r"Verdict ROMs: (\d+/\d+) judged", f"{m['verdict.pass']}/{m['verdict.judged']}")
    check_regex(issues, rel, text, "legend partial", r">(\d+ #\[partial\])</text>", f"{m['crates.partial']} #[partial]")
    for cname in sorted(k.split(".")[1] for k in m if k.startswith("crate.") and k.endswith(".rt_lines")):
        rt = m[f"crate.{cname}.rt_lines"]
        antt = m[f"crate.{cname}.antt_lines"]
        tot = rt + antt
        check_regex(
            issues, rel, text, f"svg crate {cname} fns",
            rf">{cname}</text>\s*<text[^>]*>✓ (\d+) fns</text>",
            str(m[f"crate.{cname}.fns"]),
        )
        check_regex(
            issues, rel, text, f"svg crate {cname} lines",
            rf">{cname}</text>.*?<text[^>]*>([\d,]+ rt \+ [\d,]+ AnTT \([\d,]+ L\))</text>",
            f"{fmt_int(rt)} rt + {fmt_int(antt)} AnTT ({fmt_int(tot)} L)",
            flags=re.MULTILINE | re.DOTALL,
        )


def check_pages(root=ROOT, metrics=None):
    m = collect_metrics(root) if metrics is None else metrics
    issues = []
    check_readme(issues, root, m)
    check_comparison(issues, root, m)
    check_properties(issues, root, m)
    check_svg(issues, root, m)
    return issues


def main(argv):
    args = argv[1:]
    if args == ["--check"]:
        issues = check_pages(ROOT)
        if issues:
            for issue in issues:
                print(issue)
            return 1
        print("OK: all four pages match the tree")
        return 0
    if args == ["--tasvideos-md"]:
        print(format_tasvideos_details(ROOT))
        return 0
    if args:
        sys.stderr.write("usage: tools/status.py [--check | --tasvideos-md]\n")
        return 2
    metrics = collect_metrics(ROOT)
    for key, value in metrics.items():
        print(f"{key}\t{value}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
