#ifndef LIFT_ABS_CERT_H
#define LIFT_ABS_CERT_H

/*
 * Binary certificate format ("RATABS02") for docs/optimality.md section 3.
 *
 * Fixed-size header followed by `n_members` fixed-size AbsCertRecord entries.
 * All structs have explicit zeroed padding and _Static_assert size checks so
 * files are portable between macOS arm64 and x86-64 Linux.
 */

#include "state.h"
#include "step.h"

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define ABS_CERT_MAGIC_LEN 8u
static const uint8_t ABS_CERT_MAGIC_V1[ABS_CERT_MAGIC_LEN] = {
    'R', 'A', 'T', 'A', 'B', 'S', '0', '1'
};
static const uint8_t ABS_CERT_MAGIC[ABS_CERT_MAGIC_LEN] = {
    'R', 'A', 'T', 'A', 'B', 'S', '0', '2'
};
#define ABS_CERT_VERSION_V1 1u
#define ABS_CERT_VERSION 2u

#define CERT_MAX_REGION_EXITS 8u

typedef enum {
    CERT_CLOCK_ALL_STEPS   = 0, /* every step from power-on has cost c = 1 */
    CERT_CLOCK_AFTER_START = 1, /* c = 0 before Start seen (phase 0), c = 1 on/after Start (phase 1) */
    CERT_CLOCK_REGION      = 2  /* closed region from init_index with named exit conditions */
} CertClockMode;

/* Fixed-size file header. All multi-byte integers are little-endian on disk. */
typedef struct {
    uint8_t  magic[8];          /* "RATABS02" */
    uint32_t version;           /* ABS_CERT_VERSION (2) */
    uint32_t bound_T;           /* claimed lower bound T (0 for pure closure) */
    uint32_t n_members;         /* number of AbsCertRecord entries following header */
    uint32_t init_index;        /* index of entry member */
    uint32_t clock_mode;        /* CertClockMode */
    uint8_t  ram_fill;          /* power-on RAM fill byte (default 0x00) */
    uint8_t  _pad0[3];          /* always 0 */

    uint8_t  rom_sha1[20];      /* SHA-1 of entire iNES file */
    uint8_t  prg_sha1[20];      /* SHA-1 of canonical 32 KiB PRG-ROM */

    /* Step configuration limits used when generating & checking the certificate. */
    uint32_t read_limit;
    uint32_t write_limit;
    uint32_t jump_limit;
    uint32_t max_paths;
    uint32_t max_instrs;
    uint32_t max_exits;
    uint64_t max_total_instrs;

    GoalSpec goal;              /* 36 bytes (for ALL_STEPS / AFTER_START) */
    uint32_t n_region_exits;    /* 0..CERT_MAX_REGION_EXITS (for REGION) */
    GoalSpec region_exits[CERT_MAX_REGION_EXITS];  /* 288 bytes */
    uint32_t region_exit_h[CERT_MAX_REGION_EXITS]; /* 32 bytes: min h on each exit */
    uint32_t intra_join;        /* 0 = off, 1 = intra-step CFG join enabled */
    StepJoinKey join_key;       /* 196 bytes: RAM bytes kept separate during intra_join */
    KeepMask keep;              /* 2056 bytes (generator forget-set record) */
} AbsCertHeader;

_Static_assert(sizeof(AbsCertHeader) == 2720, "AbsCertHeader must be 2720 bytes");

/* Fixed-size member record: one abstract state + lower bound h + clock phase. */
typedef struct {
    AbsState state;             /* 8224 bytes */
    uint32_t h;                 /* lower bound on steps remaining */
    uint8_t  phase;             /* 0 = before Start / single-phase; 1 = after Start */
    uint8_t  _pad[3];           /* always 0 */
} AbsCertRecord;

_Static_assert(sizeof(AbsCertRecord) == 8232, "AbsCertRecord must be 8232 bytes");

/* Legacy v1 ("RATABS01") on-disk structures for backward-compatible loading. */
typedef struct {
    uint8_t val;
    uint8_t mask;
} AbV1;

typedef struct {
    RamPlane ram_val;
    RamPlane ram_mask;
    uint16_t pc;
    uint8_t  is_top;
    uint8_t  _pad0;
    AbV1 a, x, y, s, p;
    AbV1 shift[2];
    uint8_t strobe;
    uint8_t _pad1[5];
} AbsStateV1;

_Static_assert(sizeof(AbsStateV1) == 4120, "AbsStateV1 must be 4120 bytes");

