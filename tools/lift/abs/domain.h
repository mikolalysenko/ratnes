#ifndef LIFT_ABS_DOMAIN_H
#define LIFT_ABS_DOMAIN_H

#include <stdbool.h>
#include <stdint.h>

/*
 * Reduced-product abstract domain for an 8-bit unsigned value:
 *   known-bits (val, mask) intersected with unsigned interval [lo, hi].
 *
 * Canonical invariants (for every valid non-empty Ab):
 *   1. (val & ~mask) == 0
 *   2. lo <= hi
 *   3. (lo & mask) == val  and  (hi & mask) == val
 *   4. Every bit strictly above msb(lo ^ hi) is set in mask.
 * Consequently:
 *   - lo is the exact minimum concrete value in the set.
 *   - hi is the exact maximum concrete value in the set.
 *   - lo == hi  iff  mask == 0xFF  iff  the set is the singleton { val }.
 */
typedef struct {
    uint8_t val;
    uint8_t mask;
    uint8_t lo;
    uint8_t hi;
} Ab;

_Static_assert(sizeof(Ab) == 4, "Ab must be 4 bytes with no padding");

/* Abstract single bit / flag as a 2-bit set of possible values. */
#define AF_EMPTY 0u
#define AF_0     1u
#define AF_1     2u
#define AF_UNK   3u

static inline Ab ab_const(uint8_t v) {
    Ab r = { v, 0xFFu, v, v };
    return r;
}

static inline Ab ab_top(void) {
    Ab r = { 0x00u, 0x00u, 0x00u, 0xFFu };
    return r;
}

static inline uint8_t ab_lo(Ab a) {
    return a.lo;
}

static inline uint8_t ab_hi(Ab a) {
    return a.hi;
}

/* Bitwise must-be-1 and may-be-1 masks across all concrete elements in `a`. */
static inline uint8_t ab_must1(Ab a) {
    return a.val;
}

static inline uint8_t ab_may1(Ab a) {
    return (uint8_t)(a.val | (uint8_t)~a.mask);
}

static inline Ab ab_from_kb(uint8_t val, uint8_t mask) {
    uint8_t v = (uint8_t)(val & mask);
    Ab r = { v, mask, v, (uint8_t)(v | (uint8_t)~mask) };
    return r;
}

/* Construct a bit-cube from must-be-1 bits `kb_lo` and may-be-1 bits `kb_hi`. */
static inline Ab ab_from_lohi(uint8_t kb_lo, uint8_t kb_hi) {
    uint8_t mask = (uint8_t)~(kb_lo ^ kb_hi);
    uint8_t val  = (uint8_t)(kb_lo & mask);
    Ab r = { val, mask, val, (uint8_t)(val | (uint8_t)~mask) };
    return r;
}

static inline uint8_t ab_prefix_mask(uint8_t lo, uint8_t hi) {
    uint8_t diff = (uint8_t)(lo ^ hi);
    uint8_t spread = diff;
    spread |= (uint8_t)(spread >> 1);
    spread |= (uint8_t)(spread >> 2);
    spread |= (uint8_t)(spread >> 4);
    return (uint8_t)~spread;
}

static inline Ab ab_from_interval(uint8_t lo, uint8_t hi) {
    uint8_t mask = ab_prefix_mask(lo, hi);
    Ab r = { (uint8_t)(lo & mask), mask, lo, hi };
    return r;
}

static inline int ab_min_ge_kb(uint8_t val, uint8_t mask, uint8_t L) {
    uint8_t kb_lo = (uint8_t)(val & mask);
    uint8_t kb_hi = (uint8_t)(kb_lo | (uint8_t)~mask);
    if (kb_hi < L) return -1;
    if (kb_lo >= L) return (int)kb_lo;
    uint8_t cur = 0u;
    for (int i = 7; i >= 0; i--) {
        uint8_t bit = (uint8_t)(1u << i);
        uint8_t low_mask = (uint8_t)(bit - 1u);
        if (mask & bit) {
            cur |= (kb_lo & bit);
        } else {
            uint8_t max_with_0 = (uint8_t)(cur | (kb_hi & low_mask));
            if (max_with_0 < L) {
                cur |= bit;
            }
        }
    }
    return (int)cur;
}

