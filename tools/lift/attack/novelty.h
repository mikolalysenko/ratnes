/*
 * novelty.h — Generic coverage-guided novelty tracker, damage measures,
 *             and Theorem R1 / memory-safety oracles for machine L.
 *
 * Contains no game-specific addresses, values, or assumptions.
 * All watched bytes, measure targets, and dispatch exclusions come from CLI
 * options or external parameter files.
 */

#ifndef LIFT_ATTACK_NOVELTY_H
#define LIFT_ATTACK_NOVELTY_H

#include "lift.h"
#include "safety.h"

#include <stdatomic.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define NOVEL_PAIR_CAP    131072u /* 2^17 open-addressed (writer_pc, ram_addr) table */
#define NOVEL_PAIR_MASK   (NOVEL_PAIR_CAP - 1u)
#define NOVEL_DISP_CAP    32768u  /* 2^15 open-addressed (site_pc, target_pc) table */
#define NOVEL_DISP_MASK   (NOVEL_DISP_CAP - 1u)
#define NOVEL_DIDX_CAP    65536u  /* 2^16 open-addressed (site_pc, reg, idx_val) table */
#define NOVEL_DIDX_MASK   (NOVEL_DIDX_CAP - 1u)

#define NOVEL_MAX_MEAS_MAX   16
#define NOVEL_MAX_MEAS_VALS  8
#define NOVEL_MAX_MEAS_WHI   8
#define NOVEL_MAX_WHI_PCS    32
#define NOVEL_MAX_TARGETS    16
#define NOVEL_MAX_EVENTS     32

typedef enum {
    ORACLE_NONE = 0,
    ORACLE_R1_PC_RANGE = 1,
    ORACLE_R1_I_CLEAR = 2,
    ORACLE_R1_BRK = 3,
    ORACLE_R1_RMW_4016 = 4,
    ORACLE_UNOFFICIAL_OP = 5,
    ORACLE_PAGE1_NONPUSH = 6,
    ORACLE_BAD_RET_ADDR = 7,
    ORACLE_NOVEL_WATCH = 8,
    ORACLE_GOAL = 9,
    ORACLE_SP_WRAP = 10,
    ORACLE_STEP_LIMIT = 11,
    ORACLE_COUNT = 12
} NovelOracleKind;

typedef enum {
    NOVEL_NONE = 0,
    NOVEL_NEW_PAIR = 1,
    NOVEL_RANGE_EXT = 2,
    NOVEL_DISP_TARGET = 3,
    NOVEL_DISP_INDEX = 4,
    NOVEL_MEAS_MAX = 5,
    NOVEL_MEAS_VAL = 6,
    NOVEL_MEAS_WRITE_HI = 7
} NovelEventKind;

typedef struct {
    NovelEventKind kind;
    uint16_t pc;
    uint16_t addr;
    uint16_t aux;    /* target_pc, old_bound, or measure index */
    uint8_t val;
} NovelEvent;

typedef struct {
    uint16_t addr;
    uint8_t has_gate;
    uint16_t gate_addr;
    uint8_t gate_val;
    _Atomic uint8_t max_val;
    _Atomic uint16_t best_pc;
} MeasureMax;

typedef struct {
    uint16_t addr;
    uint8_t has_gate;
    uint16_t gate_addr;
    uint8_t gate_val;
    _Atomic uint64_t seen_bits[4]; /* 256-bit mask of every value written to addr */
    _Atomic uint16_t writer_pc[256];
} MeasureValues;

typedef struct {
    char name[32];
    uint16_t pcs[NOVEL_MAX_WHI_PCS];
    int num_pcs;
    uint8_t has_gate;
    uint16_t gate_addr;
    uint8_t gate_val;
    _Atomic uint16_t max_addr; /* 0xFFFF = unseen */
    _Atomic uint16_t best_pc;
    _Atomic uint8_t best_val;
} MeasureWriteHi;

typedef struct {
    uint16_t lo;
    uint16_t hi;
} TargetRange;

