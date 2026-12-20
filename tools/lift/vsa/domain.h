#ifndef LIFT_VSA_DOMAIN_H
#define LIFT_VSA_DOMAIN_H

#include <stdint.h>
#include <stdbool.h>
#include <string.h>

/*
 * Exact 256-bit byte-set abstract domain (subset of {0..255}).
 *
 * Every byte of RAM and every 8-bit register is represented by 4 x uint64_t,
 * where bit v is 1 iff concrete value v is possible. This represents arbitrary
 * value sets — unsigned intervals, signed intervals wrapping around 0,
 * bit-masked sets, and sparse table/ID sets — with zero single-byte loss.
 */

typedef struct {
    uint64_t w[4];
} Val;

static inline Val val_bot(void) {
    Val v = {{0, 0, 0, 0}};
    return v;
}

static inline Val val_top(void) {
    Val v = {{~0ULL, ~0ULL, ~0ULL, ~0ULL}};
    return v;
}

static inline Val val_const(uint8_t x) {
    Val v = {{0, 0, 0, 0}};
    v.w[x >> 6] = 1ULL << (x & 63u);
    return v;
}

static inline bool val_is_bot(Val v) {
    return (v.w[0] | v.w[1] | v.w[2] | v.w[3]) == 0;
}

static inline bool val_is_top(Val v) {
    return (v.w[0] & v.w[1] & v.w[2] & v.w[3]) == ~0ULL;
}

static inline bool val_has(Val v, uint8_t x) {
    return ((v.w[x >> 6] >> (x & 63u)) & 1ULL) != 0;
}

static inline void val_set(Val *v, uint8_t x) {
    v->w[x >> 6] |= (1ULL << (x & 63u));
}

static inline void val_clr(Val *v, uint8_t x) {
    v->w[x >> 6] &= ~(1ULL << (x & 63u));
}

static inline int val_count(Val v) {
    return __builtin_popcountll(v.w[0]) +
           __builtin_popcountll(v.w[1]) +
           __builtin_popcountll(v.w[2]) +
           __builtin_popcountll(v.w[3]);
}

static inline uint8_t val_min(Val v) {
    for (int i = 0; i < 4; i++) {
        if (v.w[i]) return (uint8_t)((i << 6) + __builtin_ctzll(v.w[i]));
    }
    return 0;
}

static inline uint8_t val_max(Val v) {
    for (int i = 3; i >= 0; i--) {
        if (v.w[i]) return (uint8_t)((i << 6) + (63 - __builtin_clzll(v.w[i])));
    }
    return 0;
}

static inline bool val_is_const(Val v, uint8_t *out) {
    int c = val_count(v);
    if (c != 1) return false;
    if (out) *out = val_min(v);
    return true;
}

static inline Val val_join(Val a, Val b) {
    Val r;
    r.w[0] = a.w[0] | b.w[0];
    r.w[1] = a.w[1] | b.w[1];
    r.w[2] = a.w[2] | b.w[2];
    r.w[3] = a.w[3] | b.w[3];
    return r;
}

static inline Val val_meet(Val a, Val b) {
    Val r;
    r.w[0] = a.w[0] & b.w[0];
    r.w[1] = a.w[1] & b.w[1];
    r.w[2] = a.w[2] & b.w[2];
    r.w[3] = a.w[3] & b.w[3];
    return r;
}

static inline bool val_subset(Val a, Val b) {
    return ((a.w[0] & ~b.w[0]) |
            (a.w[1] & ~b.w[1]) |
            (a.w[2] & ~b.w[2]) |
            (a.w[3] & ~b.w[3])) == 0;
}

static inline bool val_eq(Val a, Val b) {
    return a.w[0] == b.w[0] && a.w[1] == b.w[1] &&
           a.w[2] == b.w[2] && a.w[3] == b.w[3];
}

static inline Val val_range(uint8_t lo, uint8_t hi) {
    Val r = val_bot();
    if (lo > hi) return r;
    for (int i = 0; i < 4; i++) {
        int b0 = i * 64, b1 = b0 + 63;
        if (hi < b0 || lo > b1) continue;
        int s = (lo > b0) ? (lo - b0) : 0;
        int e = (hi < b1) ? (hi - b0) : 63;
        uint64_t mask = (e - s == 63) ? ~0ULL : (((1ULL << (e - s + 1)) - 1ULL) << s);
        r.w[i] = mask;
    }
    return r;
}