static inline int ab_max_le_kb(uint8_t val, uint8_t mask, uint8_t U) {
    uint8_t kb_lo = (uint8_t)(val & mask);
    uint8_t kb_hi = (uint8_t)(kb_lo | (uint8_t)~mask);
    if (kb_lo > U) return -1;
    if (kb_hi <= U) return (int)kb_hi;
    uint8_t cur = 0u;
    for (int i = 7; i >= 0; i--) {
        uint8_t bit = (uint8_t)(1u << i);
        uint8_t low_mask = (uint8_t)(bit - 1u);
        if (mask & bit) {
            cur |= (kb_lo & bit);
        } else {
            uint8_t min_with_1 = (uint8_t)(cur | bit | (kb_lo & low_mask));
            if (min_with_1 <= U) {
                cur |= bit;
            }
        }
    }
    return (int)cur;
}

/* Mutual reduction of (val, mask) and [lo, hi]. Returns false iff empty. */
static inline bool ab_reduce(uint8_t val, uint8_t mask, uint8_t lo, uint8_t hi, Ab *out) {
    if (lo > hi) return false;
    uint8_t v = (uint8_t)(val & mask);
    uint8_t kb_hi = (uint8_t)(v | (uint8_t)~mask);
    if (lo < v) lo = v;
    if (hi > kb_hi) hi = kb_hi;
    if (lo > hi) return false;
    int mn = ab_min_ge_kb(v, mask, lo);
    if (mn < 0 || mn > (int)hi) return false;
    int mx = ab_max_le_kb(v, mask, hi);
    if (mx < 0 || mx < (int)lo || mn > mx) return false;
    uint8_t nlo = (uint8_t)mn;
    uint8_t nhi = (uint8_t)mx;
    uint8_t nmask = (uint8_t)(mask | ab_prefix_mask(nlo, nhi));
    out->val  = (uint8_t)(nlo & nmask);
    out->mask = nmask;
    out->lo   = nlo;
    out->hi   = nhi;
    return true;
}

static inline bool ab_is_canonical(Ab a) {
    if ((a.val & (uint8_t)~a.mask) != 0u) return false;
    if (a.lo > a.hi) return false;
    if ((uint8_t)(a.lo & a.mask) != a.val) return false;
    if ((uint8_t)(a.hi & a.mask) != a.val) return false;
    uint8_t pm = ab_prefix_mask(a.lo, a.hi);
    if ((a.mask & pm) != pm) return false;
    return true;
}

static inline bool ab_is_known(Ab a) {
    return a.mask == 0xFFu;
}

static inline bool ab_contains(Ab a, uint8_t c) {
    return (uint8_t)(c & a.mask) == a.val && c >= a.lo && c <= a.hi;
}

/* True iff every concrete value in `a` is also in `b` (a <= b). */
static inline bool ab_subset(Ab a, Ab b) {
    return ((a.mask & b.mask) == b.mask) &&
           ((uint8_t)(a.val & b.mask) == b.val) &&
           (a.lo >= b.lo) && (a.hi <= b.hi);
}

static inline bool ab_eq(Ab a, Ab b) {
    return a.val == b.val && a.mask == b.mask && a.lo == b.lo && a.hi == b.hi;
}

/* Join of two canonically reduced Ab values is already canonically reduced. */
static inline Ab ab_join(Ab a, Ab b) {
    uint8_t m  = (uint8_t)(a.mask & b.mask & (uint8_t)~(a.val ^ b.val));
    uint8_t lo = (a.lo < b.lo) ? a.lo : b.lo;
    uint8_t hi = (a.hi > b.hi) ? a.hi : b.hi;
    Ab r = { (uint8_t)(a.val & m), m, lo, hi };
    return r;
}