typedef struct {
    uint8_t  magic[8];
    uint32_t version;
    uint32_t bound_T;
    uint32_t n_members;
    uint32_t init_index;
    uint32_t clock_mode;
    uint8_t  ram_fill;
    uint8_t  _pad0[3];
    uint8_t  rom_sha1[20];
    uint8_t  prg_sha1[20];
    uint32_t read_limit;
    uint32_t write_limit;
    uint32_t jump_limit;
    uint32_t max_paths;
    uint32_t max_instrs;
    uint32_t max_exits;
    uint64_t max_total_instrs;
    GoalSpec goal;
    uint32_t _pad1;
    KeepMask keep;
} AbsCertHeaderV1;

_Static_assert(sizeof(AbsCertHeaderV1) == 2200, "AbsCertHeaderV1 must be 2200 bytes");

typedef struct {
    AbsStateV1 state;
    uint32_t   h;
    uint8_t    phase;
    uint8_t    _pad[3];
} AbsCertRecordV1;

_Static_assert(sizeof(AbsCertRecordV1) == 4128, "AbsCertRecordV1 must be 4128 bytes");

static inline bool cert_upgrade_v1_state(const AbsStateV1 *v1, AbsState *out) {
    if (v1->is_top > 1u || v1->_pad0 != 0u) return false;
    for (int i = 0; i < 5; i++) if (v1->_pad1[i] != 0u) return false;
    if ((v1->a.val & (uint8_t)~v1->a.mask) != 0u ||
        (v1->x.val & (uint8_t)~v1->x.mask) != 0u ||
        (v1->y.val & (uint8_t)~v1->y.mask) != 0u ||
        (v1->s.val & (uint8_t)~v1->s.mask) != 0u ||
        (v1->p.val & (uint8_t)~v1->p.mask) != 0u ||
        (v1->shift[0].val & (uint8_t)~v1->shift[0].mask) != 0u ||
        (v1->shift[1].val & (uint8_t)~v1->shift[1].mask) != 0u) return false;
    memset(out, 0, sizeof(*out));
    out->pc = v1->pc;
    out->is_top = v1->is_top;
    out->strobe = v1->strobe;
    out->a = ab_from_kb(v1->a.val, v1->a.mask);
    out->x = ab_from_kb(v1->x.val, v1->x.mask);
    out->y = ab_from_kb(v1->y.val, v1->y.mask);
    out->s = ab_from_kb(v1->s.val, v1->s.mask);
    out->p = ab_from_kb(v1->p.val, v1->p.mask);
    out->shift[0] = ab_from_kb(v1->shift[0].val, v1->shift[0].mask);
    out->shift[1] = ab_from_kb(v1->shift[1].val, v1->shift[1].mask);
    for (uint32_t i = 0; i < RAM_SIZE; i++) {
        uint8_t rv = v1->ram_val.b[i];
        uint8_t rm = v1->ram_mask.b[i];
        if ((rv & (uint8_t)~rm) != 0u) return false;
        state_ram_set(out, (uint16_t)i, ab_from_kb(rv, rm));
    }
    return true;
}

static inline const char *cert_clock_name(uint32_t mode) {
    if (mode == CERT_CLOCK_ALL_STEPS)   return "all";
    if (mode == CERT_CLOCK_AFTER_START) return "start";
    if (mode == CERT_CLOCK_REGION)      return "region";
    return "unknown";
}

static inline const char *cert_goal_op_name(uint8_t op) {
    switch (op) {
        case GOAL_OP_EQ: return "eq";
        case GOAL_OP_NE: return "ne";
        case GOAL_OP_GE: return "ge";
        case GOAL_OP_LE: return "le";
        default:         return "??";
    }
}

static inline bool cert_parse_goal_clause(const char *s, GoalClause *out) {
    char op_s[8];
    unsigned addr = 0, val = 0;
    if (sscanf(s, "%7[^:]:%x:%x", op_s, &addr, &val) != 3) return false;
    if (addr >= RAM_SIZE || val > 0xFFu) return false;
    uint8_t op;
    if (strcmp(op_s, "eq") == 0)      op = GOAL_OP_EQ;
    else if (strcmp(op_s, "ne") == 0) op = GOAL_OP_NE;
    else if (strcmp(op_s, "ge") == 0) op = GOAL_OP_GE;
    else if (strcmp(op_s, "le") == 0) op = GOAL_OP_LE;
    else return false;
    out->addr = (uint16_t)addr;
    out->op = op;
    out->val = (uint8_t)val;
    return true;
}