/* Circular left rotation of the 256-bit set by k bits (exact x -> (x + k) mod 256). */
static inline Val val_rotl(Val v, uint8_t k) {
    if (k == 0) return v;
    int ws = k >> 6;
    int bs = k & 63u;
    Val r;
    if (bs == 0) {
        for (int i = 0; i < 4; i++) r.w[(i + ws) & 3] = v.w[i];
    } else {
        int rbs = 64 - bs;
        for (int i = 0; i < 4; i++) {
            int j = (i + ws) & 3;
            int jp = (j + 1) & 3;
            (void)jp;
            r.w[j] = (v.w[(i) & 3] << bs) | (v.w[(i + 3) & 3] >> rbs);
        }
    }
    return r;
}

/* Circular right rotation by k bits (exact x -> (x - k) mod 256). */
static inline Val val_rotr(Val v, uint8_t k) {
    return val_rotl(v, (uint8_t)(256u - k));
}

/* Exact bitwise complement of elements: { ~x & 0xFF | x in v } == reverse of 256 bits. */
static inline uint64_t rev64(uint64_t x) {
    x = ((x & 0x5555555555555555ULL) << 1)  | ((x >> 1)  & 0x5555555555555555ULL);
    x = ((x & 0x3333333333333333ULL) << 2)  | ((x >> 2)  & 0x3333333333333333ULL);
    x = ((x & 0x0F0F0F0F0F0F0F0FULL) << 4)  | ((x >> 4)  & 0x0F0F0F0F0F0F0F0FULL);
    x = ((x & 0x00FF00FF00FF00FFULL) << 8)  | ((x >> 8)  & 0x00FF00FF00FF00FFULL);
    x = ((x & 0x0000FFFF0000FFFFULL) << 16) | ((x >> 16) & 0x0000FFFF0000FFFFULL);
    return (x << 32) | (x >> 32);
}

static inline Val val_bitnot(Val v) {
    Val r;
    r.w[0] = rev64(v.w[3]);
    r.w[1] = rev64(v.w[2]);
    r.w[2] = rev64(v.w[1]);
    r.w[3] = rev64(v.w[0]);
    return r;
}

/* Spread low 32 bits of x into even bits of a 64-bit word. */
static inline uint64_t spread32(uint64_t x) {
    x &= 0x00000000FFFFFFFFULL;
    x = (x | (x << 16)) & 0x0000FFFF0000FFFFULL;
    x = (x | (x << 8))  & 0x00FF00FF00FF00FFULL;
    x = (x | (x << 4))  & 0x0F0F0F0F0F0F0F0FULL;
    x = (x | (x << 2))  & 0x3333333333333333ULL;
    x = (x | (x << 1))  & 0x5555555555555555ULL;
    return x;
}

/* Compact even bits of x into low 32 bits. */
static inline uint64_t compact32(uint64_t x) {
    x &= 0x5555555555555555ULL;
    x = (x | (x >> 1))  & 0x3333333333333333ULL;
    x = (x | (x >> 2))  & 0x0F0F0F0F0F0F0F0FULL;
    x = (x | (x >> 4))  & 0x00FF00FF00FF00FFULL;
    x = (x | (x >> 8))  & 0x0000FFFF0000FFFFULL;
    x = (x | (x >> 16)) & 0x00000000FFFFFFFFULL;
    return x;
}

/* Exact ASL: { (x << 1) & 0xFF | x in v }, plus carry out flags. */
static inline Val val_asl(Val v, bool *c_can0, bool *c_can1) {
    *c_can0 = (v.w[0] | v.w[1]) != 0;
    *c_can1 = (v.w[2] | v.w[3]) != 0;
    uint64_t lo = v.w[0] | v.w[2];
    uint64_t hi = v.w[1] | v.w[3];
    Val r;
    r.w[0] = spread32(lo);
    r.w[1] = spread32(lo >> 32);
    r.w[2] = spread32(hi);
    r.w[3] = spread32(hi >> 32);
    return r;
}

