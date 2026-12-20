/*
 * instr.h — Instrumented lifted interpreter for Section 4 measurements:
 *   - live-in RAM bytes per step (read before written)
 *   - dynamic taint tracking (registers, flags, indexed addresses, conservative IPDOM branches)
 *   - 1-step 2048x2048 dependency matrix and least fixed-point R from seed addresses
 *   - multi-threaded 65,536-button sensitivity sweep per step
 */

#ifndef LIFT_INSTR_H
#define LIFT_INSTR_H

#include "lift.h"
#include "pad.h"

#include <stddef.h>
#include <stdint.h>
#include <stdio.h>

typedef struct {
    uint64_t w[32]; /* 2048 bits: one bit per RAM byte $0000-$07FF */
} Bitset2048;

typedef struct {
    Bitset2048 live_in;             /* Union of RAM bytes read-before-write across steps */
    Bitset2048 ever_read;           /* Union of RAM bytes ever read */
    Bitset2048 ever_written;        /* Union of RAM bytes ever written */
    Bitset2048 dep[LIFT_RAM_SIZE];  /* dep[dst] has bit src set if start-RAM[src] tainted end-RAM[dst] */
    uint8_t reg_live_in_mask;       /* Bitmask of regs read-before-write in handler: 0=A,1=X,2=Y,3=P */
    uint64_t total_steps;
    uint64_t total_branches;
    uint64_t tainted_branches;
    uint64_t ipdom_rejoins;
    uint64_t return_rejoins;
    uint64_t indirect_jumps;
    uint64_t ipdom_fallbacks;
    int max_ctop;
} InstrAccum;

typedef struct {
    uint16_t ipdom[LIFT_PRG_SIZE];  /* Static IPDOM PC ($8000-$FFFF) or 0 = REJOIN_ON_RETURN */
    uint8_t is_normal_sub[LIFT_PRG_SIZE];
} RomCfg;

static inline void bs_zero(Bitset2048 *b) {
    for (int i = 0; i < 32; i++) b->w[i] = 0;
}

static inline void bs_set(Bitset2048 *b, uint16_t idx) {
    b->w[(idx & 0x7FFu) >> 6] |= (1ULL << (idx & 63u));
}

static inline int bs_test(const Bitset2048 *b, uint16_t idx) {
    return (b->w[(idx & 0x7FFu) >> 6] >> (idx & 63u)) & 1u;
}

static inline void bs_or(Bitset2048 *dst, const Bitset2048 *src) {
    for (int i = 0; i < 32; i++) dst->w[i] |= src->w[i];
}

static inline int bs_nonzero(const Bitset2048 *b) {
    uint64_t acc = 0;
    for (int i = 0; i < 32; i++) acc |= b->w[i];
    return acc != 0;
}

static inline int bs_popcount(const Bitset2048 *b) {
    int c = 0;
    for (int i = 0; i < 32; i++) c += __builtin_popcountll(b->w[i]);
    return c;
}

/* Precompute static intra-procedural IPDOMs for all conditional branches in PRG-ROM. */
void instr_build_cfg(const LiftRom *rom, RomCfg *cfg);

/* Initialize accumulator. */
void instr_accum_init(InstrAccum *acc);

/* Execute one instrumented NMI step, updating `state` and accumulating live-in and taint deps. */
LiftError instr_step(const LiftRom *rom, const RomCfg *rcfg, const LiftConfig *cfg,
                     LiftState *state, uint8_t pad1, uint8_t pad2,
                     int conservative_no_ipdom, InstrAccum *acc);

/* Compute least fixed-point R containing `seeds` such that dep[r] subset R for all r in R. */
void instr_compute_closure(const InstrAccum *acc, const Bitset2048 *seeds, Bitset2048 *R_out);

/* Save / load InstrAccum binary (for combining across runs). */
int instr_accum_merge(InstrAccum *dst, const InstrAccum *src);

/* Format a Bitset2048 as compact hex address ranges into stdout. */
void bs_print_ranges(FILE *out, const Bitset2048 *b);

/* Parse comma-separated hex addresses/ranges (e.g. "0770,075F,071A-071C") into a Bitset2048. */
int bs_parse_list(const char *spec, Bitset2048 *out);

#endif /* LIFT_INSTR_H */
