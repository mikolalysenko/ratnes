#ifndef LIFT_ABS_DOMAIN_H
#define LIFT_ABS_DOMAIN_H

#include <stdbool.h>
#include <stdint.h>

/*
 * Known-bits abstract domain for an 8-bit value.
 * Invariant: (val & ~mask) == 0.
 *   mask bit = 1: bit is known, value is in `val`.
 *   mask bit = 0: bit is unknown, `val` bit is 0.
 * Equivalently:
 *   lo = val            (must-be-1 bits, minimum concrete value)
 *   hi = val | ~mask    (may-be-1 bits,  maximum concrete value)
 */
typedef struct {
    uint8_t val;
    uint8_t mask;
} Ab;

/* Abstract single bit / flag as a 2-bit set of possible values. */
#define AF_EMPTY 0u
#define AF_0     1u
#define AF_1     2u
#define AF_UNK   3u

static inline Ab ab_const(uint8_t v) {
    Ab r = { v, 0xFFu };
    return r;
}

static inline Ab ab_top(void) {
    Ab r = { 0x00u, 0x00u };
    return r;
}

static inline uint8_t ab_lo(Ab a) {
    return a.val;
}

static inline uint8_t ab_hi(Ab a) {
    return (uint8_t)(a.val | (uint8_t)~a.mask);
}

static inline Ab ab_from_lohi(uint8_t lo, uint8_t hi) {
    Ab r;
    r.mask = (uint8_t)~(lo ^ hi);
    r.val  = (uint8_t)(lo & r.mask);
    return r;
}

static inline bool ab_is_known(Ab a) {
    return a.mask == 0xFFu;
}

static inline bool ab_contains(Ab a, uint8_t c) {
    return (uint8_t)(c & a.mask) == a.val;
}

/* True iff every concrete value in `a` is also in `b` (a <= b). */
static inline bool ab_subset(Ab a, Ab b) {
    return ((a.mask & b.mask) == b.mask) && ((uint8_t)(a.val & b.mask) == b.val);
}

static inline bool ab_eq(Ab a, Ab b) {
    return a.val == b.val && a.mask == b.mask;
}

static inline Ab ab_join(Ab a, Ab b) {
    uint8_t m = (uint8_t)(a.mask & b.mask & (uint8_t)~(a.val ^ b.val));
    Ab r = { (uint8_t)(a.val & m), m };
    return r;
}

/* Intersection of `a` and `b`. Returns false if empty. */
static inline bool ab_meet(Ab a, Ab b, Ab *out) {
    uint8_t both = (uint8_t)(a.mask & b.mask);
    if (((a.val ^ b.val) & both) != 0u) {
        return false;
    }
    uint8_t m = (uint8_t)(a.mask | b.mask);
    out->val  = (uint8_t)((a.val | b.val) & m);
    out->mask = m;
    return true;
}

static inline int ab_unk_bits(Ab a) {
    return __builtin_popcount((unsigned)(uint8_t)~a.mask);
}

static inline uint32_t ab_count(Ab a) {
    return 1u << ab_unk_bits(a);
}

/* Enumerate concrete values in `a` into `out` (caller provides space for ab_count(a)). */
static inline uint32_t ab_enumerate(Ab a, uint8_t *out) {
    uint8_t unk = (uint8_t)~a.mask;
    uint32_t n = 0;
    uint8_t sub = 0;
    for (;;) {
        out[n++] = (uint8_t)(a.val | sub);
        if (sub == unk) break;
        sub = (uint8_t)((sub - unk) & unk);
    }
    return n;
}

/* Single bit extraction / insertion. */
static inline uint8_t af_from_bit(Ab a, int bit) {
    uint8_t b = (uint8_t)(1u << bit);
    if ((a.mask & b) == 0u) return AF_UNK;
    return (a.val & b) ? AF_1 : AF_0;
}