/* Exact LSR: { x >> 1 | x in v }, plus carry out flags. */
static inline Val val_lsr(Val v, bool *c_can0, bool *c_can1) {
    uint64_t even = (v.w[0] | v.w[1] | v.w[2] | v.w[3]) & 0x5555555555555555ULL;
    uint64_t odd  = (v.w[0] | v.w[1] | v.w[2] | v.w[3]) & 0xAAAAAAAAAAAAAAAAULL;
    *c_can0 = even != 0;
    *c_can1 = odd != 0;
    Val r;
    uint64_t p0 = v.w[0] | (v.w[0] >> 1);
    uint64_t p1 = v.w[1] | (v.w[1] >> 1);
    uint64_t p2 = v.w[2] | (v.w[2] >> 1);
    uint64_t p3 = v.w[3] | (v.w[3] >> 1);
    r.w[0] = compact32(p0) | (compact32(p1) << 32);
    r.w[1] = compact32(p2) | (compact32(p3) << 32);
    r.w[2] = 0;
    r.w[3] = 0;
    return r;
}

static inline Val val_rol(Val v, bool cin0, bool cin1, bool *c_can0, bool *c_can1) {
    Val base = val_asl(v, c_can0, c_can1);
    Val r = val_bot();
    if (cin0) r = val_join(r, base);
    if (cin1) {
        Val shifted;
        shifted.w[0] = base.w[0] << 1;
        shifted.w[1] = base.w[1] << 1;
        shifted.w[2] = base.w[2] << 1;
        shifted.w[3] = base.w[3] << 1;
        r = val_join(r, shifted);
    }
    return r;
}

static inline Val val_ror(Val v, bool cin0, bool cin1, bool *c_can0, bool *c_can1) {
    Val base = val_lsr(v, c_can0, c_can1);
    Val r = val_bot();
    if (cin0) {
        r.w[0] |= base.w[0];
        r.w[1] |= base.w[1];
    }
    if (cin1) {
        r.w[2] |= base.w[0];
        r.w[3] |= base.w[1];
    }
    return r;
}

/* Exact ORA(a, b) = { x | y : x in a, y in b }. */
static inline Val val_ora(Val a, Val b) {
    if (val_is_bot(a) || val_is_bot(b)) return val_bot();
    int ca = val_count(a), cb = val_count(b);
    if (ca * cb <= 512) {
        Val r = val_bot();
        if (cb < ca) { Val t = a; a = b; b = t; }
        for (int ia = 0; ia < 4; ia++) {
            uint64_t ma = a.w[ia];
            while (ma) {
                int ba = __builtin_ctzll(ma);
                ma &= ma - 1;
                uint8_t xa = (uint8_t)((ia << 6) | ba);
                for (int ib = 0; ib < 4; ib++) {
                    uint64_t mb = b.w[ib];
                    while (mb) {
                        int bb = __builtin_ctzll(mb);
                        mb &= mb - 1;
                        uint8_t xb = (uint8_t)((ib << 6) | bb);
                        val_set(&r, (uint8_t)(xa | xb));
                    }
                }
            }
        }
        return r;
    }
    /* Fast exact OR-convolution via Sum-over-Subsets (SOS) transform */
    int32_t fa[256], fb[256];
    for (int i = 0; i < 256; i++) {
        fa[i] = (int32_t)((a.w[i >> 6] >> (i & 63)) & 1ULL);
        fb[i] = (int32_t)((b.w[i >> 6] >> (i & 63)) & 1ULL);
    }
    for (int bit = 0; bit < 8; bit++) {
        int step = 1 << bit;
        for (int m = 0; m < 256; m++) {
            if (m & step) {
                fa[m] += fa[m ^ step];
                fb[m] += fb[m ^ step];
            }
        }
    }
    for (int m = 0; m < 256; m++) fa[m] *= fb[m];
    for (int bit = 0; bit < 8; bit++) {
        int step = 1 << bit;
        for (int m = 0; m < 256; m++) {
            if (m & step) fa[m] -= fa[m ^ step];
        }
    }
    Val r = val_bot();
    for (int i = 0; i < 256; i++) {
        if (fa[i] > 0) val_set(&r, (uint8_t)i);
    }
    return r;
}