static inline void cert_format_goal(const GoalSpec *g, char *buf, size_t sz) {
    if (!g || g->n_clauses == 0u) {
        snprintf(buf, sz, "none");
        return;
    }
    size_t pos = 0;
    for (uint32_t i = 0; i < g->n_clauses && pos + 16 < sz; i++) {
        if (i > 0u) buf[pos++] = ',';
        int n = snprintf(buf + pos, sz - pos, "%s:%04X:%02X",
                         cert_goal_op_name(g->clauses[i].op),
                         g->clauses[i].addr, g->clauses[i].val);
        if (n > 0) pos += (size_t)n;
    }
    buf[pos] = '\0';
}

static inline bool cert_goals_equal(const GoalSpec *a, const GoalSpec *b) {
    if (a->n_clauses != b->n_clauses) return false;
    for (uint32_t i = 0; i < a->n_clauses; i++) {
        if (a->clauses[i].addr != b->clauses[i].addr ||
            a->clauses[i].op != b->clauses[i].op ||
            a->clauses[i].val != b->clauses[i].val) return false;
    }
    return true;
}

static inline bool abs_state_is_canonical(const AbsState *st) {
    if (st->is_top > 1u) return false;
    if (!ab_is_canonical(st->a) || !ab_is_canonical(st->x) ||
        !ab_is_canonical(st->y) || !ab_is_canonical(st->s) ||
        !ab_is_canonical(st->p) || !ab_is_canonical(st->shift[0]) ||
        !ab_is_canonical(st->shift[1])) {
        return false;
    }
    if ((st->p.mask & 0x30u) != 0x30u) return false;
    if ((st->p.val  & 0x30u) != 0x20u) return false;
    if (st->strobe < 1u || st->strobe > 3u) return false;
    for (uint32_t i = 0; i < RAM_SIZE; i++) {
        Ab b = state_ram_get(st, (uint16_t)i);
        if (!ab_is_canonical(b)) return false;
    }
    if (st->is_top) {
        if (st->pc != 0u || st->a.mask != 0u || st->x.mask != 0u ||
            st->y.mask != 0u || st->s.mask != 0u || st->p.mask != 0x30u ||
            st->shift[0].mask != 0u || st->shift[1].mask != 0u || st->strobe != AF_UNK) {
            return false;
        }
        for (uint32_t i = 0; i < RAM_SIZE; i++) {
            if (st->ram_mask.b[i] != 0u || st->ram_lo.b[i] != 0u || st->ram_hi.b[i] != 0xFFu) {
                return false;
            }
        }
    }
    return true;
}

/* True iff EVERY concrete state in `st` satisfies at least one region exit condition. */
static inline bool cert_is_definite_region_exit(const AbsCertHeader *hdr, const AbsState *st,
                                                uint32_t *out_min_exit_h, uint32_t *out_exit_idx) {
    if (hdr->n_region_exits == 0u || st->is_top) return false;
    bool matched = false;
    uint32_t min_h = 0xFFFFFFFFu;
    uint32_t best_idx = 0u;
    for (uint32_t k = 0; k < hdr->n_region_exits && k < CERT_MAX_REGION_EXITS; k++) {
        if (goal_must_hold(st, &hdr->region_exits[k])) {
            if (!matched || hdr->region_exit_h[k] < min_h) {
                min_h = hdr->region_exit_h[k];
                best_idx = k;
                matched = true;
            }
        }
    }
    if (matched) {
        if (out_min_exit_h) *out_min_exit_h = min_h;
        if (out_exit_idx) *out_exit_idx = best_idx;
    }
    return matched;
}

static inline StepConfig cert_header_step_config(const AbsCertHeader *hdr) {
    StepConfig cfg = step_config_default();
    cfg.read_limit = hdr->read_limit;
    cfg.write_limit = hdr->write_limit;
    cfg.jump_limit = hdr->jump_limit;
    cfg.max_paths = hdr->max_paths;
    cfg.max_instrs = hdr->max_instrs;
    cfg.max_total_instrs = hdr->max_total_instrs;
    cfg.max_exits = hdr->max_exits;
    cfg.merge_one_byte = true;
    cfg.strict_side_cond = true;
    cfg.intra_join = (hdr->intra_join != 0u);
    cfg.join_key = hdr->join_key;
    cfg.goal = (hdr->clock_mode == CERT_CLOCK_REGION) ? NULL : &hdr->goal;
    return cfg;
}