typedef struct {
    /* Corpus baseline (read-only during search; populated during corpus phase) */
    uint32_t corpus_pairs[NOVEL_PAIR_CAP];
    uint16_t corpus_idx_min[32768];
    uint16_t corpus_idx_max[32768];
    uint32_t corpus_disp[NOVEL_DISP_CAP];
    uint32_t corpus_didx[NOVEL_DIDX_CAP];
    uint8_t corpus_dispatch_rts[32768]; /* 1 if RTS at pc acted as non-JSR dispatch in corpus */
    uint64_t corpus_pair_count;
    uint64_t corpus_disp_count;
    uint64_t corpus_didx_count;

    /* Live search coverage (lock-free atomic updates across threads) */
    _Atomic uint32_t search_pairs[NOVEL_PAIR_CAP];
    _Atomic uint16_t search_idx_min[32768];
    _Atomic uint16_t search_idx_max[32768];
    _Atomic uint32_t search_disp[NOVEL_DISP_CAP];
    _Atomic uint32_t search_didx[NOVEL_DIDX_CAP];

    /* Configuration: watched bytes & oracle options */
    uint64_t watch_novel_mask[32]; /* 2048-bit bitmap of watched bytes for ORACLE_NOVEL_WATCH */
    uint8_t strict_rts;            /* 1: never exempt corpus dispatch RTS sites */
    uint8_t strict_page1;          /* 1: fire on ANY non-push page-1 write even if in corpus */
    uint8_t allow_page1_corpus;    /* 1: ignore corpus-seen non-push writes below SP */

    /* Generic damage measures */
    MeasureMax meas_max[NOVEL_MAX_MEAS_MAX];
    int num_meas_max;
    MeasureValues meas_vals[NOVEL_MAX_MEAS_VALS];
    int num_meas_vals;
    MeasureWriteHi meas_whi[NOVEL_MAX_MEAS_WHI];
    int num_meas_whi;
    uint8_t whi_pc_map[32768]; /* bitmask (1<<i) if pc belongs to meas_whi[i] */

    /* Optional proximity targets for chain guidance */
    TargetRange targets[NOVEL_MAX_TARGETS];
    int num_targets;

    /* Global counters */
    _Atomic uint64_t oracle_counts[ORACLE_COUNT];
    _Atomic uint64_t novel_pair_added;
    _Atomic uint64_t novel_range_ext;
    _Atomic uint64_t novel_disp_target;
    _Atomic uint64_t novel_disp_index;
} NovelCov;

typedef struct {
    NovelOracleKind oracle;
    uint16_t oracle_pc;
    uint16_t oracle_addr;
    uint8_t oracle_op;
    uint8_t oracle_val;
    uint8_t oracle_sp;

    NovelEvent events[NOVEL_MAX_EVENTS];
    int num_events;
    int novelty_score;      /* >0 if any coverage/measure improved on this step */
    int proximity_score;    /* higher when indexed writes land closer to target ranges */
    uint8_t min_sp;
    uint8_t max_sp;
} NovelStepResult;

void novel_cov_init(NovelCov *cov);
void novel_cov_freeze_corpus(NovelCov *cov);

void novel_add_watch_byte(NovelCov *cov, uint16_t addr);
int novel_load_watch_file(NovelCov *cov, const char *path, char *err, size_t errlen);
int novel_add_measure_max(NovelCov *cov, const char *spec, char *err, size_t errlen);
int novel_add_measure_values(NovelCov *cov, const char *spec, char *err, size_t errlen);
int novel_add_measure_write_hi(NovelCov *cov, const char *spec, char *err, size_t errlen);
int novel_add_target_range(NovelCov *cov, uint16_t lo, uint16_t hi);
void novel_add_dispatch_rts_pc(NovelCov *cov, uint16_t pc);

/*
 * Execute one NMI step on LiftRom / LiftState with full coverage tracking,
 * damage measures, and Theorem R1 + memory-safety oracles.
 *
 * When is_corpus == 1: populates corpus baseline tables (no oracles fired except fatal).
 * When is_corpus == 0: checks all oracles and updates live search coverage atomically.
 */
LiftError novel_step(const LiftRom *rom, LiftState *state,
                     uint8_t pad1, uint8_t pad2,
                     NovelCov *cov, int is_corpus,
                     NovelStepResult *res);

const char *novel_oracle_name(NovelOracleKind k);
const char *novel_event_name(NovelEventKind k);

#ifdef __cplusplus
}
#endif

#endif /* LIFT_ATTACK_NOVELTY_H */
