/*
 * detectors.h — Generic anomaly detectors and write-PC attribution for machine L.
 *
 * Reuses tools/lift/exact (lift.h) for fast L execution + side-condition checks
 * and tools/lift/gap (lifted.h) for write-site PC attribution (GapWatch).
 * Contains no game-specific addresses, tables, or assumptions.
 */

#ifndef LIFT_ATTACK_DETECTORS_H
#define LIFT_ATTACK_DETECTORS_H

#include "lift.h"
#include "lifted.h"
#include "safety.h"

#include <stddef.h>
#include <stdint.h>

#define MAX_SEEN_RULES   64
#define MAX_BOUND_RULES  64
#define MAX_ALLNZ_RULES  16
#define MAX_POS_RULES    16
#define MAX_GOAL_RULES   16
#define MAX_GOAL_CONDS   12
#define MAX_POS_GATES    8
#define MAX_CHANGE_RULES 16
#define MAX_ATTR_EVENTS  256

typedef enum {
    DET_NONE = 0,
    DET_PC_LEFT_ROM = 1,
    DET_UNOFFICIAL_OP = 2,
    DET_SP_RANGE = 3,
    DET_NMI_SIDE_COND = 4,
    DET_UNSEEN_VAL = 5,
    DET_BOUND_MAX = 6,
    DET_BOUND_MIN = 7,
    DET_ALL_NONZERO = 8,
    DET_POS_LIMIT = 9,
    DET_GOAL = 10,
    DET_RANGE_CHANGE = 11,
    DET_I_FLAG_CLEAR = 12,
    DET_BRK_EXEC = 13,
    DET_RMW_4016 = 14,
    DET_DMC_START = 15,
    DET_NMI_NEST = 16,
    DET_NMI_NO_2002 = 17
} DetectorKind;

typedef struct {
    uint64_t pc_range;
    uint64_t i_clear;
    uint64_t brk_exec;
    uint64_t rmw_4016;
    uint64_t dmc_start;
    uint64_t nmi_nest;
    uint64_t nmi_no_2002;
    uint64_t unofficial_op;
    uint64_t sp_range;
} SafetyCounts;

typedef enum {
    CMP_EQ = 0,
    CMP_NE = 1,
    CMP_GE = 2,
    CMP_LE = 3,
    CMP_SAME = 4
} CmpOp;

typedef struct {
    uint16_t addr;
    uint8_t val;
    CmpOp op;
    uint8_t on_prev; /* 0 = check after step, 1 = check before step, 2 = both */
} ByteCond;

typedef struct {
    uint16_t addr;
    uint64_t allowed[4]; /* 256-bit bitmap of seen/allowed values */
} SeenRule;

typedef struct {
    uint16_t addr;
    uint8_t limit;
    uint8_t is_min; /* 0 = fire if val > limit; 1 = fire if val < limit */
    uint8_t has_gate;
    ByteCond gate;
} BoundRule;

typedef struct {
    uint16_t addr;
    uint16_t len;
    uint8_t has_gate;
    ByteCond gate;
} AllNzRule;

typedef struct {
    uint16_t hi_addr;
    uint16_t lo_addr;
    int32_t max_inc; /* fire if delta > max_inc */
    int32_t max_dec; /* if >= 0, fire if -delta > max_dec */
    ByteCond gates[MAX_POS_GATES];
    int num_gates;
} PosLimitRule;

typedef struct {
    ByteCond conds[MAX_GOAL_CONDS];
    int num_conds;
} GoalRule;

typedef struct {
    uint16_t lo_addr;
    uint16_t hi_addr;
} ChangeRangeRule;

typedef struct {
    uint8_t sp_min;
    uint8_t sp_max;
    uint8_t exact_sp; /* 1: use lift_step with sp bounds every step; 0: canary + verify */
    uint8_t check_sp; /* 1 if sp_min > 0 || sp_max < 0xFF */

    SeenRule seen[MAX_SEEN_RULES];
    int num_seen;

    BoundRule bounds[MAX_BOUND_RULES];
    int num_bounds;

    AllNzRule allnz[MAX_ALLNZ_RULES];
    int num_allnz;

    PosLimitRule pos[MAX_POS_RULES];
    int num_pos;

    GoalRule goals[MAX_GOAL_RULES];
    int num_goals;

    ChangeRangeRule changes[MAX_CHANGE_RULES];
    int num_changes;

    /* Extra addresses to include in GapWatch attribution on any hit */
    uint16_t extra_watch[32];
    int num_extra_watch;
} DetectorConfig;

typedef struct {
    DetectorKind kind;
    int rule_idx;
    uint16_t addr;
    uint16_t addr2;
    uint8_t old_val;
    uint8_t new_val;
    int32_t delta;
    LiftError lift_err;
    LiftStepInfo step_info;
    SafetyResult safety;
    GapWriteEvent writes[MAX_ATTR_EVENTS];
    size_t num_writes;
    int writes_overflow;
} DetectorHit;

void det_config_init(DetectorConfig *cfg);

/* Parsers for CLI specifications. Return 0 on success, -1 on error. */
int det_add_seen_spec(DetectorConfig *cfg, const char *spec, char *err, size_t errlen);
int det_load_seen_file(DetectorConfig *cfg, const char *path, char *err, size_t errlen);
int det_add_bound_spec(DetectorConfig *cfg, const char *spec, int is_min, char *err, size_t errlen);
int det_add_allnz_spec(DetectorConfig *cfg, const char *spec, char *err, size_t errlen);
int det_add_pos_spec(DetectorConfig *cfg, const char *spec, char *err, size_t errlen);
int det_add_goal_spec(DetectorConfig *cfg, const char *spec, char *err, size_t errlen);
int det_add_change_spec(DetectorConfig *cfg, const char *spec, char *err, size_t errlen);

/* Convert LiftState -> GapState for write-PC attribution. */
void lift_to_gap_state(const LiftState *src, GapState *dst);

/*
 * Check detectors on a step transition (before -> after) with LiftError err.
 * Returns 1 if any detector fired (populating hit->kind/rule_idx/addr/old_val/new_val/delta/lift_err),
 * 0 if clean. When cfg->check_sp && !cfg->exact_sp, uses stack canary + lift_step verification.
 */
int det_check_step(const LiftRom *rom, const DetectorConfig *cfg,
                   const LiftState *before, const LiftState *after,
                   uint8_t pad1, uint8_t pad2, LiftError err,
                   const LiftStepInfo *opt_info, const SafetyResult *opt_safety,
                   DetectorHit *hit);

void det_safety_counts_add(SafetyCounts *dst, uint32_t violations);
void det_safety_counts_format(const SafetyCounts *c, char *buf, size_t buflen);

/*
 * Perform full write-PC attribution on a detected hit by replaying the single step
 * through lift_step (side conditions + exact SP) and gap_step (GapWatch).
 */
void det_attribute_hit(const LiftRom *lrom, const GapRom *grom,
                       const DetectorConfig *cfg,
                       const LiftState *before, uint8_t pad1, uint8_t pad2,
                       DetectorHit *hit);

const char *det_kind_name(DetectorKind k);
void det_format_pad(uint8_t v, char out[9]);
int det_write_step_pad(const char *path, const uint8_t *p1, const uint8_t *p2, size_t len);

/* Build a deduplication signature hash for a hit (kind, rule, addr, val, write PCs). */
uint64_t det_hit_signature(const DetectorHit *hit);

/* Format write PCs as "PC:ADDR(old->new);..." into buf. */
void det_format_writes(const DetectorHit *hit, char *buf, size_t buflen);

#endif /* LIFT_ATTACK_DETECTORS_H */