static inline bool cert_write_file(const char *path, const AbsCertHeader *hdr,
                                   const AbsCertRecord *recs, char *err, size_t err_sz) {
    FILE *f = fopen(path, "wb");
    if (!f) {
        if (err && err_sz) snprintf(err, err_sz, "cannot open %s for writing", path);
        return false;
    }
    if (fwrite(hdr, sizeof(AbsCertHeader), 1, f) != 1) {
        if (err && err_sz) snprintf(err, err_sz, "failed writing certificate header");
        fclose(f);
        return false;
    }
    if (hdr->n_members > 0u) {
        if (fwrite(recs, sizeof(AbsCertRecord), hdr->n_members, f) != hdr->n_members) {
            if (err && err_sz) snprintf(err, err_sz, "failed writing certificate records");
            fclose(f);
            return false;
        }
    }
    if (fclose(f) != 0) {
        if (err && err_sz) snprintf(err, err_sz, "failed closing %s", path);
        return false;
    }
    return true;
}

static inline bool cert_read_file(const char *path, AbsCertHeader *hdr,
                                  AbsCertRecord **out_recs, char *err, size_t err_sz) {
    *out_recs = NULL;
    FILE *f = fopen(path, "rb");
    if (!f) {
        snprintf(err, err_sz, "cannot open certificate: %s", path);
        return false;
    }
    uint8_t magic[ABS_CERT_MAGIC_LEN];
    if (fread(magic, 1, ABS_CERT_MAGIC_LEN, f) != ABS_CERT_MAGIC_LEN) {
        snprintf(err, err_sz, "truncated certificate header");
        fclose(f);
        return false;
    }
    rewind(f);

    bool is_v1 = (memcmp(magic, ABS_CERT_MAGIC_V1, ABS_CERT_MAGIC_LEN) == 0);
    bool is_v2 = (memcmp(magic, ABS_CERT_MAGIC, ABS_CERT_MAGIC_LEN) == 0);
    if (!is_v1 && !is_v2) {
        snprintf(err, err_sz, "bad certificate magic (expected RATABS01 or RATABS02)");
        fclose(f);
        return false;
    }

    if (is_v1) {
        AbsCertHeaderV1 h1;
        if (fread(&h1, sizeof(AbsCertHeaderV1), 1, f) != 1) {
            snprintf(err, err_sz, "truncated v1 certificate header");
            fclose(f);
            return false;
        }
        if (h1.version != ABS_CERT_VERSION_V1) {
            snprintf(err, err_sz, "unsupported v1 certificate version %u", h1.version);
            fclose(f);
            return false;
        }
        if (h1._pad0[0] || h1._pad0[1] || h1._pad0[2] || h1._pad1 != 0u) {
            snprintf(err, err_sz, "non-zero padding in v1 certificate header");
            fclose(f);
            return false;
        }
        memset(hdr, 0, sizeof(*hdr));
        memcpy(hdr->magic, ABS_CERT_MAGIC, ABS_CERT_MAGIC_LEN);
        hdr->version = ABS_CERT_VERSION;
        hdr->bound_T = h1.bound_T;
        hdr->n_members = h1.n_members;
        hdr->init_index = h1.init_index;
        hdr->clock_mode = h1.clock_mode;
        hdr->ram_fill = h1.ram_fill;
        memcpy(hdr->rom_sha1, h1.rom_sha1, 20);
        memcpy(hdr->prg_sha1, h1.prg_sha1, 20);
        hdr->read_limit = h1.read_limit;
        hdr->write_limit = h1.write_limit;
        hdr->jump_limit = h1.jump_limit;
        hdr->max_paths = h1.max_paths;
        hdr->max_instrs = h1.max_instrs;
        hdr->max_exits = h1.max_exits;
        hdr->max_total_instrs = h1.max_total_instrs;
        hdr->goal = h1.goal;
        hdr->keep = h1.keep;
    } else {
        if (fread(hdr, sizeof(AbsCertHeader), 1, f) != 1) {
            snprintf(err, err_sz, "truncated certificate header");
            fclose(f);
            return false;
        }
        if (hdr->version != ABS_CERT_VERSION) {
            snprintf(err, err_sz, "unsupported certificate version %u", hdr->version);
            fclose(f);
            return false;
        }
        if (hdr->_pad0[0] || hdr->_pad0[1] || hdr->_pad0[2]) {
            snprintf(err, err_sz, "non-zero padding in certificate header");
            fclose(f);
            return false;
        }
    }
    if (hdr->n_members == 0u || hdr->n_members > 1000000u) {
        snprintf(err, err_sz, "invalid n_members %u", hdr->n_members);
        fclose(f);
        return false;
    }
    if (hdr->init_index >= hdr->n_members) {
        snprintf(err, err_sz, "init_index %u >= n_members %u", hdr->init_index, hdr->n_members);
        fclose(f);
        return false;
    }
    if (hdr->clock_mode != CERT_CLOCK_ALL_STEPS &&
        hdr->clock_mode != CERT_CLOCK_AFTER_START &&
        hdr->clock_mode != CERT_CLOCK_REGION) {
        snprintf(err, err_sz, "invalid clock_mode %u", hdr->clock_mode);
        fclose(f);
        return false;
    }
    if (hdr->clock_mode != CERT_CLOCK_REGION) {
        if (hdr->goal.n_clauses == 0u || hdr->goal.n_clauses > GOAL_MAX_CLAUSES) {
            snprintf(err, err_sz, "invalid goal.n_clauses %u", hdr->goal.n_clauses);
            fclose(f);
            return false;
        }
        for (uint32_t i = 0; i < hdr->goal.n_clauses; i++) {
            if (hdr->goal.clauses[i].addr >= RAM_SIZE || hdr->goal.clauses[i].op > GOAL_OP_LE) {
                snprintf(err, err_sz, "invalid goal clause %u", i);
                fclose(f);
                return false;
            }
        }
    } else {
        if (hdr->n_region_exits > CERT_MAX_REGION_EXITS) {
            snprintf(err, err_sz, "invalid n_region_exits %u", hdr->n_region_exits);
            fclose(f);
            return false;
        }
        for (uint32_t k = 0; k < hdr->n_region_exits; k++) {
            if (hdr->region_exits[k].n_clauses == 0u ||
                hdr->region_exits[k].n_clauses > GOAL_MAX_CLAUSES) {
                snprintf(err, err_sz, "invalid region_exits[%u].n_clauses", k);
                fclose(f);
                return false;
            }
            for (uint32_t i = 0; i < hdr->region_exits[k].n_clauses; i++) {
                if (hdr->region_exits[k].clauses[i].addr >= RAM_SIZE ||
                    hdr->region_exits[k].clauses[i].op > GOAL_OP_LE) {
                    snprintf(err, err_sz, "invalid region_exits[%u] clause %u", k, i);
                    fclose(f);
                    return false;
                }
            }
        }
    }

    if (hdr->intra_join > 1u || hdr->join_key.len > STEP_JOIN_KEY_MAX) {
        snprintf(err, err_sz, "invalid intra_join / join_key header");
        fclose(f);
        return false;
    }
    for (uint32_t i = 0; i < hdr->join_key.len; i++) {
        if (hdr->join_key.addr[i] >= RAM_SIZE) {
            snprintf(err, err_sz, "invalid join_key address");
            fclose(f);
            return false;
        }
    }

    AbsCertRecord *recs = (AbsCertRecord *)malloc((size_t)hdr->n_members * sizeof(AbsCertRecord));
    if (!recs) {
        snprintf(err, err_sz, "out of memory for %u records", hdr->n_members);
        fclose(f);
        return false;
    }
    if (is_v1) {
        /* Read v1 records in 256-record chunks to avoid doubling peak RAM. */
        AbsCertRecordV1 buf[256];
        uint32_t done = 0u;
        while (done < hdr->n_members) {
            uint32_t chunk = hdr->n_members - done;
            if (chunk > 256u) chunk = 256u;
            if (fread(buf, sizeof(AbsCertRecordV1), chunk, f) != chunk) {
                snprintf(err, err_sz, "truncated v1 certificate records at %u", done);
                free(recs);
                fclose(f);
                return false;
            }
            for (uint32_t j = 0; j < chunk; j++) {
                if (buf[j]._pad[0] || buf[j]._pad[1] || buf[j]._pad[2] ||
                    !cert_upgrade_v1_state(&buf[j].state, &recs[done + j].state)) {
                    snprintf(err, err_sz, "non-canonical v1 record %u", done + j);
                    free(recs);
                    fclose(f);
                    return false;
                }
                recs[done + j].h = buf[j].h;
                recs[done + j].phase = buf[j].phase;
                recs[done + j]._pad[0] = 0u;
                recs[done + j]._pad[1] = 0u;
                recs[done + j]._pad[2] = 0u;
            }
            done += chunk;
        }
    } else {
        if (fread(recs, sizeof(AbsCertRecord), hdr->n_members, f) != hdr->n_members) {
            snprintf(err, err_sz, "truncated certificate records");
            free(recs);
            fclose(f);
            return false;
        }
    }
    uint8_t extra;
    if (fread(&extra, 1, 1, f) == 1) {
        snprintf(err, err_sz, "trailing bytes after certificate records");
        free(recs);
        fclose(f);
        return false;
    }
    fclose(f);
    *out_recs = recs;
    return true;
}

#endif /* LIFT_ABS_CERT_H */