/* Intersection of `a` and `b`. Returns false if empty. */
static inline bool ab_meet(Ab a, Ab b, Ab *out) {
    uint8_t both = (uint8_t)(a.mask & b.mask);
    if (((a.val ^ b.val) & both) != 0u) return false;
    uint8_t lo = (a.lo > b.lo) ? a.lo : b.lo;
    uint8_t hi = (a.hi < b.hi) ? a.hi : b.hi;
    if (lo > hi) return false;
    uint8_t m = (uint8_t)(a.mask | b.mask);
    uint8_t v = (uint8_t)((a.val | b.val) & m);
    return ab_reduce(v, m, lo, hi, out);
}

static inline int ab_unk_bits(Ab a) {
    return __builtin_popcount((unsigned)(uint8_t)~a.mask);
}

static inline bool ab_is_pure_kb(Ab a) {
    return a.lo == a.val && a.hi == (uint8_t)(a.val | (uint8_t)~a.mask);
}

/* Exact cardinality of concrete values in `a`. */
static inline uint32_t ab_count(Ab a) {
    if (ab_is_pure_kb(a)) {
        return 1u << ab_unk_bits(a);
    }
    uint32_t range_sz = (uint32_t)a.hi - (uint32_t)a.lo + 1u;
    uint32_t kb_sz = 1u << ab_unk_bits(a);
    uint32_t n = 0;
    if (range_sz <= kb_sz) {
        for (uint32_t c = a.lo; c <= a.hi; c++) {
            if (((uint8_t)c & a.mask) == a.val) n++;
        }
    } else {
        uint8_t unk = (uint8_t)~a.mask;
        uint8_t sub = 0;
        for (;;) {
            uint8_t v = (uint8_t)(a.val | sub);
            if (v >= a.lo && v <= a.hi) n++;
            if (sub == unk) break;
            sub = (uint8_t)((sub - unk) & unk);
        }
    }
    return n;
}