/* Exact AND(a, b) = { x & y : x in a, y in b }. */
static inline Val val_and(Val a, Val b) {
    if (val_is_bot(a) || val_is_bot(b)) return val_bot();
    int ca = val_count(a), cb = val_count(b);
    if (ca * cb <= 512) {
        Val r = val_bot();
        if (cb < ca) { Val t = a; a = b; b = t; }
        for (int ia = 0; ia < 4; ia++) {
            uint64_t ma = a.w[ia];
            while (ma) {
                int ba = __builtin_ctzll(ma);
                ma &= ma - 1;
                uint8_t xa = (uint8_t)((ia << 6) | ba);
                for (int ib = 0; ib < 4; ib++) {
                    uint64_t mb = b.w[ib];
                    while (mb) {
                        int bb = __builtin_ctzll(mb);
                        mb &= mb - 1;
                        uint8_t xb = (uint8_t)((ib << 6) | bb);
                        val_set(&r, (uint8_t)(xa & xb));
                    }
                }
            }
        }
        return r;
    }
    return val_bitnot(val_ora(val_bitnot(a), val_bitnot(b)));
}

/* Exact EOR(a, b) = { x ^ y : x in a, y in b }. */
static inline Val val_eor(Val a, Val b) {
    if (val_is_bot(a) || val_is_bot(b)) return val_bot();
    if (val_is_top(a) || val_is_top(b)) return val_top();
    int ca = val_count(a), cb = val_count(b);
    if (ca * cb <= 512) {
        Val r = val_bot();
        if (cb < ca) { Val t = a; a = b; b = t; }
        for (int ia = 0; ia < 4; ia++) {
            uint64_t ma = a.w[ia];
            while (ma) {
                int ba = __builtin_ctzll(ma);
                ma &= ma - 1;
                uint8_t xa = (uint8_t)((ia << 6) | ba);
                for (int ib = 0; ib < 4; ib++) {
                    uint64_t mb = b.w[ib];
                    while (mb) {
                        int bb = __builtin_ctzll(mb);
                        mb &= mb - 1;
                        uint8_t xb = (uint8_t)((ib << 6) | bb);
                        val_set(&r, (uint8_t)(xa ^ xb));
                    }
                }
            }
        }
        return r;
    }
    /* Fast exact XOR-convolution via Walsh-Hadamard Transform */
    int32_t fa[256], fb[256];
    for (int i = 0; i < 256; i++) {
        fa[i] = (int32_t)((a.w[i >> 6] >> (i & 63)) & 1ULL);
        fb[i] = (int32_t)((b.w[i >> 6] >> (i & 63)) & 1ULL);
    }
    for (int len = 1; len < 256; len <<= 1) {
        for (int i = 0; i < 256; i += (len << 1)) {
            for (int j = 0; j < len; j++) {
                int32_t u = fa[i + j], v = fa[i + j + len];
                fa[i + j] = u + v; fa[i + j + len] = u - v;
                int32_t u2 = fb[i + j], v2 = fb[i + j + len];
                fb[i + j] = u2 + v2; fb[i + j + len] = u2 - v2;
            }
        }
    }
    for (int i = 0; i < 256; i++) fa[i] *= fb[i];
    for (int len = 1; len < 256; len <<= 1) {
        for (int i = 0; i < 256; i += (len << 1)) {
            for (int j = 0; j < len; j++) {
                int32_t u = fa[i + j], v = fa[i + j + len];
                fa[i + j] = u + v; fa[i + j + len] = u - v;
            }
        }
    }
    Val r = val_bot();
    for (int i = 0; i < 256; i++) {
        if (fa[i] > 0) val_set(&r, (uint8_t)i);
    }
    return r;
}

/* Exact modular addition { (x + y) mod 256 : x in a, y in b }. */
static inline Val val_add_mod(Val a, Val b) {
    if (val_is_bot(a) || val_is_bot(b)) return val_bot();
    if (val_is_top(a) || val_is_top(b)) return val_top();
    if (val_count(b) > val_count(a)) { Val t = a; a = b; b = t; }
    Val r = val_bot();
    for (int i = 0; i < 4; i++) {
        uint64_t m = b.w[i];
        while (m) {
            int bit = __builtin_ctzll(m);
            m &= m - 1;
            uint8_t k = (uint8_t)((i << 6) | bit);
            r = val_join(r, val_rotl(a, k));
            if (val_is_top(r)) return r;
        }
    }
    return r;
}

