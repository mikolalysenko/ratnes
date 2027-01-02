/*
 * core.h — shared declarations for tools/lift/sym2.
 *
 * sym2 measures facts about one game on the lifted machine L of docs/optimality.md. It runs the
 * exact interpreter of tools/lift/exact unchanged: core.c includes ../exact/lift.c textually and
 * drives its exec_one() one instruction at a time, so that every RAM access can be attributed to
 * the instruction (PC) that made it.
 *
 * The tool holds no game knowledge. Every address it watches, every class key and every contract
 * comes from a private configuration file (see README.md).
 *
 * Hardware references for the machine itself are in ../exact/lift.h:
 *   https://www.nesdev.org/wiki/CPU_memory_map
 *   https://www.nesdev.org/wiki/CPU_interrupts
 *   https://www.nesdev.org/wiki/6502_instructions (addressing modes decoded in core.c)
 */
#ifndef SYM2_CORE_H
#define SYM2_CORE_H

/* Call once before running the interpreter or starting worker threads. */
void sym_init_tables(void);

#include "lift.h"

#include <stddef.h>
#include <stdint.h>

#define SYM_MAX_EV 8192

typedef struct {
    uint16_t pc;
    uint16_t addr;
    uint8_t old_val;
    uint8_t new_val;
} SymWrite;

typedef struct {
    uint64_t watch[32];      /* RAM bytes whose writes are recorded */
    SymWrite ev[SYM_MAX_EV];
    int nev;
    int overflow;
    int track_live;          /* record read-before-write RAM bytes */
    uint64_t written[32];
    uint64_t live_in[32];
    int stop_pc;             /* -1: none; else stop before executing this PC (mid-step capture) */
    int stopped;
    uint8_t *cover;          /* optional 8 KiB bitmap: PCs executed */
    uint16_t *wlo, *whi;     /* optional per-PC lowest/highest address written (wlo starts at 0xFFFF) */
    uint8_t *xy;             /* optional per-PC X low/high, Y low/high, S low/high on execution (6 bytes per PC) */
} SymHook;

static inline void bits_set(uint64_t *b, unsigned i) { b[(i & 0x7FFu) >> 6] |= 1ULL << (i & 63u); }
static inline int bits_has(const uint64_t *b, unsigned i) { return (int)((b[(i & 0x7FFu) >> 6] >> (i & 63u)) & 1u); }

/* RAM accesses one instruction is about to make, decoded from the state before it runs. */
typedef struct {
    int nr, nw;
    uint16_t r[4];
    uint16_t w[3];
} SymAccess;

void sym_decode(const LiftRom *rom, const LiftState *st, SymAccess *out);

/* One NMI step, as lift_step, with an optional hook. Returns the lift error. With hook->stop_pc
 * set, returns LIFT_OK and sets hook->stopped when the handler reaches that PC (state mid-step). */
LiftError sym_step(const LiftRom *rom, const LiftConfig *cfg, LiftState *st, uint8_t pad1,
                   uint8_t pad2, SymHook *hook);

/* Run instructions from the current state until pc == exit_pc (exit_pc >= 0) or until an RTS
 * leaves the frame of the entry stack pointer s0. Returns 0 on exit, 1 on instruction limit,
 * 2 on an interpreter error. */
int sym_run_routine(const LiftRom *rom, const LiftConfig *cfg, LiftState *st, int exit_pc,
                    uint8_t s0, uint32_t limit, SymHook *hook);

#endif
