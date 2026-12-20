#ifndef LIFT_ABS_STATE_H
#define LIFT_ABS_STATE_H

#include "domain.h"
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

#define RAM_SIZE 2048u
#define RAM_WORDS 256u

typedef union {
    uint8_t  b[RAM_SIZE];
    uint64_t w[RAM_WORDS];
} RamPlane;

_Static_assert(sizeof(RamPlane) == 2048, "RamPlane must be 2048 bytes");

/*
 * Abstract state of L at a step boundary (idle loop, between NMI handlers).
 * All padding bytes are explicit and kept zeroed for portable bytewise hashing/serialization.
 */
typedef struct {
    RamPlane ram_val;   /* offset 0..2047 */
    RamPlane ram_mask;  /* offset 2048..4095 */
    uint16_t pc;        /* offset 4096..4097 */
    uint8_t  is_top;    /* offset 4098 */
    uint8_t  _pad0;     /* offset 4099 (always 0) */
    Ab a, x, y, s, p;   /* offset 4100..4109 */
    Ab shift[2];        /* offset 4110..4113 */
    uint8_t strobe;     /* offset 4114 (AF_0, AF_1, AF_UNK) */
    uint8_t _pad1[5];   /* offset 4115..4119 (always 0) */
} AbsState;

_Static_assert(sizeof(AbsState) == 4120, "AbsState must be 4120 bytes with no hidden padding");

/* Bitmask of which bits to KEEP at step boundaries (1 = keep, 0 = forget). */
typedef struct {
    RamPlane ram;       /* offset 0..2047 */
    uint8_t a, x, y, s, p;
    uint8_t ports;      /* 0 = forget strobe & shifts, 1 = keep */
    uint8_t _pad[2];    /* always 0 */
} KeepMask;

_Static_assert(sizeof(KeepMask) == 2056, "KeepMask must be 2056 bytes with no hidden padding");

static inline void state_zero_pad(AbsState *st) {
    st->_pad0 = 0u;
    memset(st->_pad1, 0, sizeof(st->_pad1));
}

static inline void keep_mask_all(KeepMask *km) {
    memset(km, 0, sizeof(*km));
    memset(km->ram.b, 0xFF, RAM_SIZE);
    km->a = 0xFFu;
    km->x = 0xFFu;
    km->y = 0xFFu;
    km->s = 0xFFu;
    km->p = 0xFFu;
    km->ports = 1u;
}

static inline void state_set_top(AbsState *st) {
    memset(st, 0, sizeof(*st));
    st->is_top = 1u;
    st->p.val = 0x20u;
    st->p.mask = 0x30u;
    st->strobe = AF_UNK;
}

static inline Ab state_ram_get(const AbsState *st, uint16_t addr) {
    uint16_t idx = (uint16_t)(addr & 0x7FFu);
    Ab r = { st->ram_val.b[idx], st->ram_mask.b[idx] };
    return r;
}

static inline void state_ram_set(AbsState *st, uint16_t addr, Ab v) {
    uint16_t idx = (uint16_t)(addr & 0x7FFu);
    st->ram_val.b[idx] = v.val;
    st->ram_mask.b[idx] = v.mask;
}

static inline void state_ram_join(AbsState *st, uint16_t addr, Ab v) {
    uint16_t idx = (uint16_t)(addr & 0x7FFu);
    Ab cur = { st->ram_val.b[idx], st->ram_mask.b[idx] };
    Ab j = ab_join(cur, v);
    st->ram_val.b[idx] = j.val;
    st->ram_mask.b[idx] = j.mask;
}

static inline void state_apply_keep(AbsState *st, const KeepMask *km) {
    if (st->is_top) return;
    for (uint32_t i = 0; i < RAM_WORDS; i++) {
        uint64_t m = st->ram_mask.w[i] & km->ram.w[i];
        st->ram_mask.w[i] = m;
        st->ram_val.w[i] &= m;
    }
    st->a.mask &= km->a; st->a.val &= st->a.mask;
    st->x.mask &= km->x; st->x.val &= st->x.mask;
    st->y.mask &= km->y; st->y.val &= st->y.mask;
    st->s.mask &= km->s; st->s.val &= st->s.mask;
    uint8_t pm = (uint8_t)((st->p.mask & km->p) | 0x30u);
    st->p.mask = pm;
    st->p.val = (uint8_t)(((st->p.val & pm) | 0x20u) & (uint8_t)~0x10u);
    if (!km->ports) {
        st->shift[0] = ab_top();
        st->shift[1] = ab_top();
        st->strobe = AF_UNK;
    }
    state_zero_pad(st);
}

/* True iff a <= b (every concrete state in a is in b). */
static inline bool state_subset(const AbsState *a, const AbsState *b) {
    if (b->is_top) return true;
    if (a->is_top) return false;
    if (a->pc != b->pc) return false;
    if (!ab_subset(a->a, b->a)) return false;
    if (!ab_subset(a->x, b->x)) return false;
    if (!ab_subset(a->y, b->y)) return false;
    if (!ab_subset(a->s, b->s)) return false;
    if (!ab_subset(a->p, b->p)) return false;
    if (!ab_subset(a->shift[0], b->shift[0])) return false;
    if (!ab_subset(a->shift[1], b->shift[1])) return false;
    if ((a->strobe & b->strobe) != a->strobe) return false;
    for (uint32_t i = 0; i < RAM_WORDS; i++) {
        uint64_t bm = b->ram_mask.w[i];
        if ((a->ram_mask.w[i] & bm) != bm) return false;
        if ((a->ram_val.w[i] & bm) != b->ram_val.w[i]) return false;
    }
    return true;
}

