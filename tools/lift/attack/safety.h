/*
 * safety.h — Exact Theorem R1 instruction-boundary safety checks on machine L.
 *
 * Operates directly on LiftRom / LiftState from tools/lift/exact/lift.h and
 * enforces every instruction-boundary safety condition required by Theorem R1
 * (docs/optimality.md):
 *   1. PC at an instruction boundary outside $8000..$FFFD
 *   2. I flag clear at an instruction boundary (including after PLP, CLI, RTI)
 *   3. BRK ($00) executed
 *   4. Read-modify-write (abs or abs,X) whose effective address is $4016
 *   5. Sample channel started (write to $4015 with bit 4 set)
 *   6. NMI nesting (enabling NMI before RTI / while vblank set / bad RTI return)
 *      and handler returning without reading $2002 between disabling & enabling NMI
 *
 * Also checks unofficial opcodes and stack pointer wrap/bounds.
 */

#ifndef LIFT_ATTACK_SAFETY_H
#define LIFT_ATTACK_SAFETY_H

#include "lift.h"

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Bitmask bits for SafetyResult.violations */
#define SAFETY_BIT_PC_RANGE     (1u << 0) /* 1: PC outside $8000..$FFFD */
#define SAFETY_BIT_I_CLEAR      (1u << 1) /* 2: I flag clear at instruction boundary */
#define SAFETY_BIT_BRK          (1u << 2) /* 3: BRK executed */
#define SAFETY_BIT_RMW_4016     (1u << 3) /* 4: RMW abs/abs,X effective addr == $4016 */
#define SAFETY_BIT_DMC_START    (1u << 4) /* 5: write to $4015 with bit 4 set */
#define SAFETY_BIT_NMI_NEST     (1u << 5) /* 6a: NMI nesting / non-RTI work after NMI enable */
#define SAFETY_BIT_NMI_NO_2002  (1u << 6) /* 6b: NMI enabled or RTI without $2002 read after disable */
#define SAFETY_BIT_UNOFFICIAL   (1u << 7) /* unofficial opcode fetched */
#define SAFETY_BIT_SP_RANGE     (1u << 8) /* stack wrap or SP outside [sp_min, sp_max] */
#define SAFETY_BIT_STEP_LIMIT   (1u << 9) /* step instruction limit exceeded */

#define SAFETY_NUM_KINDS 9

typedef struct {
    uint32_t violations; /* bitmask of SAFETY_BIT_* seen during the step */
    uint16_t first_pc;   /* PC of first violation */
    uint16_t first_addr; /* effective/target address of first violation */
    uint8_t first_op;    /* opcode of first violation */
    uint8_t first_val;   /* written value (for $4015) or P register (for I clear) */
    uint8_t min_sp;      /* minimum SP observed during step */
    uint8_t max_sp;      /* maximum SP observed during step */
} SafetyResult;

/*
 * Check power-on reset execution (step 0) up to the idle loop with Theorem R1
 * safety checks 1..5 on every instruction boundary.
 */
LiftError safety_init(const LiftRom *rom, const LiftConfig *cfg,
                      LiftState *state, SafetyResult *res);

/*
 * Fast register-local NMI step on LiftRom / LiftState (same transition semantics
 * as lift_step_fast in tools/lift/exact/lift.c) with exact instruction-boundary
 * checks for Theorem R1 safety conditions 1..6 plus SP range tracking.
 *
 * Returns LIFT_OK if execution completed normally (check res->violations for any
 * non-fatal safety violation such as $4015 bit 4, RMW $4016, transient I=0, etc.),
 * or a LiftError if execution aborted early.
 */
LiftError safety_step(const LiftRom *rom, LiftState *state,
                      uint8_t pad1, uint8_t pad2,
                      uint8_t sp_min, uint8_t sp_max,
                      SafetyResult *res);

#ifdef __cplusplus
}
#endif

#endif /* LIFT_ATTACK_SAFETY_H */
