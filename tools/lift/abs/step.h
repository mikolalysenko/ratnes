#ifndef LIFT_ABS_STEP_H
#define LIFT_ABS_STEP_H

#include "rom.h"
#include "state.h"
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

/*
 * Precision / resource exhaustion give-ups (abstract successor becomes Top).
 * Counted separately from R1 safety violations (UnsafeReason).
 */
typedef enum {
    GIVEUP_NONE = 0,
    GIVEUP_INPUT_TOP,
    GIVEUP_WRITE_LIMIT,
    GIVEUP_JUMP_LIMIT,
    GIVEUP_UNK_SP,
    GIVEUP_PATH_LIMIT,
    GIVEUP_STEP_LIMIT,
    GIVEUP_TOTAL_INSTR_LIMIT
} GiveUpReason;

/*
 * R1 safety check & docs/optimality.md sec 2 side-condition failures.
 * A path hitting any of these is an UNSAFE state that a certificate MUST reject.
 */
typedef enum {
    UNSAFE_NONE = 0,
    UNSAFE_PC_OUT_OF_ROM,     /* PC not in $8000..$FFFD or instruction wraps past $FFFF */
    UNSAFE_I_FLAG_CLEAR,      /* I flag is 0 or unknown at an instruction boundary / RTI */
    UNSAFE_UNOFFICIAL_OP,     /* opcode outside the 151 official 2A03 opcodes */
    UNSAFE_BRK,               /* BRK ($00) instruction */
    UNSAFE_DOUBLE_WRITE_4016, /* memory RMW instruction writing $4016 twice */
    UNSAFE_DMC_ENABLE,        /* write to $4015 with bit 4 set or unknown (enables DMC) */
    UNSAFE_SIDE_COND          /* docs/optimality.md sec 2 NMI/$2002/SP/RTI violation */
} UnsafeReason;

typedef enum {
    SC_OK = 0,
    SC_ENABLE_WITHOUT_DISABLE,
    SC_ENABLE_WITHOUT_2002,
    SC_DOUBLE_ENABLE,
    SC_DISABLE_AFTER_ENABLE,
    SC_INSTR_AFTER_ENABLE,
    SC_PPUCTRL_UNK_BIT7,
    SC_RTI_WITHOUT_ENABLE,
    SC_RTI_WRONG_SP,
    SC_RTI_WRONG_PC
} SideCondError;

typedef struct {
    uint32_t read_limit;        /* max concrete addresses to enumerate on an abstract read */
    uint32_t write_limit;       /* max concrete addresses to weak-update on an abstract write */
    uint32_t jump_limit;        /* max indirect jump / RTS / RTI targets before giving up */
    uint32_t max_paths;         /* max worklist path entries per abstract step */
    uint32_t max_instrs;        /* max instructions per single path */
    uint64_t max_total_instrs;  /* max total instructions across all paths in one step */
    uint32_t max_exits;         /* max distinct exit states before giving up */
    bool     merge_one_byte;    /* lossless 1-byte cube merging of exit states */
    bool     track_rbw;         /* record RAM bytes read-before-written */
    bool     track_forks;       /* record per-PC fork/giveup/unsafe statistics */
    bool     strict_side_cond;  /* enforce R1 safety checks & sec 2 side conditions */
    const GoalSpec *goal;       /* optional: detect mid-step goal satisfaction at instr boundaries */
} StepConfig;

static inline StepConfig step_config_default(void) {
    StepConfig c;
    c.read_limit = 64u;
    c.write_limit = 32u;
    c.jump_limit = 32u;
    c.max_paths = 2048u;
    c.max_instrs = 100000u;
    c.max_total_instrs = 2000000ull;
    c.max_exits = 512u;
    c.merge_one_byte = true;
    c.track_rbw = false;
    c.track_forks = false;
    c.strict_side_cond = true;
    c.goal = NULL;
    return c;
}