/* Exact modular subtraction { (x - y) mod 256 : x in a, y in b }. */
static inline Val val_sub_mod(Val a, Val b) {
    if (val_is_bot(a) || val_is_bot(b)) return val_bot();
    if (val_is_top(a) || val_is_top(b)) return val_top();
    Val r = val_bot();
    if (val_count(b) <= val_count(a)) {
        for (int i = 0; i < 4; i++) {
            uint64_t m = b.w[i];
            while (m) {
                int bit = __builtin_ctzll(m);
                m &= m - 1;
                uint8_t k = (uint8_t)((i << 6) | bit);
                r = val_join(r, val_rotr(a, k));
                if (val_is_top(r)) return r;
            }
        }
    } else {
        /* (-b) mod 256 = (val_bitnot(b) + 1) mod 256 */
        Val neg_b = val_rotl(val_bitnot(b), 1);
        r = val_add_mod(a, neg_b);
    }
    return r;
}

/* Exact ADC(a, b, cin) producing result Val and exact C, V flag possibilities. */
static inline Val val_adc(Val a, Val b, bool cin0, bool cin1,
                          bool *c_can0, bool *c_can1,
                          bool *v_can0, bool *v_can1) {
    if (val_is_bot(a) || val_is_bot(b) || (!cin0 && !cin1)) {
        *c_can0 = *c_can1 = *v_can0 = *v_can1 = false;
        return val_bot();
    }
    int cmin = cin0 ? 0 : 1;
    int cmax = cin1 ? 1 : 0;
    int amin = val_min(a), amax = val_max(a);
    int bmin = val_min(b), bmax = val_max(b);
    *c_can0 = (amin + bmin + cmin) <= 255;
    *c_can1 = (amax + bmax + cmax) >= 256;

    Val a_pos = {{a.w[0], a.w[1], 0, 0}};
    Val a_neg = {{0, 0, a.w[2], a.w[3]}};
    Val b_pos = {{b.w[0], b.w[1], 0, 0}};
    Val b_neg = {{0, 0, b.w[2], b.w[3]}};
    bool ap = !val_is_bot(a_pos), an = !val_is_bot(a_neg);
    bool bp = !val_is_bot(b_pos), bn = !val_is_bot(b_neg);

    bool v1 = false, v0 = false;
    if (ap && bp) {
        if ((int)val_max(a_pos) + (int)val_max(b_pos) + cmax >= 128) v1 = true;
        if ((int)val_min(a_pos) + (int)val_min(b_pos) + cmin <  128) v0 = true;
    }
    if (an && bn) {
        if ((int)val_min(a_neg) + (int)val_min(b_neg) + cmin <  384) v1 = true;
        if ((int)val_max(a_neg) + (int)val_max(b_neg) + cmax >= 384) v0 = true;
    }
    if ((ap && bn) || (an && bp)) {
        v0 = true;
    }
    *v_can0 = v0;
    *v_can1 = v1;

    Val sum = val_add_mod(a, b);
    Val r = val_bot();
    if (cin0) r = val_join(r, sum);
    if (cin1) r = val_join(r, val_rotl(sum, 1));
    return r;
}

static inline Val val_sbc(Val a, Val b, bool cin0, bool cin1,
                          bool *c_can0, bool *c_can1,
                          bool *v_can0, bool *v_can1) {
    return val_adc(a, val_bitnot(b), cin0, cin1, c_can0, c_can1, v_can0, v_can1);
}

/* Exact CMP(reg, op) producing exact C, Z, N flag possibilities. */
static inline void val_cmp(Val reg, Val op,
                           bool *c0, bool *c1,
                           bool *z0, bool *z1,
                           bool *n0, bool *n1) {
    if (val_is_bot(reg) || val_is_bot(op)) {
        *c0 = *c1 = *z0 = *z1 = *n0 = *n1 = false;
        return;
    }
    *c1 = val_max(reg) >= val_min(op);
    *c0 = val_min(reg) <  val_max(op);
    *z1 = !val_is_bot(val_meet(reg, op));
    uint8_t rc, oc;
    *z0 = !(val_is_const(reg, &rc) && val_is_const(op, &oc) && rc == oc);
    Val diff = val_sub_mod(reg, op);
    *n0 = (diff.w[0] | diff.w[1]) != 0;
    *n1 = (diff.w[2] | diff.w[3]) != 0;
}

#endif /* LIFT_VSA_DOMAIN_H */