static inline bool state_eq(const AbsState *a, const AbsState *b) {
    if (a->is_top != b->is_top) return false;
    if (a->is_top) return true;
    if (a->pc != b->pc) return false;
    if (!ab_eq(a->a, b->a) || !ab_eq(a->x, b->x) || !ab_eq(a->y, b->y) ||
        !ab_eq(a->s, b->s) || !ab_eq(a->p, b->p) ||
        !ab_eq(a->shift[0], b->shift[0]) || !ab_eq(a->shift[1], b->shift[1]) ||
        a->strobe != b->strobe) {
        return false;
    }
    return memcmp(a->ram_val.b, b->ram_val.b, RAM_SIZE) == 0 &&
           memcmp(a->ram_mask.b, b->ram_mask.b, RAM_SIZE) == 0;
}

static inline void state_join(AbsState *dst, const AbsState *a, const AbsState *b) {
    if (a->is_top || b->is_top || a->pc != b->pc) {
        state_set_top(dst);
        return;
    }
    dst->is_top = 0u;
    dst->_pad0 = 0u;
    dst->pc = a->pc;
    dst->a = ab_join(a->a, b->a);
    dst->x = ab_join(a->x, b->x);
    dst->y = ab_join(a->y, b->y);
    dst->s = ab_join(a->s, b->s);
    dst->p = ab_join(a->p, b->p);
    dst->shift[0] = ab_join(a->shift[0], b->shift[0]);
    dst->shift[1] = ab_join(a->shift[1], b->shift[1]);
    dst->strobe = (uint8_t)(a->strobe | b->strobe);
    memset(dst->_pad1, 0, sizeof(dst->_pad1));
    for (uint32_t i = 0; i < RAM_WORDS; i++) {
        uint64_t m = a->ram_mask.w[i] & b->ram_mask.w[i] & ~(a->ram_val.w[i] ^ b->ram_val.w[i]);
        dst->ram_mask.w[i] = m;
        dst->ram_val.w[i]  = a->ram_val.w[i] & m;
    }
}

static inline bool state_contains_ram(const AbsState *st, const uint8_t concrete_ram[RAM_SIZE]) {
    if (st->is_top) return true;
    for (uint32_t i = 0; i < RAM_SIZE; i++) {
        if ((uint8_t)(concrete_ram[i] & st->ram_mask.b[i]) != st->ram_val.b[i]) {
            return false;
        }
    }
    return true;
}

static inline uint64_t state_hash(const AbsState *st) {
    if (st->is_top) return 0xDEADBEEFCAFEBABEull;
    uint64_t h = 14695981039346656037ull;
    uint64_t meta = ((uint64_t)st->pc) |
                    ((uint64_t)st->a.val << 16) | ((uint64_t)st->a.mask << 24) |
                    ((uint64_t)st->x.val << 32) | ((uint64_t)st->x.mask << 40) |
                    ((uint64_t)st->y.val << 48) | ((uint64_t)st->y.mask << 56);
    h ^= meta; h *= 1099511628211ull;
    uint64_t meta2 = ((uint64_t)st->s.val) | ((uint64_t)st->s.mask << 8) |
                     ((uint64_t)st->p.val << 16) | ((uint64_t)st->p.mask << 24) |
                     ((uint64_t)st->shift[0].val << 32) | ((uint64_t)st->shift[0].mask << 40) |
                     ((uint64_t)st->shift[1].val << 48) | ((uint64_t)st->strobe << 56);
    h ^= meta2; h *= 1099511628211ull;
    h ^= (uint64_t)st->shift[1].mask; h *= 1099511628211ull;
    for (uint32_t i = 0; i < RAM_WORDS; i++) {
        h ^= st->ram_val.w[i];  h *= 1099511628211ull;
        h ^= st->ram_mask.w[i]; h *= 1099511628211ull;
    }
    return h;
}

/* Goal predicate: conjunction of up to 8 RAM-byte clauses (eq / ne / ge / le). */
#define GOAL_MAX_CLAUSES 8u

typedef enum {
    GOAL_OP_EQ = 0,
    GOAL_OP_NE = 1,
    GOAL_OP_GE = 2,
    GOAL_OP_LE = 3
} GoalOp;

typedef struct {
    uint16_t addr;   /* 0x0000..0x07FF */
    uint8_t  op;     /* GoalOp */
    uint8_t  val;
} GoalClause;

_Static_assert(sizeof(GoalClause) == 4, "GoalClause must be 4 bytes");

typedef struct {
    uint32_t   n_clauses;
    GoalClause clauses[GOAL_MAX_CLAUSES];
} GoalSpec;

_Static_assert(sizeof(GoalSpec) == 36, "GoalSpec must be 36 bytes");

/* Sound over-approximation: true if ANY concrete state in `st` can satisfy ALL clauses. */
static inline bool goal_may_hold(const AbsState *st, const GoalSpec *g) {
    if (!g || g->n_clauses == 0u) return false;
    if (st->is_top) return true;
    for (uint32_t i = 0; i < g->n_clauses; i++) {
        Ab b = state_ram_get(st, g->clauses[i].addr);
        uint8_t v = g->clauses[i].val;
        switch (g->clauses[i].op) {
            case GOAL_OP_EQ:
                if (!ab_contains(b, v)) return false;
                break;
            case GOAL_OP_NE:
                if (ab_is_known(b) && b.val == v) return false;
                break;
            case GOAL_OP_GE:
                if (ab_hi(b) < v) return false;
                break;
            case GOAL_OP_LE:
                if (ab_lo(b) > v) return false;
                break;
            default:
                return true;
        }
    }
    return true;
}

#endif /* LIFT_ABS_STATE_H */