static inline Ab ab_set_bit(Ab a, int bit, uint8_t f) {
    uint8_t b = (uint8_t)(1u << bit);
    if (f == AF_0) {
        a.mask |= b;
        a.val  &= (uint8_t)~b;
    } else if (f == AF_1) {
        a.mask |= b;
        a.val  |= b;
    } else {
        a.mask &= (uint8_t)~b;
        a.val  &= (uint8_t)~b;
    }
    return a;
}

static inline bool ab_refine_bit(Ab a, int bit, uint8_t f, Ab *out) {
    uint8_t cur = af_from_bit(a, bit);
    uint8_t m = (uint8_t)(cur & f);
    if (m == AF_EMPTY) return false;
    *out = ab_set_bit(a, bit, m);
    return true;
}

/* Bitwise operations (exact in known-bits). */
static inline Ab ab_not(Ab a) {
    Ab r = { (uint8_t)((~a.val) & a.mask), a.mask };
    return r;
}

static inline Ab ab_and(Ab a, Ab b) {
    return ab_from_lohi((uint8_t)(ab_lo(a) & ab_lo(b)), (uint8_t)(ab_hi(a) & ab_hi(b)));
}

static inline Ab ab_or(Ab a, Ab b) {
    return ab_from_lohi((uint8_t)(ab_lo(a) | ab_lo(b)), (uint8_t)(ab_hi(a) | ab_hi(b)));
}

static inline Ab ab_xor(Ab a, Ab b) {
    uint8_t m = (uint8_t)(a.mask & b.mask);
    Ab r = { (uint8_t)((a.val ^ b.val) & m), m };
    return r;
}

/* Z and N flags from a byte value. */
static inline uint8_t ab_flag_z(Ab a) {
    if (a.val != 0u) return AF_0;
    if (a.mask == 0xFFu) return AF_1;
    return AF_UNK;
}

static inline uint8_t ab_flag_n(Ab a) {
    return af_from_bit(a, 7);
}

/* Shifts & rotates (exact). */
static inline Ab ab_asl(Ab a, uint8_t *c_out) {
    *c_out = af_from_bit(a, 7);
    Ab r = { (uint8_t)(a.val << 1), (uint8_t)((a.mask << 1) | 0x01u) };
    return r;
}

static inline Ab ab_lsr(Ab a, uint8_t *c_out) {
    *c_out = af_from_bit(a, 0);
    Ab r = { (uint8_t)(a.val >> 1), (uint8_t)((a.mask >> 1) | 0x80u) };
    return r;
}

static inline Ab ab_rol(Ab a, uint8_t c_in, uint8_t *c_out) {
    *c_out = af_from_bit(a, 7);
    uint8_t b0_val  = (c_in == AF_1) ? 0x01u : 0x00u;
    uint8_t b0_mask = (c_in != AF_UNK) ? 0x01u : 0x00u;
    Ab r = { (uint8_t)((a.val << 1) | b0_val), (uint8_t)((a.mask << 1) | b0_mask) };
    return r;
}

static inline Ab ab_ror(Ab a, uint8_t c_in, uint8_t *c_out) {
    *c_out = af_from_bit(a, 0);
    uint8_t b7_val  = (c_in == AF_1) ? 0x80u : 0x00u;
    uint8_t b7_mask = (c_in != AF_UNK) ? 0x80u : 0x00u;
    Ab r = { (uint8_t)((a.val >> 1) | b7_val), (uint8_t)((a.mask >> 1) | b7_mask) };
    return r;
}

/*
 * Exact known-bits addition: a + b + c_in (2A03 binary mode, no decimal).
 * Outputs result byte, C, V, Z, N flags.
 */
typedef struct {
    Ab res;
    uint8_t c;
    uint8_t v;
    uint8_t z;
    uint8_t n;
} AbAdcResult;