typedef struct {
    uint16_t pc;
    uint8_t  opcode;
    uint8_t  reason;      /* GiveUpReason, UnsafeReason, or ForkKind */
    uint8_t  sub_reason;  /* SideCondError or flag bit */
    uint8_t  sample_val;
    uint8_t  sample_mask;
    uint16_t sample_addr; /* RAM source address if known, else 0xFFFF */
    uint64_t count;
    uint64_t spawned;
} DiagEntry;

#define DIAG_CAP 512u

typedef struct {
    DiagEntry forks[DIAG_CAP];
    uint32_t  n_forks;
    DiagEntry giveups[DIAG_CAP];
    uint32_t  n_giveups;
    DiagEntry unsafes[DIAG_CAP];
    uint32_t  n_unsafes;
    uint64_t  total_giveups;
    uint64_t  total_unsafes;
    uint64_t  total_forks;
    uint64_t  total_read_limit_hits;
    uint64_t  total_weak_writes;
    uint64_t  total_instrs;
    /* Read-before-write bitmap across steps (1 = read before written in some step). */
    uint8_t   ram_rbw[RAM_SIZE];
    uint8_t   ram_ever_read[RAM_SIZE];
    uint8_t   ram_ever_written[RAM_SIZE];
} StepDiag;

typedef struct {
    AbsState     *exits;
    uint32_t      n_exits;
    uint32_t      cap_exits;
    bool          gave_up;
    GiveUpReason  giveup_reason;
    uint16_t      giveup_pc;
    uint16_t      giveup_src_addr; /* RAM address that caused give-up, or 0xFFFF */
    uint8_t       giveup_opcode;
    uint32_t      giveup_count;
    uint8_t       giveup_val;
    uint8_t       giveup_mask;

    bool          has_unsafe;
    UnsafeReason  unsafe_reason;
    SideCondError side_cond_err;
    uint16_t      unsafe_pc;
    uint8_t       unsafe_opcode;
    uint8_t       unsafe_val;
    uint8_t       unsafe_mask;

    bool          may_hit_goal_mid_step;
    uint16_t      first_fork_pc;
    uint8_t       first_fork_opcode;
    uint8_t       _pad_res;
    uint64_t      instrs_executed;
    uint32_t      paths_explored;
} StepResult;

void step_result_init(StepResult *res);
void step_result_free(StepResult *res);
void step_result_clear(StepResult *res);
void step_diag_init(StepDiag *d);

const char *giveup_reason_name(GiveUpReason r);
const char *unsafe_reason_name(UnsafeReason r);
const char *side_cond_name(SideCondError e);

/*
 * Run from power-on (RAM filled with `ram_fill`, CPU at RESET vector $FFFC)
 * until reaching the idle loop (JMP self with NMI enabled).
 */
bool abs_run_reset(
    const NromRom *rom,
    uint8_t ram_fill,
    const StepConfig *cfg,
    StepResult *res,
    StepDiag *diag,
    uint32_t *out_premature_nmi_windows
);

/*
 * Run one abstract NMI step from step-boundary state `in` under abstract
 * controller inputs `pad0`, `pad1`.
 * If `keep` is non-NULL, applies `keep` to each exit state before deduplicating.
 * If `res->gave_up` or `res->has_unsafe`, `res->exits` holds a single `Top` state.
 */
void abs_step_nmi(
    const NromRom *rom,
    const AbsState *in,
    Ab pad0,
    Ab pad1,
    const KeepMask *keep,
    const StepConfig *cfg,
    StepResult *res,
    StepDiag *diag
);

/*
 * Execute a single official 6502 instruction on an abstract state (for unit testing
 * transfer functions exhaustively against concrete execution).
 */
int abs_exec_single_instr(
    const NromRom *rom,
    const AbsState *in,
    AbsState *out_buf,
    int out_cap
);

#endif /* LIFT_ABS_STEP_H */