/* Enumerate concrete values in `a` into `out` (caller provides space for ab_count(a)). */
static inline uint32_t ab_enumerate(Ab a, uint8_t *out) {
    if (ab_is_pure_kb(a)) {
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
    uint32_t range_sz = (uint32_t)a.hi - (uint32_t)a.lo + 1u;
    uint32_t kb_sz = 1u << ab_unk_bits(a);
    uint32_t n = 0;
    if (range_sz <= kb_sz) {
        for (uint32_t c = a.lo; c <= a.hi; c++) {
            if (((uint8_t)c & a.mask) == a.val) out[n++] = (uint8_t)c;
        }
    } else {
        uint8_t unk = (uint8_t)~a.mask;
        uint8_t sub = 0;
        for (;;) {
            uint8_t v = (uint8_t)(a.val | sub);
            if (v >= a.lo && v <= a.hi) out[n++] = v;
            if (sub == unk) break;
            sub = (uint8_t)((sub - unk) & unk);
        }
    }
    return n;
}

/* Single bit extraction / insertion. */
static inline uint8_t af_from_bit(Ab a, int bit) {
    uint8_t b = (uint8_t)(1u << bit);
    if ((a.mask & b) == 0u) return AF_UNK;
    return (a.val & b) ? AF_1 : AF_0;
}

static inline Ab ab_and(Ab a, Ab b);
static inline Ab ab_or(Ab a, Ab b);

static inline Ab ab_set_bit(Ab a, int bit, uint8_t f) {
    uint8_t b = (uint8_t)(1u << bit);
    if (f == AF_0) {
        return ab_and(a, ab_const((uint8_t)~b));
    } else if (f == AF_1) {
        return ab_or(a, ab_const(b));
    } else {
        return ab_join(ab_and(a, ab_const((uint8_t)~b)), ab_or(a, ab_const(b)));
    }
}

static inline bool ab_refine_bit(Ab a, int bit, uint8_t f, Ab *out) {
    uint8_t cur = af_from_bit(a, bit);
    uint8_t m = (uint8_t)(cur & f);
    if (m == AF_EMPTY) return false;
    uint8_t b = (uint8_t)(1u << bit);
    uint8_t mask = a.mask | b;
    uint8_t val = (m == AF_1) ? (uint8_t)(a.val | b) : (uint8_t)(a.val & (uint8_t)~b);
    return ab_reduce(val, mask, a.lo, a.hi, out);
}

/* Bitwise operations. */
static inline Ab ab_not(Ab a) {
    Ab r = { (uint8_t)((~a.val) & a.mask), a.mask, (uint8_t)(255u - a.hi), (uint8_t)(255u - a.lo) };
    return r;
}

static inline Ab ab_and(Ab a, Ab b) {
    uint8_t a_kblo = a.val, a_kbhi = (uint8_t)(a.val | (uint8_t)~a.mask);
    uint8_t b_kblo = b.val, b_kbhi = (uint8_t)(b.val | (uint8_t)~b.mask);
    uint8_t kb_lo = (uint8_t)(a_kblo & b_kblo);
    uint8_t kb_hi = (uint8_t)(a_kbhi & b_kbhi);
    uint8_t mask = (uint8_t)~(kb_lo ^ kb_hi);
    uint8_t val  = (uint8_t)(kb_lo & mask);
    uint8_t hi = (a.hi < b.hi) ? a.hi : b.hi;
    if (kb_hi < hi) hi = kb_hi;
    Ab out;
    if (!ab_reduce(val, mask, kb_lo, hi, &out)) return ab_from_kb(val, mask);
    return out;
}

static inline Ab ab_or(Ab a, Ab b) {
    uint8_t a_kblo = a.val, a_kbhi = (uint8_t)(a.val | (uint8_t)~a.mask);
    uint8_t b_kblo = b.val, b_kbhi = (uint8_t)(b.val | (uint8_t)~b.mask);
    uint8_t kb_lo = (uint8_t)(a_kblo | b_kblo);
    uint8_t kb_hi = (uint8_t)(a_kbhi | b_kbhi);
    uint8_t mask = (uint8_t)~(kb_lo ^ kb_hi);
    uint8_t val  = (uint8_t)(kb_lo & mask);
    uint8_t lo = (a.lo > b.lo) ? a.lo : b.lo;
    if (kb_lo > lo) lo = kb_lo;
    Ab out;
    if (!ab_reduce(val, mask, lo, kb_hi, &out)) return ab_from_kb(val, mask);
    return out;
}

static inline Ab ab_xor(Ab a, Ab b) {
    uint8_t m = (uint8_t)(a.mask & b.mask);
    return ab_from_kb((uint8_t)(a.val ^ b.val), m);
}

/* Z and N flags from a byte value. */
static inline uint8_t ab_flag_z(Ab a) {
    if (a.lo > 0u) return AF_0;
    if (a.hi == 0u) return AF_1;
    return AF_UNK;
}

static inline uint8_t ab_flag_n(Ab a) {
    return af_from_bit(a, 7);
}

/* Shifts & rotates. */
static inline Ab ab_asl(Ab a, uint8_t *c_out) {
    *c_out = af_from_bit(a, 7);
    uint8_t val  = (uint8_t)(a.val << 1);
    uint8_t mask = (uint8_t)((a.mask << 1) | 0x01u);
    uint8_t lo, hi;
    if (a.hi < 128u || a.lo >= 128u) {
        lo = (uint8_t)(a.lo << 1);
        hi = (uint8_t)(a.hi << 1);
    } else {
        lo = 0u;
        hi = 254u;
    }
    Ab out;
    if (!ab_reduce(val, mask, lo, hi, &out)) return ab_from_kb(val, mask);
    return out;
}

static inline Ab ab_lsr(Ab a, uint8_t *c_out) {
    *c_out = af_from_bit(a, 0);
    uint8_t val  = (uint8_t)(a.val >> 1);
    uint8_t mask = (uint8_t)((a.mask >> 1) | 0x80u);
    Ab out;
    if (!ab_reduce(val, mask, (uint8_t)(a.lo >> 1), (uint8_t)(a.hi >> 1), &out)) {
        return ab_from_kb(val, mask);
    }
    return out;
}

static inline Ab ab_rol(Ab a, uint8_t c_in, uint8_t *c_out) {
    *c_out = af_from_bit(a, 7);
    uint8_t b0_val  = (c_in == AF_1) ? 0x01u : 0x00u;
    uint8_t b0_mask = (c_in != AF_UNK) ? 0x01u : 0x00u;
    uint8_t c_lo = (c_in == AF_1) ? 1u : 0u;
    uint8_t c_hi = (c_in != AF_0) ? 1u : 0u;
    uint8_t val  = (uint8_t)((a.val << 1) | b0_val);
    uint8_t mask = (uint8_t)((a.mask << 1) | b0_mask);
    uint8_t lo, hi;
    if (a.hi < 128u || a.lo >= 128u) {
        lo = (uint8_t)((a.lo << 1) | c_lo);
        hi = (uint8_t)((a.hi << 1) | c_hi);
    } else {
        lo = c_lo;
        hi = (uint8_t)(254u | c_hi);
    }
    Ab out;
    if (!ab_reduce(val, mask, lo, hi, &out)) return ab_from_kb(val, mask);
    return out;
}

static inline Ab ab_ror(Ab a, uint8_t c_in, uint8_t *c_out) {
    *c_out = af_from_bit(a, 0);
    uint8_t b7_val  = (c_in == AF_1) ? 0x80u : 0x00u;
    uint8_t b7_mask = (c_in != AF_UNK) ? 0x80u : 0x00u;
    uint8_t hi_lo = (c_in == AF_1) ? 0x80u : 0x00u;
    uint8_t hi_hi = (c_in != AF_0) ? 0x80u : 0x00u;
    uint8_t val  = (uint8_t)((a.val >> 1) | b7_val);
    uint8_t mask = (uint8_t)((a.mask >> 1) | b7_mask);
    uint8_t lo = (uint8_t)((a.lo >> 1) | hi_lo);
    uint8_t hi = (uint8_t)((a.hi >> 1) | hi_hi);
    Ab out;
    if (!ab_reduce(val, mask, lo, hi, &out)) return ab_from_kb(val, mask);
    return out;
}

/*
 * Sound reduced-product addition: a + b + c_in (2A03 binary mode, no decimal).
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
    /* Known-bits carry propagation uses the bit-cube bounds. */
    uint16_t kb_lo_a = a.val, kb_hi_a = (uint8_t)(a.val | (uint8_t)~a.mask);
    uint16_t kb_lo_b = b.val, kb_hi_b = (uint8_t)(b.val | (uint8_t)~b.mask);
    uint16_t c_lo = (c_in == AF_1) ? 1u : 0u;
    uint16_t c_hi = (c_in != AF_0) ? 1u : 0u;

    uint16_t kb_smin = (uint16_t)(kb_lo_a + kb_lo_b + c_lo);
    uint16_t kb_smax = (uint16_t)(kb_hi_a + kb_hi_b + c_hi);
    uint16_t unk_a = kb_hi_a ^ kb_lo_a;
    uint16_t unk_b = kb_hi_b ^ kb_lo_b;
    uint16_t carry_min = kb_smin ^ kb_lo_a ^ kb_lo_b;
    uint16_t carry_max = kb_smax ^ kb_hi_a ^ kb_hi_b;
    uint16_t unk_res = (uint16_t)((unk_a | unk_b | (carry_min ^ carry_max)) & 0xFFu);
    uint8_t res_mask = (uint8_t)(~unk_res & 0xFFu);
    uint8_t res_val  = (uint8_t)(kb_smin & res_mask);

    /* Exact interval sum uses tighter [a.lo, a.hi] + [b.lo, b.hi] + [c_lo, c_hi]. */
    uint16_t sum_min = (uint16_t)((uint16_t)a.lo + (uint16_t)b.lo + c_lo);
    uint16_t sum_max = (uint16_t)((uint16_t)a.hi + (uint16_t)b.hi + c_hi);

    uint8_t ilo, ihi;
    if ((sum_min >> 8) == (sum_max >> 8)) {
        ilo = (uint8_t)(sum_min & 0xFFu);
        ihi = (uint8_t)(sum_max & 0xFFu);
    } else {
        ilo = 0u;
        ihi = 255u;
    }

    AbAdcResult out;
    if (!ab_reduce(res_val, res_mask, ilo, ihi, &out.res)) {
        out.res = ab_from_kb(res_val, res_mask);
    }

    out.c = (uint8_t)(((sum_min >= 0x100u) ? AF_1 : AF_0) |
                      ((sum_max >= 0x100u) ? AF_1 : AF_0));

    uint8_t c7_lo = (uint8_t)((carry_min >> 7) & 1u);
    uint8_t c7_hi = (uint8_t)((carry_max >> 7) & 1u);
    uint8_t a7_lo = (uint8_t)((a.lo >> 7) & 1u);
    uint8_t a7_hi = (uint8_t)((a.hi >> 7) & 1u);
    uint8_t b7_lo = (uint8_t)((b.lo >> 7) & 1u);
    uint8_t b7_hi = (uint8_t)((b.hi >> 7) & 1u);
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

/* INC (a + 1 mod 256) and DEC (a - 1 mod 256). */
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

/* CMP (reg - val): C = (reg >= val), Z = (reg == val), N = bit7(reg - val). */
static inline void ab_cmp(Ab reg, Ab val, uint8_t *c_out, uint8_t *z_out, uint8_t *n_out) {
    AbAdcResult r = ab_adc(reg, ab_not(val), AF_1);
    *c_out = r.c;
    *n_out = r.n;
    if (ab_is_known(reg) && ab_is_known(val)) {
        *z_out = (reg.val == val.val) ? AF_1 : AF_0;
    } else {
        Ab tmp;
        *z_out = ab_meet(reg, val, &tmp) ? AF_UNK : AF_0;
    }
}

/* Exact refinement of `x` constrained to [L, U] (unsigned 0..255). */
static inline bool ab_refine_range(Ab x, uint8_t L, uint8_t U, Ab *out) {
    if (L > U) return false;
    uint8_t lo = (x.lo > L) ? x.lo : L;
    uint8_t hi = (x.hi < U) ? x.hi : U;
    return ab_reduce(x.val, x.mask, lo, hi, out);
}

/* Refinement of `x` given `x != c`. Returns false if empty. */
static inline bool ab_refine_ne(Ab x, uint8_t c, Ab *out) {
    if (!ab_contains(x, c)) {
        *out = x;
        return true;
    }
    if (x.lo == x.hi) {
        return false;
    }
    uint8_t lo = (c == x.lo) ? (uint8_t)(x.lo + 1u) : x.lo;
    uint8_t hi = (c == x.hi) ? (uint8_t)(x.hi - 1u) : x.hi;
    uint8_t unk = (uint8_t)~x.mask;
    if ((unk & (uint8_t)(unk - 1u)) == 0u) {
        /* Exactly 1 unknown bit: flip it from c. */
        uint8_t other = (uint8_t)(c ^ unk);
        if (other < lo || other > hi) return false;
        *out = ab_const(other);
        return true;
    }
    return ab_reduce(x.val, x.mask, lo, hi, out);
}

#endif /* LIFT_ABS_DOMAIN_H */