static inline AbAdcResult ab_adc(Ab a, Ab b, uint8_t c_in) {
    uint16_t lo_a = ab_lo(a), hi_a = ab_hi(a);
    uint16_t lo_b = ab_lo(b), hi_b = ab_hi(b);
    uint16_t c_lo = (c_in == AF_1) ? 1u : 0u;
    uint16_t c_hi = (c_in != AF_0) ? 1u : 0u;

    uint16_t sum_min = (uint16_t)(lo_a + lo_b + c_lo);
    uint16_t sum_max = (uint16_t)(hi_a + hi_b + c_hi);

    uint16_t unk_a = hi_a ^ lo_a;
    uint16_t unk_b = hi_b ^ lo_b;
    uint16_t carry_min = sum_min ^ lo_a ^ lo_b;
    uint16_t carry_max = sum_max ^ hi_a ^ hi_b;

    uint16_t unk_res = (uint16_t)((unk_a | unk_b | (carry_min ^ carry_max)) & 0xFFu);
    AbAdcResult out;
    out.res.mask = (uint8_t)(~unk_res & 0xFFu);
    out.res.val  = (uint8_t)(sum_min & out.res.mask);

    out.c = (uint8_t)(((sum_min >= 0x100u) ? AF_1 : AF_0) |
                      ((sum_max >= 0x100u) ? AF_1 : AF_0));

    uint8_t c7_lo = (uint8_t)((carry_min >> 7) & 1u);
    uint8_t c7_hi = (uint8_t)((carry_max >> 7) & 1u);
    uint8_t a7_lo = (uint8_t)((lo_a >> 7) & 1u);
    uint8_t a7_hi = (uint8_t)((hi_a >> 7) & 1u);
    uint8_t b7_lo = (uint8_t)((lo_b >> 7) & 1u);
    uint8_t b7_hi = (uint8_t)((hi_b >> 7) & 1u);
    uint8_t v_out = 0u;
    for (uint8_t a7 = a7_lo; a7 <= a7_hi; a7++) {
        for (uint8_t b7 = b7_lo; b7 <= b7_hi; b7++) {
            for (uint8_t c7 = c7_lo; c7 <= c7_hi; c7++) {
                uint8_t c8 = (uint8_t)((a7 & b7) | (a7 & c7) | (b7 & c7));
                v_out |= (c7 ^ c8) ? AF_1 : AF_0;
            }
        }
    }
    out.v = v_out;
    out.n = ab_flag_n(out.res);
    out.z = ab_flag_z(out.res);
    if (out.z == AF_UNK) {
        bool can_zero = (sum_min == 0u) || (sum_min <= 256u && sum_max >= 256u);
        if (!can_zero) out.z = AF_0;
    }
    return out;
}

static inline AbAdcResult ab_sbc(Ab a, Ab b, uint8_t c_in) {
    return ab_adc(a, ab_not(b), c_in);
}

/* Exact known-bits INC (a + 1 mod 256) and DEC (a - 1 mod 256). */
static inline Ab ab_inc(Ab a, uint8_t *z_out, uint8_t *n_out) {
    AbAdcResult r = ab_adc(a, ab_const(1u), AF_0);
    if (a.mask == 0xFFu && a.val == 0xFFu) {
        *z_out = AF_1;
    } else if (!ab_contains(a, 0xFFu)) {
        *z_out = AF_0;
    } else {
        *z_out = AF_UNK;
    }
    *n_out = r.n;
    return r.res;
}

static inline Ab ab_dec(Ab a, uint8_t *z_out, uint8_t *n_out) {
    AbAdcResult r = ab_adc(a, ab_const(0xFFu), AF_0);
    if (a.mask == 0xFFu && a.val == 0x01u) {
        *z_out = AF_1;
    } else if (!ab_contains(a, 0x01u)) {
        *z_out = AF_0;
    } else {
        *z_out = AF_UNK;
    }
    *n_out = r.n;
    return r.res;
}

