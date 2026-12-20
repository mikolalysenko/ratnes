/*
 * bfs.h — Exact/keyed BFS (Section 5) and multi-threaded 65,536-button sweep (Section 4).
 */

#ifndef LIFT_BFS_H
#define LIFT_BFS_H

#include "instr.h"
#include "lift.h"
#include "pad.h"

#include <stddef.h>
#include <stdint.h>
#include <stdio.h>

typedef struct {
    int max_depth;
    size_t max_mem_bytes;       /* Hard memory cap (e.g. 2ULL << 30 for 2 GiB) */
    int num_threads;            /* Worker threads (0 => auto) */
    uint8_t key_byte_mask[LIFT_RAM_SIZE]; /* Per-byte bitmask (0x00=skip, 0xFF=full byte, else masked) */
    int use_budget;             /* 0 = exact (no pruning), 1 = budget-pruned (unproved measurement) */
    uint16_t pos_hi_addr;       /* High byte RAM address of progress coordinate */
    uint16_t pos_lo_addr;       /* Low byte RAM address of progress coordinate */
    int budget_W;               /* Max pixels behind reference trajectory */
    const uint16_t *ref_pos;    /* Reference 16-bit progress at depth 0..max_depth */
} BfsConfig;

/* Run BFS from `start_state`, printing per-layer statistics to `out`. */
int bfs_run(const LiftRom *rom, const LiftState *start_state, const BfsConfig *cfg, FILE *out);

/*
 * For every step s in [0, nsteps), test all 65,536 (pad1, pad2) combinations from the
 * state at step s of the trajectory driven by (step_p1[s], step_p2[s]), and count
 * distinct resulting RAM restricted to `key_byte_mask` (and optionally a second
 * mask `key_byte_mask2`, e.g. with dead button bits masked out).
 */
int buttons_sweep(const LiftRom *rom, const LiftState *init_state,
                  const uint8_t *step_p1, const uint8_t *step_p2, size_t nsteps,
                  const uint8_t key_byte_mask[LIFT_RAM_SIZE],
                  const uint8_t *key_byte_mask2,
                  int num_threads,
                  uint32_t *distinct_65536_out, uint32_t *distinct_256_out,
                  uint32_t *distinct2_65536_out, uint32_t *distinct2_256_out,
                  FILE *progress_out);

#endif /* LIFT_BFS_H */
