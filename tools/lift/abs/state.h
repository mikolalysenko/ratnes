#ifndef LIFT_ABS_STATE_H
#define LIFT_ABS_STATE_H

#include "domain.h"
#include <stdbool.h>
#include <stdint.h>
#include <string.h>

#define RAM_SIZE 2048u
#define RAM_WORDS 256u

typedef union {
    uint8_t  b[RAM_SIZE];
    uint64_t w[RAM_WORDS];
} RamPlane;

/*
 * Abstract state of L at a step boundary (idle loop, between NMI handlers).
 */
typedef struct {
    RamPlane ram_val;
    RamPlane ram_mask;
    uint16_t pc;
    uint8_t  is_top;
    uint8_t  _pad0;
    Ab a, x, y, s, p;
    Ab shift[2];
    uint8_t strobe; /* AF_0, AF_1, AF_UNK */
    uint8_t _pad1[3];
} AbsState;

/* Bitmask of which bits to KEEP at step boundaries (1 = keep, 0 = forget). */
typedef struct {
    RamPlane ram;
    uint8_t a, x, y, s, p;
    uint8_t ports; /* 0 = forget strobe & shifts, 1 = keep */
    uint8_t _pad[2];
} KeepMask;

static inline void keep_mask_all(KeepMask *km) {
    memset(km->ram.b, 0xFF, RAM_SIZE);
    km->a = 0xFFu;
    km->x = 0xFFu;
    km->y = 0xFFu;
    km->s = 0xFFu;
    km->p = 0xFFu;
    km->ports = 1u;
    km->_pad[0] = km->_pad[1] = 0u;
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
    dst->_pad1[0] = dst->_pad1[1] = dst->_pad1[2] = 0u;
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
    for (uint32_t i = 0; i < RAM_WORDS; i++) {
        h ^= st->ram_val.w[i];  h *= 1099511628211ull;
        h ^= st->ram_mask.w[i]; h *= 1099511628211ull;
    }
    return h;
}

#endif /* LIFT_ABS_STATE_H */