/* Exact known-bits CMP (reg - val): C = (reg >= val), Z = (reg == val), N = bit7(reg - val). */
static inline void ab_cmp(Ab reg, Ab val, uint8_t *c_out, uint8_t *z_out, uint8_t *n_out) {
    AbAdcResult r = ab_adc(reg, ab_not(val), AF_1);
    *c_out = r.c;
    *n_out = r.n;
    if (ab_is_known(reg) && ab_is_known(val)) {
        *z_out = (reg.val == val.val) ? AF_1 : AF_0;
    } else if (((reg.val ^ val.val) & (reg.mask & val.mask)) != 0u) {
        *z_out = AF_0;
    } else {
        *z_out = AF_UNK;
    }
}

/*
 * Tightest known-bits refinement of `x` constrained to [L, U] (unsigned 0..255).
 * Returns false if {v in x : L <= v <= U} is empty.
 */
static inline int ab_min_ge(Ab x, uint8_t L) {
    uint8_t lo = ab_lo(x), hi = ab_hi(x);
    if (hi < L) return -1;
    if (lo >= L) return (int)lo;
    uint8_t cur = 0u;
    for (int i = 7; i >= 0; i--) {
        uint8_t bit = (uint8_t)(1u << i);
        uint8_t low_mask = (uint8_t)(bit - 1u);
        if (x.mask & bit) {
            cur |= (x.val & bit);
        } else {
            /* Try 0 at bit i; maximum completion of lower bits is cur | (hi & low_mask). */
            uint8_t max_with_0 = (uint8_t)(cur | (hi & low_mask));
            if (max_with_0 < L) {
                cur |= bit;
            }
        }
    }
    return (int)cur;
}

static inline int ab_max_le(Ab x, uint8_t U) {
    uint8_t lo = ab_lo(x), hi = ab_hi(x);
    if (lo > U) return -1;
    if (hi <= U) return (int)hi;
    uint8_t cur = 0u;
    for (int i = 7; i >= 0; i--) {
        uint8_t bit = (uint8_t)(1u << i);
        uint8_t low_mask = (uint8_t)(bit - 1u);
        if (x.mask & bit) {
            cur |= (x.val & bit);
        } else {
            /* Try 1 at bit i; minimum completion of lower bits is cur | bit | (lo & low_mask). */
            uint8_t min_with_1 = (uint8_t)(cur | bit | (lo & low_mask));
            if (min_with_1 <= U) {
                cur |= bit;
            }
        }
    }
    return (int)cur;
}

static inline bool ab_refine_range(Ab x, uint8_t L, uint8_t U, Ab *out) {
    if (L > U) return false;
    int mn = ab_min_ge(x, L);
    if (mn < 0 || mn > (int)U) return false;
    int mx = ab_max_le(x, U);
    if (mx < 0 || mx < (int)L || mn > mx) return false;
    uint8_t diff = (uint8_t)((uint8_t)mn ^ (uint8_t)mx);
    uint8_t spread = diff;
    spread |= (uint8_t)(spread >> 1);
    spread |= (uint8_t)(spread >> 2);
    spread |= (uint8_t)(spread >> 4);
    uint8_t fixed = (uint8_t)~spread;
    Ab range_hull = { (uint8_t)((uint8_t)mn & fixed), fixed };
    return ab_meet(x, range_hull, out);
}

/* Exact known-bits refinement of `x` given `x != c`. Returns false if empty. */
static inline bool ab_refine_ne(Ab x, uint8_t c, Ab *out) {
    if (!ab_contains(x, c)) {
        *out = x;
        return true;
    }
    if (x.mask == 0xFFu) {
        return false;
    }
    uint8_t unk = (uint8_t)~x.mask;
    if ((unk & (uint8_t)(unk - 1u)) == 0u) {
        /* Exactly 1 unknown bit: flip it from c. */
        *out = ab_const((uint8_t)(c ^ unk));
        return true;
    }
    *out = x;
    return true;
}

#endif /* LIFT_ABS_DOMAIN_H */
