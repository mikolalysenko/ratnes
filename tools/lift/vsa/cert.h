#ifndef LIFT_VSA_CERT_H
#define LIFT_VSA_CERT_H

/*
 * Binary certificate format for sound VSA invariants of NROM images under L.
 *
 * Shared between the analyser (vsa.c, writer) and the standalone checker
 * (check.c, reader/validator). Contains ONLY serialization helpers; zero
 * fixpoint, worklist, or partitioning logic.
 */

#include <stdio.h>
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include "rom.h"
#include "domain.h"
#include "abs_step.h"

#define CERT_MAGIC_LEN 8
static const uint8_t CERT_MAGIC[CERT_MAGIC_LEN] = { 'R','A','T','V','S','A','0','2' };

#define CERT_MAX_SPLITS  24
#define CERT_MAX_TARGETS 1024
#define CERT_MAX_SCOPE   8
#define CERT_MAX_ASSUME  4
#define CERT_RAM_CHUNKS  32u
#define CERT_CHUNK_BYTES 64u
#define CERT_SPLIT_PRED_BIT  0x8000u /* split_addrs bit: 2-way (==0 vs !=0) split */
#define CERT_SPLIT_MOD_MASK  0x7000u /* bits 12..14: 1..4 => split on low k bits (mod 2^k) */
#define CERT_SPLIT_MOD_SHIFT 12u

static inline Val cert_mod_mask_val(uint8_t mod_bits, uint8_t rem) {
    uint8_t mask = (uint8_t)((1u << mod_bits) - 1u);
    Val v = val_bot();
    for (int x = 0; x < 256; x++) {
        if (((uint8_t)x & mask) == rem) val_set(&v, (uint8_t)x);
    }
    return v;
}

typedef struct {
    uint16_t addr;
    uint8_t  val;
    uint8_t  is_neq; /* 0: must equal val; 1: must not equal val */
} CertScopeClause;

static inline bool cert_state_exits_scope(const AbsState *st, int n_scope,
                                          const CertScopeClause *sc) {
    /* Sound exit test: returns true ONLY if EVERY concrete state in `st`
     * violates at least one clause of the scope predicate! */
    for (int i = 0; i < n_scope; i++) {
        Val v = st->ram[sc[i].addr & 0x07FFu];
        if (sc[i].is_neq) {
            /* Scope requires ram[addr] != val -> exits iff ram[addr] == val (singleton) */
            uint8_t c;
            if (val_is_const(v, &c) && c == sc[i].val) return true;
        } else {
            /* Scope requires ram[addr] == val -> exits iff val is NOT in ram[addr] */
            if (!val_has(v, sc[i].val)) return true;
        }
    }
    return false;
}

static inline bool cert_state_all_in_scope(const AbsState *st, int n_scope,
                                           const CertScopeClause *sc) {
    /* Returns true iff EVERY concrete state in `st` satisfies ALL clauses of `sc`. */
    for (int i = 0; i < n_scope; i++) {
        Val v = st->ram[sc[i].addr & 0x07FFu];
        if (val_is_bot(v)) return true;
        if (sc[i].is_neq) {
            if (val_has(v, sc[i].val)) return false;
        } else {
            uint8_t c;
            if (!val_is_const(v, &c) || c != sc[i].val) return false;
        }
    }
    return true;
}

typedef void (*CertScopeSplitFn)(const AbsState *piece, bool is_exit, void *ctx);

static inline void cert_split_state_by_scope_rec(AbsState *st, int n_scope,
                                                 const CertScopeClause *sc, int idx,
                                                 CertScopeSplitFn cb, void *ctx) {
    if (idx >= n_scope) {
        cb(st, false, ctx);
        return;
    }
    uint16_t addr = sc[idx].addr & 0x07FFu;
    Val saved = st->ram[addr];
    if (val_is_bot(saved)) return;
    Val mask_in, mask_out;
    if (sc[idx].is_neq) {
        mask_out = val_const(sc[idx].val);
        mask_in  = val_top();
        val_clr(&mask_in, sc[idx].val);
    } else {
        mask_in  = val_const(sc[idx].val);
        mask_out = val_top();
        val_clr(&mask_out, sc[idx].val);
    }
    Val v_out = val_meet(saved, mask_out);
    if (!val_is_bot(v_out)) {
        st->ram[addr] = v_out;
        cb(st, true, ctx);
    }
    Val v_in = val_meet(saved, mask_in);
    if (!val_is_bot(v_in)) {
        st->ram[addr] = v_in;
        cert_split_state_by_scope_rec(st, n_scope, sc, idx + 1, cb, ctx);
    }
    st->ram[addr] = saved;
}

static inline bool cert_state_can_match_goal(const AbsState *st, int n_goal,
                                             const CertScopeClause *goal) {
    /* Sound goal intersection test: returns true if SOME concrete state in `st`
     * could satisfy ALL clauses of `goal`. Returns false ONLY if NO concrete
     * state in `st` can satisfy `goal`. */
    if (n_goal <= 0) return false;
    for (int i = 0; i < n_goal; i++) {
        Val v = st->ram[goal[i].addr & 0x07FFu];
        if (val_is_bot(v)) return false;
        if (goal[i].is_neq) {
            uint8_t c;
            if (val_is_const(v, &c) && c == goal[i].val) return false;
        } else {
            if (!val_has(v, goal[i].val)) return false;
        }
    }
    return true;
}

static inline bool cert_ram_matches_goal(const uint8_t ram[2048], int n_goal,
                                         const CertScopeClause *goal) {
    if (n_goal <= 0) return false;
    for (int i = 0; i < n_goal; i++) {
        uint8_t b = ram[goal[i].addr & 0x07FFu];
        if (goal[i].is_neq ? (b == goal[i].val) : (b != goal[i].val)) return false;
    }
    return true;
}

typedef enum {
    CERT_INIT_POWER_ON = 0,
    CERT_INIT_IDLE_RAM = 1,
    CERT_INIT_IDLE_ABS = 2
} CertInitKind;

typedef enum {
    CERT_TERM_INSTR       = 0, /* normal abs_step_instr (branch/JMP/JSR/RTS/RTI/yield) */
    CERT_TERM_JUMP_ENGINE = 1, /* JSR to return-address table dispatcher (re-verified from ROM) */
    CERT_TERM_YIELD       = 2  /* direct yield to leader at current pc (no instruction) */
} CertTermKind;

#define CERT_HDR_FLAG_REL    0x01u /* reserved bit 0: header includes RelDiff/RelBudget config */
#define CERT_HDR_FLAG_R1     0x02u /* reserved bit 1: verified under Theorem R1 safety check */
#define CERT_HDR_FLAG_ASSUME 0x04u /* reserved bit 2: conditional certificate with explicit assumption */
#define CERT_HDR_FLAG_RANK   0x08u /* reserved bit 3: rank-based progress certificate */

#define CERT_MAX_RANK_BYTES   4
#define CERT_MAX_EXIT_KINDS   8
#define CERT_MAX_EXIT_CLAUSES 4

typedef struct {
    uint8_t  n_bytes;
    uint16_t addrs[CERT_MAX_RANK_BYTES]; /* big-endian RAM addresses */
    uint32_t target;
    uint32_t divisor;
} CertRankSpec;

typedef struct {
    char            name[16];
    uint8_t         n_clauses;
    CertScopeClause clauses[CERT_MAX_EXIT_CLAUSES];
} CertExitKind;

static inline uint32_t cert_rank_of_val(const CertRankSpec *rk, uint64_t val) {
    if (val >= (uint64_t)rk->target) return 0u;
    return (uint32_t)(((uint64_t)rk->target - val) / (uint64_t)rk->divisor);
}

static inline uint32_t cert_rank_of_ram(const CertRankSpec *rk, const uint8_t ram[2048]) {
    uint64_t val = 0;
    for (int i = 0; i < rk->n_bytes; i++) {
        val = (val << 8) | (uint64_t)ram[rk->addrs[i] & 0x07FFu];
    }
    return cert_rank_of_val(rk, val);
}

static inline bool cert_rank_bounds(const CertRankSpec *rk, const AbsState *st,
                                    uint32_t *r_min_out, uint32_t *r_max_out) {
    uint64_t vmin = 0, vmax = 0;
    for (int i = 0; i < rk->n_bytes; i++) {
        Val v = st->ram[rk->addrs[i] & 0x07FFu];
        if (val_is_bot(v)) return false;
        vmin = (vmin << 8) | (uint64_t)val_min(v);
        vmax = (vmax << 8) | (uint64_t)val_max(v);
    }
    *r_min_out = cert_rank_of_val(rk, vmax);
    *r_max_out = cert_rank_of_val(rk, vmin);
    return true;
}

static inline void cert_rank_val_interval(const CertRankSpec *rk, uint32_t r,
                                          uint64_t *lo_out, uint64_t *hi_out) {
    uint64_t max_v = (rk->n_bytes >= 8) ? UINT64_MAX : ((1ULL << (8 * rk->n_bytes)) - 1ULL);
    uint64_t span = (uint64_t)rk->divisor - 1ULL;
    if (r == 0u) {
        *lo_out = ((uint64_t)rk->target > span) ? ((uint64_t)rk->target - span) : 0ULL;
        *hi_out = max_v;
        return;
    }
    uint64_t rD = (uint64_t)r * (uint64_t)rk->divisor;
    if (rD > (uint64_t)rk->target) {
        *lo_out = 1ULL; *hi_out = 0ULL;
        return;
    }
    *hi_out = (uint64_t)rk->target - rD;
    *lo_out = (*hi_out > span) ? (*hi_out - span) : 0ULL;
}

typedef void (*CertRankBoxFn)(const AbsState *box, uint16_t rank_v, void *ctx);

static inline void cert_split_be_boxes_rec(AbsState *st, const CertRankSpec *rk, int bi,
                                           uint64_t lo, uint64_t hi, uint16_t rank_v,
                                           CertRankBoxFn cb, void *ctx) {
    if (lo > hi) return;
    if (bi == (int)rk->n_bytes) {
        AbsState b = *st;
        if (abs_reduce_rel(&b)) cb(&b, rank_v, ctx);
        return;
    }
    int sh = 8 * ((int)rk->n_bytes - 1 - bi);
    uint64_t sub_mask = (sh == 0) ? 0ULL : ((1ULL << sh) - 1ULL);
    uint8_t b_lo = (uint8_t)((lo >> sh) & 0xFFu);
    uint8_t b_hi = (uint8_t)((hi >> sh) & 0xFFu);
    uint16_t addr = rk->addrs[bi] & 0x07FFu;
    Val saved = st->ram[addr];
    if (val_is_bot(saved)) return;

    if (b_lo == b_hi) {
        st->ram[addr] = val_meet(saved, val_const(b_lo));
        if (!val_is_bot(st->ram[addr])) {
            cert_split_be_boxes_rec(st, rk, bi + 1, lo & sub_mask, hi & sub_mask, rank_v, cb, ctx);
        }
        st->ram[addr] = saved;
        return;
    }
    int mid_lo = b_lo, mid_hi = b_hi;
    if ((lo & sub_mask) != 0ULL) {
        st->ram[addr] = val_meet(saved, val_const(b_lo));
        if (!val_is_bot(st->ram[addr])) {
            cert_split_be_boxes_rec(st, rk, bi + 1, lo & sub_mask, sub_mask, rank_v, cb, ctx);
        }
        mid_lo++;
    }
    if ((hi & sub_mask) != sub_mask) {
        st->ram[addr] = val_meet(saved, val_const(b_hi));
        if (!val_is_bot(st->ram[addr])) {
            cert_split_be_boxes_rec(st, rk, bi + 1, 0ULL, hi & sub_mask, rank_v, cb, ctx);
        }
        mid_hi--;
    }
    if (mid_lo <= mid_hi) {
        st->ram[addr] = val_meet(saved, val_range((uint8_t)mid_lo, (uint8_t)mid_hi));
        if (!val_is_bot(st->ram[addr])) {
            cert_split_be_boxes_rec(st, rk, bi + 1, 0ULL, sub_mask, rank_v, cb, ctx);
        }
    }
    st->ram[addr] = saved;
}

static inline void cert_split_state_by_rank(const AbsState *st, const CertRankSpec *rk,
                                            CertRankBoxFn cb, void *ctx) {
    uint32_t rmin = 0, rmax = 0;
    if (!cert_rank_bounds(rk, st, &rmin, &rmax)) return;
    if (rmax >= GHOST_NONE) rmax = GHOST_NONE - 1u;
    AbsState tmp = *st;
    for (uint32_t r = rmin; r <= rmax; r++) {
        uint64_t lo = 0, hi = 0;
        cert_rank_val_interval(rk, r, &lo, &hi);
        cert_split_be_boxes_rec(&tmp, rk, 0, lo, hi, (uint16_t)r, cb, ctx);
    }
}

static inline bool cert_exit_kind_can_match(const AbsState *st, const CertExitKind *ek) {
    if (ek->n_clauses == 0) return false;
    return cert_state_can_match_goal(st, ek->n_clauses, ek->clauses);
}

/* True iff `st` contains at least one concrete state matching NO declared exit kind (Finding 11A). */
static inline bool cert_state_has_unnamed_exit_rec(AbsState *st, int n_ek,
                                                   const CertExitKind *eks, int idx) {
    if (idx == n_ek) return !abs_is_bot(st);
    const CertExitKind *ek = &eks[idx];
    if (ek->n_clauses == 0) return cert_state_has_unnamed_exit_rec(st, n_ek, eks, idx + 1);
    for (int j = 0; j < ek->n_clauses; j++) {
        uint16_t a = ek->clauses[j].addr & 0x07FFu;
        Val saved = st->ram[a];
        Val fail_v;
        if (ek->clauses[j].is_neq) {
            fail_v = val_meet(saved, val_const(ek->clauses[j].val));
        } else {
            fail_v = saved;
            val_clr(&fail_v, ek->clauses[j].val);
        }
        if (!val_is_bot(fail_v)) {
            st->ram[a] = fail_v;
            bool found = cert_state_has_unnamed_exit_rec(st, n_ek, eks, idx + 1);
            st->ram[a] = saved;
            if (found) return true;
        }
    }
    return false;
}

static inline bool cert_state_has_unnamed_exit(const AbsState *st, int n_ek,
                                               const CertExitKind *eks) {
    if (abs_is_bot(st)) return false;
    AbsState tmp = *st;
    return cert_state_has_unnamed_exit_rec(&tmp, n_ek, eks, 0);
}

/* True iff `st` contains a concrete state that exits `scope` AND matches NO declared exit kind. */
static inline bool cert_state_has_unnamed_scope_exit(const AbsState *st,
                                                     int n_scope, const CertScopeClause *sc,
                                                     int n_ek, const CertExitKind *eks) {
    if (abs_is_bot(st) || n_scope <= 0) return false;
    AbsState tmp = *st;
    for (int i = 0; i < n_scope; i++) {
        uint16_t a = sc[i].addr & 0x07FFu;
        Val saved = tmp.ram[a];
        Val exit_v;
        if (sc[i].is_neq) {
            exit_v = val_meet(saved, val_const(sc[i].val));
        } else {
            exit_v = saved;
            val_clr(&exit_v, sc[i].val);
        }
        if (!val_is_bot(exit_v)) {
            tmp.ram[a] = exit_v;
            bool found = cert_state_has_unnamed_exit_rec(&tmp, n_ek, eks, 0);
            tmp.ram[a] = saved;
            if (found) return true;
        }
    }
    return false;
}

/* Minimal standalone SHA-256 for verdict commitments (Finding 9). */
static inline uint32_t cert_sha_rotr(uint32_t x, uint32_t n) {
    return (x >> n) | (x << (32u - n));
}

static inline void cert_sha256_block(uint32_t st[8], const uint8_t blk[64]) {
    static const uint32_t K[64] = {
        0x428a2f98u,0x71374491u,0xb5c0fbcfu,0xe9b5dba5u,0x3956c25bu,0x59f111f1u,0x923f82a4u,0xab1c5ed5u,
        0xd807aa98u,0x12835b01u,0x243185beu,0x550c7dc3u,0x72be5d74u,0x80deb1feu,0x9bdc06a7u,0xc19bf174u,
        0xe49b69c1u,0xefbe4786u,0x0fc19dc6u,0x240ca1ccu,0x2de92c6fu,0x4a7484aau,0x5cb0a9dcu,0x76f988dau,
        0x983e5152u,0xa831c66du,0xb00327c8u,0xbf597fc7u,0xc6e00bf3u,0xd5a79147u,0x06ca6351u,0x14292967u,
        0x27b70a85u,0x2e1b2138u,0x4d2c6dfcu,0x53380d13u,0x650a7354u,0x766a0abbu,0x81c2c92eu,0x92722c85u,
        0xa2bfe8a1u,0xa81a664bu,0xc24b8b70u,0xc76c51a3u,0xd192e819u,0xd6990624u,0xf40e3585u,0x106aa070u,
        0x19a4c116u,0x1e376c08u,0x2748774cu,0x34b0bcb5u,0x391c0cb3u,0x4ed8aa4au,0x5b9cca4fu,0x682e6ff3u,
        0x748f82eeu,0x78a5636fu,0x84c87814u,0x8cc70208u,0x90befffau,0xa4506cebu,0xbef9a3f7u,0xc67178f2u
    };
    uint32_t w[64];
    for (int i = 0; i < 16; i++) {
        w[i] = ((uint32_t)blk[i * 4] << 24) | ((uint32_t)blk[i * 4 + 1] << 16) |
               ((uint32_t)blk[i * 4 + 2] << 8) | (uint32_t)blk[i * 4 + 3];
    }
    for (int i = 16; i < 64; i++) {
        uint32_t s0 = cert_sha_rotr(w[i - 15], 7) ^ cert_sha_rotr(w[i - 15], 18) ^ (w[i - 15] >> 3);
        uint32_t s1 = cert_sha_rotr(w[i - 2], 17) ^ cert_sha_rotr(w[i - 2], 19) ^ (w[i - 2] >> 10);
        w[i] = w[i - 16] + s0 + w[i - 7] + s1;
    }
    uint32_t a = st[0], b = st[1], c = st[2], d = st[3];
    uint32_t e = st[4], f = st[5], g = st[6], h = st[7];
    for (int i = 0; i < 64; i++) {
        uint32_t S1 = cert_sha_rotr(e, 6) ^ cert_sha_rotr(e, 11) ^ cert_sha_rotr(e, 25);
        uint32_t ch = (e & f) ^ ((~e) & g);
        uint32_t t1 = h + S1 + ch + K[i] + w[i];
        uint32_t S0 = cert_sha_rotr(a, 2) ^ cert_sha_rotr(a, 13) ^ cert_sha_rotr(a, 22);
        uint32_t maj = (a & b) ^ (a & c) ^ (b & c);
        uint32_t t2 = S0 + maj;
        h = g; g = f; f = e; e = d + t1;
        d = c; c = b; b = a; a = t1 + t2;
    }
    st[0] += a; st[1] += b; st[2] += c; st[3] += d;
    st[4] += e; st[5] += f; st[6] += g; st[7] += h;
}

static inline void cert_sha256_hex(const uint8_t *data, size_t len, char out_hex[65]) {
    uint32_t st[8] = {
        0x6a09e667u,0xbb67ae85u,0x3c6ef372u,0xa54ff53au,
        0x510e527fu,0x9b05688cu,0x1f83d9abu,0x5be0cd19u
    };
    size_t off = 0;
    while (off + 64u <= len) {
        cert_sha256_block(st, data + off);
        off += 64u;
    }
    uint8_t tail[128];
    memset(tail, 0, sizeof(tail));
    size_t rem = len - off;
    if (rem > 0) memcpy(tail, data + off, rem);
    tail[rem] = 0x80u;
    size_t total_blk = (rem < 56u) ? 64u : 128u;
    uint64_t bitlen = (uint64_t)len * 8ULL;
    for (int i = 0; i < 8; i++) tail[total_blk - 1u - (size_t)i] = (uint8_t)(bitlen >> (8 * i));
    cert_sha256_block(st, tail);
    if (total_blk == 128u) cert_sha256_block(st, tail + 64);
    static const char HEX[] = "0123456789abcdef";
    for (int i = 0; i < 8; i++) {
        for (int j = 0; j < 8; j++) {
            out_hex[i * 8 + j] = HEX[(st[i] >> (28 - 4 * j)) & 0xFu];
        }
    }
    out_hex[64] = '\0';
}

static inline void cert_rom_sha256_hex(const NromRom *rom, char out_hex[65]) {
    cert_sha256_hex(rom->prg, 32768u, out_hex);
}

typedef enum {
    ASSUME_EQ = 0,
    ASSUME_NE = 1,
    ASSUME_LT = 2,
    ASSUME_LE = 3,
    ASSUME_GT = 4,
    ASSUME_GE = 5
} AssumeOp;

typedef struct {
    uint16_t addr;
    uint8_t  val;
    uint8_t  op; /* AssumeOp */
} CertAssumeClause;

static inline Val cert_assume_mask(uint8_t op, uint8_t v) {
    switch (op) {
        case ASSUME_EQ: return val_const(v);
        case ASSUME_NE: { Val m = val_top(); val_clr(&m, v); return m; }
        case ASSUME_LT: return (v == 0) ? val_bot() : val_range(0, (uint8_t)(v - 1u));
        case ASSUME_LE: return val_range(0, v);
        case ASSUME_GT: return (v == 255) ? val_bot() : val_range((uint8_t)(v + 1u), 255);
        case ASSUME_GE: return val_range(v, 255);
        default: return val_top();
    }
}

static inline bool cert_ram_satisfies_assume(const uint8_t ram[2048], int n_assume,
                                             const CertAssumeClause *as) {
    for (int i = 0; i < n_assume; i++) {
        uint8_t b = ram[as[i].addr & 0x07FFu];
        switch (as[i].op) {
            case ASSUME_EQ: if (!(b == as[i].val)) return false; break;
            case ASSUME_NE: if (!(b != as[i].val)) return false; break;
            case ASSUME_LT: if (!(b <  as[i].val)) return false; break;
            case ASSUME_LE: if (!(b <= as[i].val)) return false; break;
            case ASSUME_GT: if (!(b >  as[i].val)) return false; break;
            case ASSUME_GE: if (!(b >= as[i].val)) return false; break;
            default: break;
        }
    }
    return true;
}

static inline bool cert_apply_assume(AbsState *st, int n_assume,
                                     const CertAssumeClause *as) {
    if (n_assume <= 0) return true;
    for (int i = 0; i < n_assume; i++) {
        uint16_t a = as[i].addr & 0x07FFu;
        Val m = cert_assume_mask(as[i].op, as[i].val);
        Val nv = val_meet(st->ram[a], m);
        if (val_is_bot(nv)) return false;
        if (!val_eq(nv, st->ram[a])) {
            st->ram[a] = nv;
            for (int r = 0; r < 3; r++) {
                if (st->prov.reg_alias[r] == (int16_t)a) {
                    Val *rp = abs_reg_ptr(st, r);
                    *rp = val_meet(*rp, val_rotl(nv, st->prov.reg_alias_off[r]));
                    if (val_is_bot(*rp)) return false;
                }
            }
            if (!abs_reduce_rel(st)) return false;
        }
    }
    return true;
}

static inline const char *cert_assume_op_str(uint8_t op) {
    switch (op) {
        case ASSUME_EQ: return "=";
        case ASSUME_NE: return "!=";
        case ASSUME_LT: return "<";
        case ASSUME_LE: return "<=";
        case ASSUME_GT: return ">";
        case ASSUME_GE: return ">=";
        default: return "?";
    }
}

typedef struct {
    uint16_t addr_a;
    uint16_t addr_b;
} CertRelDiff;

typedef struct {
    uint16_t ctr_addr;
    uint16_t reg_lo;
    uint16_t reg_hi;
    uint8_t  watch1;
    uint8_t  watch2;
} CertRelBudget;

typedef struct {
    uint64_t rom_hash;
    uint16_t idle_pc;
    uint8_t  init_kind;
    uint8_t  n_scope;
    uint16_t bound_n;    /* 0 = unbounded invariant; >0 = ghost lower bound N */
    uint8_t  n_goal;     /* goal clauses (required >= 1 when bound_n > 0) */
    uint8_t  reserved;   /* bit 0 = CERT_HDR_FLAG_REL */
    uint32_t n_ram_chunks;
    uint32_t n_nodes;
    uint32_t init_node_id;
    uint32_t n_idle_edges;
    uint32_t n_body_edges;
    CertScopeClause scope[CERT_MAX_SCOPE];
    CertScopeClause goal[CERT_MAX_SCOPE];
    uint8_t       n_rel_diff;
    uint8_t       n_rel_bud;
    CertRelDiff   rel_diff[MAX_REL_DIFF];
    CertRelBudget rel_bud[MAX_REL_BUDGET];
    uint8_t          n_assume;
    CertAssumeClause assume[CERT_MAX_ASSUME];
    uint8_t          has_rank;
    CertRankSpec     rank;
    uint8_t          n_exit_kinds;
    CertExitKind     exit_kinds[CERT_MAX_EXIT_KINDS];
} CertHeader;

static inline void cert_apply_rel_config(AbsState *st, const CertHeader *hdr) {
    st->rel_diff_n = hdr->n_rel_diff;
    for (int i = 0; i < hdr->n_rel_diff; i++) {
        st->rel_diff_a[i] = hdr->rel_diff[i].addr_a & 0x07FFu;
        st->rel_diff_b[i] = hdr->rel_diff[i].addr_b & 0x07FFu;
    }
    st->rel_bud_n = hdr->n_rel_bud;
    for (int i = 0; i < hdr->n_rel_bud; i++) {
        st->rel_bud_ctr[i] = hdr->rel_bud[i].ctr_addr & 0x07FFu;
        st->rel_bud_lo[i]  = hdr->rel_bud[i].reg_lo & 0x07FFu;
        st->rel_bud_hi[i]  = hdr->rel_bud[i].reg_hi & 0x07FFu;
        st->rel_bud_w1[i]  = hdr->rel_bud[i].watch1;
        st->rel_bud_w2[i]  = hdr->rel_bud[i].watch2;
    }
    abs_rel_init_values(st);
}

static inline uint64_t cert_rom_hash(const NromRom *rom) {
    uint64_t h = 14695981039346656037ULL;
    for (int i = 0; i < 32768; i++) {
        h ^= rom->prg[i];
        h *= 1099511628211ULL;
    }
    h ^= (uint8_t)(rom->reset_vec & 0xFFu); h *= 1099511628211ULL;
    h ^= (uint8_t)(rom->reset_vec >> 8);    h *= 1099511628211ULL;
    h ^= (uint8_t)(rom->nmi_vec & 0xFFu);   h *= 1099511628211ULL;
    h ^= (uint8_t)(rom->nmi_vec >> 8);      h *= 1099511628211ULL;
    return h;
}

static inline bool cert_w_u8(FILE *f, uint8_t v)  { return fwrite(&v, 1, 1, f) == 1; }
static inline bool cert_w_u16(FILE *f, uint16_t v) {
    uint8_t b[2] = { (uint8_t)(v & 0xFFu), (uint8_t)(v >> 8) };
    return fwrite(b, 1, 2, f) == 2;
}
static inline bool cert_w_i16(FILE *f, int16_t v) { return cert_w_u16(f, (uint16_t)v); }
static inline bool cert_w_u32(FILE *f, uint32_t v) {
    uint8_t b[4] = {
        (uint8_t)(v & 0xFFu), (uint8_t)((v >> 8) & 0xFFu),
        (uint8_t)((v >> 16) & 0xFFu), (uint8_t)(v >> 24)
    };
    return fwrite(b, 1, 4, f) == 4;
}
static inline bool cert_w_u64(FILE *f, uint64_t v) {
    uint8_t b[8];
    for (int i = 0; i < 8; i++) b[i] = (uint8_t)((v >> (8 * i)) & 0xFFu);
    return fwrite(b, 1, 8, f) == 8;
}

static inline bool cert_r_u8(FILE *f, uint8_t *v)  { return fread(v, 1, 1, f) == 1; }
static inline bool cert_r_u16(FILE *f, uint16_t *v) {
    uint8_t b[2];
    if (fread(b, 1, 2, f) != 2) return false;
    *v = (uint16_t)(b[0] | ((uint16_t)b[1] << 8));
    return true;
}
static inline bool cert_r_i16(FILE *f, int16_t *v) {
    uint16_t u;
    if (!cert_r_u16(f, &u)) return false;
    *v = (int16_t)u;
    return true;
}
static inline bool cert_r_u32(FILE *f, uint32_t *v) {
    uint8_t b[4];
    if (fread(b, 1, 4, f) != 4) return false;
    *v = (uint32_t)b[0] | ((uint32_t)b[1] << 8) | ((uint32_t)b[2] << 16) | ((uint32_t)b[3] << 24);
    return true;
}
static inline bool cert_r_u64(FILE *f, uint64_t *v) {
    uint8_t b[8];
    if (fread(b, 1, 8, f) != 8) return false;
    uint64_t r = 0;
    for (int i = 0; i < 8; i++) r |= ((uint64_t)b[i] << (8 * i));
    *v = r;
    return true;
}

static inline bool cert_write_val(FILE *f, Val v) {
    int c = val_count(v);
    if (c == 0) return cert_w_u8(f, 0);
    if (c == 1) {
        uint8_t b[2] = { 1, val_min(v) };
        return fwrite(b, 1, 2, f) == 2;
    }
    if (c == 256) return cert_w_u8(f, 2);
    if (c <= 28) {
        uint8_t buf[30];
        buf[0] = 3;
        buf[1] = (uint8_t)c;
        int k = 2;
        for (int w = 0; w < 4; w++) {
            uint64_t m = v.w[w];
            while (m) {
                int bit = __builtin_ctzll(m); m &= m - 1;
                buf[k++] = (uint8_t)((w << 6) | bit);
            }
        }
        return fwrite(buf, 1, (size_t)k, f) == (size_t)k;
    }
    if (!cert_w_u8(f, 4)) return false;
    for (int w = 0; w < 4; w++) {
        if (!cert_w_u64(f, v.w[w])) return false;
    }
    return true;
}

static inline bool cert_read_val(FILE *f, Val *v) {
    uint8_t tag;
    if (!cert_r_u8(f, &tag)) return false;
    if (tag == 0) { *v = val_bot(); return true; }
    if (tag == 1) {
        uint8_t x;
        if (!cert_r_u8(f, &x)) return false;
        *v = val_const(x);
        return true;
    }
    if (tag == 2) { *v = val_top(); return true; }
    if (tag == 3) {
        uint8_t cnt;
        if (!cert_r_u8(f, &cnt) || cnt == 0 || cnt > 28) return false;
        uint8_t elems[28];
        if (fread(elems, 1, cnt, f) != cnt) return false;
        *v = val_bot();
        for (int i = 0; i < cnt; i++) val_set(v, elems[i]);
        return true;
    }
    if (tag == 4) {
        for (int w = 0; w < 4; w++) {
            if (!cert_r_u64(f, &v->w[w])) return false;
        }
        return true;
    }
    return false;
}

static inline bool cert_write_prov(FILE *f, const Provenance *p) {
    for (int r = 0; r < 3; r++) {
        if (!cert_w_i16(f, p->reg_alias[r])) return false;
        if (!cert_w_u8(f, p->reg_alias_off[r])) return false;
    }
    if (!cert_w_u8(f, (uint8_t)p->nz_reg)) return false;
    if (!cert_w_i16(f, p->nz_ram)) return false;
    if (!cert_w_u8(f, (uint8_t)p->cmp_reg)) return false;
    if (!cert_w_i16(f, p->cmp_lhs_ram)) return false;
    if (!cert_w_u8(f, p->cmp_lhs_off)) return false;
    if (!cert_w_i16(f, p->cmp_rhs_ram)) return false;
    if (!cert_write_val(f, p->cmp_rhs_val)) return false;
    if (!cert_w_i16(f, p->and_ram)) return false;
    if (!cert_w_u8(f, p->and_mask)) return false;
    if (!cert_w_i16(f, p->bit_ram)) return false;
    if (!cert_w_i16(f, p->carry_ram)) return false;
    if (!cert_w_u8(f, p->carry_bit)) return false;
    if (!cert_w_u8(f, (uint8_t)p->idx_alias_val_reg)) return false;
    if (!cert_w_u8(f, (uint8_t)p->idx_alias_reg)) return false;
    if (!cert_w_u16(f, p->idx_alias_base)) return false;
    if (!cert_w_u8(f, p->idx_alias_zp ? 1 : 0)) return false;
    if (!cert_w_u8(f, (uint8_t)p->idx_guard_reg)) return false;
    if (!cert_w_u16(f, p->idx_guard_base)) return false;
    if (!cert_w_u8(f, p->idx_guard_zp ? 1 : 0)) return false;
    if (!cert_write_val(f, p->idx_guard_val)) return false;
    if (!cert_w_u8(f, (uint8_t)p->rom_val_reg)) return false;
    if (!cert_w_u8(f, (uint8_t)p->rom_idx_reg)) return false;
    if (!cert_w_i16(f, p->rom_idx_ram)) return false;
    if (!cert_w_u8(f, p->rom_idx_ram_off)) return false;
    if (!cert_w_u8(f, p->rom_is_izy ? 1 : 0)) return false;
    if (!cert_w_u8(f, p->rom_zp)) return false;
    if (!cert_w_u16(f, p->rom_base)) return false;
    if (!cert_w_u8(f, p->rom_mask)) return false;
    if (!cert_w_u8(f, (uint8_t)p->rom_shift)) return false;
    if (!cert_w_u8(f, p->rom_add_off)) return false;
    if (!cert_w_i16(f, p->srom_val_ram)) return false;
    if (!cert_w_i16(f, p->srom_idx_ram)) return false;
    if (!cert_w_u8(f, p->srom_idx_ram_off)) return false;
    if (!cert_w_u8(f, p->srom_is_izy ? 1 : 0)) return false;
    if (!cert_w_u8(f, p->srom_zp)) return false;
    if (!cert_w_u16(f, p->srom_base)) return false;
    if (!cert_w_u8(f, p->srom_mask)) return false;
    if (!cert_w_u8(f, (uint8_t)p->srom_shift)) return false;
    if (!cert_w_u8(f, p->srom_add_off)) return false;
    if (!cert_w_u8(f, p->has_c_split ? 1 : 0)) return false;
    if (p->has_c_split) {
        if (!cert_write_val(f, p->c_split_0)) return false;
        if (!cert_write_val(f, p->c_split_1)) return false;
    }
    if (!cert_w_u8(f, (uint8_t)p->cmp_rhs_rom_idx_reg)) return false;
    if (!cert_w_i16(f, p->cmp_rhs_rom_idx_ram)) return false;
    if (!cert_w_u16(f, p->cmp_rhs_rom_base)) return false;
    return true;
}

static inline bool cert_read_prov(FILE *f, Provenance *p) {
    prov_clear(p);
    uint8_t u;
    for (int r = 0; r < 3; r++) {
        if (!cert_r_i16(f, &p->reg_alias[r])) return false;
        if (!cert_r_u8(f, &p->reg_alias_off[r])) return false;
    }
    if (!cert_r_u8(f, &u)) return false; p->nz_reg = (int8_t)u;
    if (!cert_r_i16(f, &p->nz_ram)) return false;
    if (!cert_r_u8(f, &u)) return false; p->cmp_reg = (int8_t)u;
    if (!cert_r_i16(f, &p->cmp_lhs_ram)) return false;
    if (!cert_r_u8(f, &p->cmp_lhs_off)) return false;
    if (!cert_r_i16(f, &p->cmp_rhs_ram)) return false;
    if (!cert_read_val(f, &p->cmp_rhs_val)) return false;
    if (!cert_r_i16(f, &p->and_ram)) return false;
    if (!cert_r_u8(f, &p->and_mask)) return false;
    if (!cert_r_i16(f, &p->bit_ram)) return false;
    if (!cert_r_i16(f, &p->carry_ram)) return false;
    if (!cert_r_u8(f, &p->carry_bit)) return false;
    if (!cert_r_u8(f, &u)) return false; p->idx_alias_val_reg = (int8_t)u;
    if (!cert_r_u8(f, &u)) return false; p->idx_alias_reg = (int8_t)u;
    if (!cert_r_u16(f, &p->idx_alias_base)) return false;
    if (!cert_r_u8(f, &u)) return false; p->idx_alias_zp = (u != 0);
    if (!cert_r_u8(f, &u)) return false; p->idx_guard_reg = (int8_t)u;
    if (!cert_r_u16(f, &p->idx_guard_base)) return false;
    if (!cert_r_u8(f, &u)) return false; p->idx_guard_zp = (u != 0);
    if (!cert_read_val(f, &p->idx_guard_val)) return false;
    if (!cert_r_u8(f, &u)) return false; p->rom_val_reg = (int8_t)u;
    if (!cert_r_u8(f, &u)) return false; p->rom_idx_reg = (int8_t)u;
    if (!cert_r_i16(f, &p->rom_idx_ram)) return false;
    if (!cert_r_u8(f, &p->rom_idx_ram_off)) return false;
    if (!cert_r_u8(f, &u)) return false; p->rom_is_izy = (u != 0);
    if (!cert_r_u8(f, &p->rom_zp)) return false;
    if (!cert_r_u16(f, &p->rom_base)) return false;
    if (!cert_r_u8(f, &p->rom_mask)) return false;
    if (!cert_r_u8(f, &u)) return false; p->rom_shift = (int8_t)u;
    if (!cert_r_u8(f, &p->rom_add_off)) return false;
    if (!cert_r_i16(f, &p->srom_val_ram)) return false;
    if (!cert_r_i16(f, &p->srom_idx_ram)) return false;
    if (!cert_r_u8(f, &p->srom_idx_ram_off)) return false;
    if (!cert_r_u8(f, &u)) return false; p->srom_is_izy = (u != 0);
    if (!cert_r_u8(f, &p->srom_zp)) return false;
    if (!cert_r_u16(f, &p->srom_base)) return false;
    if (!cert_r_u8(f, &p->srom_mask)) return false;
    if (!cert_r_u8(f, &u)) return false; p->srom_shift = (int8_t)u;
    if (!cert_r_u8(f, &p->srom_add_off)) return false;
    if (!cert_r_u8(f, &u)) return false; p->has_c_split = (u != 0);
    if (p->has_c_split) {
        if (!cert_read_val(f, &p->c_split_0)) return false;
        if (!cert_read_val(f, &p->c_split_1)) return false;
    }
    if (!cert_r_u8(f, &u)) return false; p->cmp_rhs_rom_idx_reg = (int8_t)u;
    if (!cert_r_i16(f, &p->cmp_rhs_rom_idx_ram)) return false;
    if (!cert_r_u16(f, &p->cmp_rhs_rom_base)) return false;
    return true;
}

static inline bool cert_write_header(FILE *f, const CertHeader *hdr) {
    if (fwrite(CERT_MAGIC, 1, CERT_MAGIC_LEN, f) != CERT_MAGIC_LEN ||
        !cert_w_u64(f, hdr->rom_hash) ||
        !cert_w_u16(f, hdr->idle_pc) ||
        !cert_w_u8(f, hdr->init_kind) ||
        !cert_w_u8(f, hdr->n_scope) ||
        !cert_w_u16(f, hdr->bound_n) ||
        !cert_w_u8(f, hdr->n_goal) ||
        !cert_w_u8(f, hdr->reserved) ||
        !cert_w_u32(f, hdr->n_ram_chunks) ||
        !cert_w_u32(f, hdr->n_nodes) ||
        !cert_w_u32(f, hdr->init_node_id) ||
        !cert_w_u32(f, hdr->n_idle_edges) ||
        !cert_w_u32(f, hdr->n_body_edges)) {
        return false;
    }
    for (int s = 0; s < hdr->n_scope; s++) {
        if (!cert_w_u16(f, hdr->scope[s].addr) ||
            !cert_w_u8(f, hdr->scope[s].val) ||
            !cert_w_u8(f, hdr->scope[s].is_neq)) {
            return false;
        }
    }
    for (int g = 0; g < hdr->n_goal; g++) {
        if (!cert_w_u16(f, hdr->goal[g].addr) ||
            !cert_w_u8(f, hdr->goal[g].val) ||
            !cert_w_u8(f, hdr->goal[g].is_neq)) {
            return false;
        }
    }
    if (hdr->reserved & CERT_HDR_FLAG_REL) {
        if (!cert_w_u8(f, hdr->n_rel_diff) || !cert_w_u8(f, hdr->n_rel_bud)) return false;
        for (int i = 0; i < hdr->n_rel_diff; i++) {
            if (!cert_w_u16(f, hdr->rel_diff[i].addr_a) ||
                !cert_w_u16(f, hdr->rel_diff[i].addr_b)) return false;
        }
        for (int i = 0; i < hdr->n_rel_bud; i++) {
            if (!cert_w_u16(f, hdr->rel_bud[i].ctr_addr) ||
                !cert_w_u16(f, hdr->rel_bud[i].reg_lo) ||
                !cert_w_u16(f, hdr->rel_bud[i].reg_hi) ||
                !cert_w_u8(f, hdr->rel_bud[i].watch1) ||
                !cert_w_u8(f, hdr->rel_bud[i].watch2)) return false;
        }
    }
    if (hdr->reserved & CERT_HDR_FLAG_ASSUME) {
        if (!cert_w_u8(f, hdr->n_assume)) return false;
        for (int i = 0; i < hdr->n_assume; i++) {
            if (!cert_w_u16(f, hdr->assume[i].addr) ||
                !cert_w_u8(f, hdr->assume[i].val) ||
                !cert_w_u8(f, hdr->assume[i].op)) return false;
        }
    }
    if (hdr->reserved & CERT_HDR_FLAG_RANK) {
        if (!cert_w_u8(f, hdr->rank.n_bytes) ||
            !cert_w_u32(f, hdr->rank.target) ||
            !cert_w_u32(f, hdr->rank.divisor)) return false;
        for (int i = 0; i < hdr->rank.n_bytes; i++) {
            if (!cert_w_u16(f, hdr->rank.addrs[i])) return false;
        }
        if (!cert_w_u8(f, hdr->n_exit_kinds)) return false;
        for (int k = 0; k < hdr->n_exit_kinds; k++) {
            if (fwrite(hdr->exit_kinds[k].name, 1, 16, f) != 16 ||
                !cert_w_u8(f, hdr->exit_kinds[k].n_clauses)) return false;
            for (int c = 0; c < hdr->exit_kinds[k].n_clauses; c++) {
                if (!cert_w_u16(f, hdr->exit_kinds[k].clauses[c].addr) ||
                    !cert_w_u8(f, hdr->exit_kinds[k].clauses[c].val) ||
                    !cert_w_u8(f, hdr->exit_kinds[k].clauses[c].is_neq)) return false;
            }
        }
    }
    return true;
}

static inline bool cert_read_header(FILE *f, CertHeader *hdr) {
    memset(hdr, 0, sizeof(*hdr));
    uint8_t magic[CERT_MAGIC_LEN];
    if (fread(magic, 1, CERT_MAGIC_LEN, f) != CERT_MAGIC_LEN ||
        memcmp(magic, CERT_MAGIC, CERT_MAGIC_LEN) != 0) {
        return false;
    }
    if (!cert_r_u64(f, &hdr->rom_hash) ||
        !cert_r_u16(f, &hdr->idle_pc) ||
        !cert_r_u8(f, &hdr->init_kind) ||
        !cert_r_u8(f, &hdr->n_scope) || hdr->n_scope > CERT_MAX_SCOPE ||
        !cert_r_u16(f, &hdr->bound_n) ||
        !cert_r_u8(f, &hdr->n_goal) || hdr->n_goal > CERT_MAX_SCOPE ||
        !cert_r_u8(f, &hdr->reserved) ||
        !cert_r_u32(f, &hdr->n_ram_chunks) ||
        !cert_r_u32(f, &hdr->n_nodes) ||
        !cert_r_u32(f, &hdr->init_node_id) ||
        !cert_r_u32(f, &hdr->n_idle_edges) ||
        !cert_r_u32(f, &hdr->n_body_edges)) {
        return false;
    }
    for (int s = 0; s < hdr->n_scope; s++) {
        if (!cert_r_u16(f, &hdr->scope[s].addr) ||
            !cert_r_u8(f, &hdr->scope[s].val) ||
            !cert_r_u8(f, &hdr->scope[s].is_neq)) {
            return false;
        }
    }
    for (int g = 0; g < hdr->n_goal; g++) {
        if (!cert_r_u16(f, &hdr->goal[g].addr) ||
            !cert_r_u8(f, &hdr->goal[g].val) ||
            !cert_r_u8(f, &hdr->goal[g].is_neq)) {
            return false;
        }
    }
    if (hdr->reserved & CERT_HDR_FLAG_REL) {
        if (!cert_r_u8(f, &hdr->n_rel_diff) || hdr->n_rel_diff > MAX_REL_DIFF ||
            !cert_r_u8(f, &hdr->n_rel_bud)  || hdr->n_rel_bud > MAX_REL_BUDGET) {
            return false;
        }
        for (int i = 0; i < hdr->n_rel_diff; i++) {
            if (!cert_r_u16(f, &hdr->rel_diff[i].addr_a) ||
                !cert_r_u16(f, &hdr->rel_diff[i].addr_b)) return false;
        }
        for (int i = 0; i < hdr->n_rel_bud; i++) {
            if (!cert_r_u16(f, &hdr->rel_bud[i].ctr_addr) ||
                !cert_r_u16(f, &hdr->rel_bud[i].reg_lo) ||
                !cert_r_u16(f, &hdr->rel_bud[i].reg_hi) ||
                !cert_r_u8(f, &hdr->rel_bud[i].watch1) ||
                !cert_r_u8(f, &hdr->rel_bud[i].watch2)) return false;
        }
    }
    if (hdr->reserved & CERT_HDR_FLAG_ASSUME) {
        if (!cert_r_u8(f, &hdr->n_assume) || hdr->n_assume == 0 ||
            hdr->n_assume > CERT_MAX_ASSUME) return false;
        for (int i = 0; i < hdr->n_assume; i++) {
            if (!cert_r_u16(f, &hdr->assume[i].addr) ||
                !cert_r_u8(f, &hdr->assume[i].val) ||
                !cert_r_u8(f, &hdr->assume[i].op) ||
                hdr->assume[i].op > ASSUME_GE) return false;
        }
    }
    if (hdr->reserved & CERT_HDR_FLAG_RANK) {
        hdr->has_rank = 1;
        if (!cert_r_u8(f, &hdr->rank.n_bytes) || hdr->rank.n_bytes == 0 ||
            hdr->rank.n_bytes > CERT_MAX_RANK_BYTES ||
            !cert_r_u32(f, &hdr->rank.target) ||
            !cert_r_u32(f, &hdr->rank.divisor) || hdr->rank.divisor == 0 ||
            (hdr->rank.target / hdr->rank.divisor) >= GHOST_NONE) return false;
        for (int i = 0; i < hdr->rank.n_bytes; i++) {
            if (!cert_r_u16(f, &hdr->rank.addrs[i])) return false;
        }
        if (!cert_r_u8(f, &hdr->n_exit_kinds) || hdr->n_exit_kinds > CERT_MAX_EXIT_KINDS) return false;
        for (int k = 0; k < hdr->n_exit_kinds; k++) {
            if (fread(hdr->exit_kinds[k].name, 1, 16, f) != 16 ||
                !cert_r_u8(f, &hdr->exit_kinds[k].n_clauses) ||
                hdr->exit_kinds[k].n_clauses == 0 ||
                hdr->exit_kinds[k].n_clauses > CERT_MAX_EXIT_CLAUSES) return false;
            hdr->exit_kinds[k].name[15] = '\0';
            for (int c = 0; c < hdr->exit_kinds[k].n_clauses; c++) {
                if (!cert_r_u16(f, &hdr->exit_kinds[k].clauses[c].addr) ||
                    !cert_r_u8(f, &hdr->exit_kinds[k].clauses[c].val) ||
                    !cert_r_u8(f, &hdr->exit_kinds[k].clauses[c].is_neq)) return false;
            }
        }
    }
    return true;
}

#define CERT_PACK_MAX 80000u

typedef struct {
    uint8_t *p;
    uint32_t pos;
    uint32_t cap;
    bool     err;
} PackWriter;

typedef struct {
    const uint8_t *p;
    uint32_t pos;
    uint32_t len;
    bool     err;
} PackReader;

static inline void pw_u8(PackWriter *w, uint8_t v) {
    if (w->pos + 1u > w->cap) { w->err = true; return; }
    w->p[w->pos++] = v;
}
static inline void pw_u16(PackWriter *w, uint16_t v) {
    if (w->pos + 2u > w->cap) { w->err = true; return; }
    w->p[w->pos++] = (uint8_t)(v & 0xFFu);
    w->p[w->pos++] = (uint8_t)(v >> 8);
}
static inline void pw_i16(PackWriter *w, int16_t v) { pw_u16(w, (uint16_t)v); }
static inline void pw_u64(PackWriter *w, uint64_t v) {
    if (w->pos + 8u > w->cap) { w->err = true; return; }
    for (int i = 0; i < 8; i++) w->p[w->pos++] = (uint8_t)((v >> (8 * i)) & 0xFFu);
}
static inline void pw_val(PackWriter *w, Val v) {
    int c = val_count(v);
    if (c == 0) { pw_u8(w, 0); return; }
    if (c == 1) { pw_u8(w, 1); pw_u8(w, val_min(v)); return; }
    if (c == 256) { pw_u8(w, 2); return; }
    uint8_t lo = val_min(v), hi = val_max(v);
    if (c == (int)hi - (int)lo + 1) {
        pw_u8(w, 7); pw_u8(w, lo); pw_u8(w, hi);
        return;
    }
    if (c <= 28) {
        pw_u8(w, 3);
        pw_u8(w, (uint8_t)c);
        for (int wi = 0; wi < 4; wi++) {
            uint64_t m = v.w[wi];
            while (m) {
                int bit = __builtin_ctzll(m); m &= m - 1;
                pw_u8(w, (uint8_t)((wi << 6) | bit));
            }
        }
        return;
    }
    pw_u8(w, 4);
    for (int wi = 0; wi < 4; wi++) pw_u64(w, v.w[wi]);
}

static inline uint8_t pr_u8(PackReader *r) {
    if (r->pos + 1u > r->len) { r->err = true; return 0; }
    return r->p[r->pos++];
}
static inline uint16_t pr_u16(PackReader *r) {
    if (r->pos + 2u > r->len) { r->err = true; return 0; }
    uint16_t v = (uint16_t)(r->p[r->pos] | ((uint16_t)r->p[r->pos + 1u] << 8));
    r->pos += 2u;
    return v;
}
static inline int16_t pr_i16(PackReader *r) { return (int16_t)pr_u16(r); }
static inline uint64_t pr_u64(PackReader *r) {
    if (r->pos + 8u > r->len) { r->err = true; return 0; }
    uint64_t v = 0;
    for (int i = 0; i < 8; i++) v |= ((uint64_t)r->p[r->pos++] << (8 * i));
    return v;
}
static inline Val pr_val(PackReader *r) {
    uint8_t tag = pr_u8(r);
    if (r->err) return val_bot();
    if (tag == 0) return val_bot();
    if (tag == 1) return val_const(pr_u8(r));
    if (tag == 2) return val_top();
    if (tag == 3) {
        uint8_t cnt = pr_u8(r);
        if (cnt == 0 || cnt > 28) { r->err = true; return val_bot(); }
        Val v = val_bot();
        for (int i = 0; i < cnt; i++) val_set(&v, pr_u8(r));
        return v;
    }
    if (tag == 4) {
        Val v;
        for (int wi = 0; wi < 4; wi++) v.w[wi] = pr_u64(r);
        return v;
    }
    if (tag == 7) {
        uint8_t lo = pr_u8(r), hi = pr_u8(r);
        if (r->err || lo > hi) { r->err = true; return val_bot(); }
        return val_range(lo, hi);
    }
    r->err = true;
    return val_bot();
}

#define CERT_CHUNK_PACK_MAX 2400u
#define CERT_META_PACK_MAX  4096u

static inline uint32_t cert_pack_chunk(uint8_t *out, uint32_t cap, const Val ram64[CERT_CHUNK_BYTES]) {
    PackWriter w = { out, 0, cap, false };
    uint32_t a = 0;
    while (a < CERT_CHUNK_BYTES) {
        Val v = ram64[a];
        int c = val_count(v);
        if (c == 1) {
            uint8_t b = val_min(v);
            uint32_t run = 1;
            while (a + run < CERT_CHUNK_BYTES && val_eq(ram64[a + run], v)) run++;
            if (run >= 2) {
                pw_u8(&w, 5);
                pw_u8(&w, b);
                pw_u8(&w, (uint8_t)(run - 1));
                a += run;
                continue;
            }
        } else if (c == 256) {
            uint32_t run = 1;
            while (a + run < CERT_CHUNK_BYTES && val_eq(ram64[a + run], v)) run++;
            if (run >= 3) {
                pw_u8(&w, 6);
                pw_u8(&w, (uint8_t)(run - 1));
                a += run;
                continue;
            }
        }
        pw_val(&w, v);
        a++;
    }
    return w.err ? 0u : w.pos;
}

static inline bool cert_unpack_chunk(const uint8_t *in, uint32_t len, Val ram64[CERT_CHUNK_BYTES]) {
    PackReader r = { in, 0, len, false };
    uint32_t a = 0;
    while (a < CERT_CHUNK_BYTES) {
        if (r.pos >= r.len) return false;
        uint8_t tag = r.p[r.pos];
        if (tag == 5) {
            r.pos++;
            uint8_t b = pr_u8(&r);
            uint32_t run = (uint32_t)pr_u8(&r) + 1u;
            if (r.err || a + run > CERT_CHUNK_BYTES) return false;
            Val vc = val_const(b);
            for (uint32_t k = 0; k < run; k++) ram64[a + k] = vc;
            a += run;
        } else if (tag == 6) {
            r.pos++;
            uint32_t run = (uint32_t)pr_u8(&r) + 1u;
            if (r.err || a + run > CERT_CHUNK_BYTES) return false;
            Val vt = val_top();
            for (uint32_t k = 0; k < run; k++) ram64[a + k] = vt;
            a += run;
        } else {
            ram64[a++] = pr_val(&r);
            if (r.err) return false;
        }
    }
    return !r.err && r.pos == r.len;
}

static inline uint32_t cert_pack_meta(uint8_t *out, uint32_t cap, const AbsState *st) {
    PackWriter w = { out, 0, cap, false };
    pw_val(&w, st->a);
    pw_val(&w, st->x);
    pw_val(&w, st->y);
    pw_val(&w, st->s);
    pw_u8(&w, st->p_can0);
    pw_u8(&w, st->p_can1);
    pw_u8(&w, st->nmi_en);
    pw_u8(&w, st->nmi_disabled);
    pw_u8(&w, st->vbl_cleared);
    pw_u8(&w, (uint8_t)((st->in_reset & 1u) | ((st->nmi_inhibit & 1u) << 1) | ((st->reset_nmi_ever & 1u) << 2)));
    pw_u8(&w, st->port_strobe);
    pw_u8(&w, st->port_bit[0]);
    pw_u8(&w, st->port_bit[1]);
    pw_u8(&w, st->start_mode);
    pw_u16(&w, st->ghost_tick);

    const Provenance *p = &st->prov;
    for (int r = 0; r < 3; r++) { pw_i16(&w, p->reg_alias[r]); pw_u8(&w, p->reg_alias_off[r]); }
    pw_u8(&w, (uint8_t)p->nz_reg);
    pw_i16(&w, p->nz_ram);
    pw_u8(&w, (uint8_t)p->cmp_reg);
    pw_i16(&w, p->cmp_lhs_ram);
    pw_u8(&w, p->cmp_lhs_off);
    pw_i16(&w, p->cmp_rhs_ram);
    pw_val(&w, p->cmp_rhs_val);
    pw_i16(&w, p->and_ram);
    pw_u8(&w, p->and_mask);
    pw_i16(&w, p->bit_ram);
    pw_i16(&w, p->carry_ram);
    pw_u8(&w, p->carry_bit);
    pw_u8(&w, (uint8_t)p->idx_alias_val_reg);
    pw_u8(&w, (uint8_t)p->idx_alias_reg);
    pw_u16(&w, p->idx_alias_base);
    pw_u8(&w, p->idx_alias_zp ? 1u : 0u);
    pw_u8(&w, (uint8_t)p->idx_guard_reg);
    pw_u16(&w, p->idx_guard_base);
    pw_u8(&w, p->idx_guard_zp ? 1u : 0u);
    pw_val(&w, p->idx_guard_val);
    pw_u8(&w, (uint8_t)p->rom_val_reg);
    pw_u8(&w, (uint8_t)p->rom_idx_reg);
    pw_i16(&w, p->rom_idx_ram);
    pw_u8(&w, p->rom_idx_ram_off);
    pw_u8(&w, p->rom_is_izy ? 1u : 0u);
    pw_u8(&w, p->rom_zp);
    pw_u16(&w, p->rom_base);
    pw_u8(&w, p->rom_mask);
    pw_u8(&w, (uint8_t)p->rom_shift);
    pw_u8(&w, p->rom_add_off);
    pw_i16(&w, p->srom_val_ram);
    pw_i16(&w, p->srom_idx_ram);
    pw_u8(&w, p->srom_idx_ram_off);
    pw_u8(&w, p->srom_is_izy ? 1u : 0u);
    pw_u8(&w, p->srom_zp);
    pw_u16(&w, p->srom_base);
    pw_u8(&w, p->srom_mask);
    pw_u8(&w, (uint8_t)p->srom_shift);
    pw_u8(&w, p->srom_add_off);
    pw_u8(&w, p->has_c_split ? 1u : 0u);
    if (p->has_c_split) {
        pw_val(&w, p->c_split_0);
        pw_val(&w, p->c_split_1);
    }
    pw_u8(&w, (uint8_t)p->cmp_rhs_rom_idx_reg);
    pw_i16(&w, p->cmp_rhs_rom_idx_ram);
    pw_u16(&w, p->cmp_rhs_rom_base);

    pw_u8(&w, st->ptr16_n);
    for (int i = 0; i < st->ptr16_n; i++) {
        pw_u8(&w, st->ptr16[i].zp);
        pw_u8(&w, st->ptr16[i].count);
        for (int j = 0; j < st->ptr16[i].count; j++) pw_u16(&w, st->ptr16[i].addrs[j]);
    }
    if (st->rel_diff_n > 0 || st->rel_bud_n > 0) {
        pw_u8(&w, st->rel_diff_n);
        for (int i = 0; i < st->rel_diff_n; i++) {
            pw_u16(&w, st->rel_diff_a[i]);
            pw_u16(&w, st->rel_diff_b[i]);
            pw_val(&w, st->rel_diff[i]);
        }
        pw_u8(&w, st->rel_bud_n);
        for (int i = 0; i < st->rel_bud_n; i++) {
            pw_u16(&w, st->rel_bud_ctr[i]);
            pw_u16(&w, st->rel_bud_lo[i]);
            pw_u16(&w, st->rel_bud_hi[i]);
            pw_u8(&w, st->rel_bud_w1[i]);
            pw_u8(&w, st->rel_bud_w2[i]);
            pw_u8(&w, st->rel_bud_sum[i]);
        }
        pw_u8(&w, (uint8_t)p->izy_alias_reg);
        if (p->izy_alias_reg != -1) {
            pw_u8(&w, p->izy_alias_zp);
            pw_u16(&w, p->izy_alias_lo);
            pw_u16(&w, p->izy_alias_hi);
            pw_i16(&w, p->izy_alias_y_ram);
        }
        pw_i16(&w, p->izy_guard_zp);
        if (p->izy_guard_zp >= 0) {
            pw_u16(&w, p->izy_guard_lo);
            pw_u16(&w, p->izy_guard_hi);
            pw_i16(&w, p->izy_guard_y_ram);
            pw_u8(&w, p->izy_guard_y_live ? 1u : 0u);
            pw_val(&w, p->izy_guard_val);
        }
    }
    return w.err ? 0u : w.pos;
}

/* Validate all deserialized indices and flags (Finding 14). */
static inline bool cert_validate_reg_idx(int8_t r) {
    return r >= -1 && r <= 2;
}
static inline bool cert_validate_ram_idx(int16_t a) {
    return a >= -1 && a < 2048;
}
static inline bool cert_validate_meta_and_prov(const AbsState *st) {
    if (val_is_bot(st->a) || val_is_bot(st->x) || val_is_bot(st->y) || val_is_bot(st->s))
        return false;
    if ((uint8_t)(st->p_can0 | st->p_can1) != 0xFFu) return false;
    if ((st->p_can0 & FLAG_U) != 0 || (st->p_can1 & FLAG_B) != 0) return false;
    if (st->nmi_en < 1u || st->nmi_en > 3u) return false;
    if (st->nmi_disabled > 1u || st->vbl_cleared > 1u) return false;
    if (st->in_reset > 1u || st->nmi_inhibit > 1u || st->reset_nmi_ever > 1u) return false;
    if (st->port_strobe > 2u || st->start_mode > 1u) return false;
    if ((st->port_bit[0] > 8u && st->port_bit[0] != 255u) ||
        (st->port_bit[1] > 8u && st->port_bit[1] != 255u)) return false;
    if (st->ptr16_n != 0u) return false; /* Ptr16Slot is unused/disallowed (Finding 14) */
    const Provenance *p = &st->prov;
    for (int i = 0; i < 3; i++) {
        if (!cert_validate_ram_idx(p->reg_alias[i])) return false;
    }
    if (!cert_validate_reg_idx(p->nz_reg) || !cert_validate_ram_idx(p->nz_ram)) return false;
    if (!cert_validate_reg_idx(p->cmp_reg) || !cert_validate_ram_idx(p->cmp_lhs_ram) ||
        !cert_validate_ram_idx(p->cmp_rhs_ram)) return false;
    if (!cert_validate_ram_idx(p->and_ram) || !cert_validate_ram_idx(p->bit_ram) ||
        !cert_validate_ram_idx(p->carry_ram) || p->carry_bit > 7u) return false;
    if (!cert_validate_reg_idx(p->idx_alias_val_reg) || !cert_validate_reg_idx(p->idx_alias_reg) ||
        !cert_validate_reg_idx(p->idx_guard_reg)) return false;
    if (!cert_validate_reg_idx(p->rom_val_reg) || !cert_validate_reg_idx(p->rom_idx_reg) ||
        !cert_validate_ram_idx(p->rom_idx_ram) || p->rom_shift < -7 || p->rom_shift > 7) return false;
    if (!cert_validate_ram_idx(p->srom_val_ram) || !cert_validate_ram_idx(p->srom_idx_ram) ||
        p->srom_shift < -7 || p->srom_shift > 7) return false;
    if (!cert_validate_reg_idx(p->cmp_rhs_rom_idx_reg) ||
        !cert_validate_ram_idx(p->cmp_rhs_rom_idx_ram)) return false;
    if (!cert_validate_reg_idx(p->izy_alias_reg) ||
        !cert_validate_ram_idx(p->izy_alias_y_ram)) return false;
    if (p->izy_guard_zp < -1 || p->izy_guard_zp > 255 ||
        !cert_validate_ram_idx(p->izy_guard_y_ram)) return false;
    for (int i = 0; i < st->rel_diff_n; i++) {
        if (st->rel_diff_a[i] >= 2048u || st->rel_diff_b[i] >= 2048u || val_is_bot(st->rel_diff[i]))
            return false;
    }
    for (int i = 0; i < st->rel_bud_n; i++) {
        if (st->rel_bud_ctr[i] >= 2048u || st->rel_bud_lo[i] >= 2048u ||
            st->rel_bud_hi[i] >= 2048u || st->rel_bud_lo[i] > st->rel_bud_hi[i])
            return false;
    }
    return true;
}

static inline bool cert_validate_full_state(const AbsState *st) {
    if (!cert_validate_meta_and_prov(st)) return false;
    for (int i = 0; i < 2048; i++) {
        if (val_is_bot(st->ram[i])) return false;
    }
    return true;
}

static inline bool cert_unpack_meta(const uint8_t *in, uint32_t len, AbsState *st) {
    PackReader r = { in, 0, len, false };
    st->a = pr_val(&r);
    st->x = pr_val(&r);
    st->y = pr_val(&r);
    st->s = pr_val(&r);
    st->p_can0       = pr_u8(&r);
    st->p_can1       = pr_u8(&r);
    st->nmi_en       = pr_u8(&r);
    st->nmi_disabled = pr_u8(&r);
    st->vbl_cleared  = pr_u8(&r);
    uint8_t rst_byte = pr_u8(&r);
    if ((rst_byte & ~0x07u) != 0) return false;
    st->in_reset       = (uint8_t)(rst_byte & 1u);
    st->nmi_inhibit    = (uint8_t)((rst_byte >> 1) & 1u);
    st->reset_nmi_ever = (uint8_t)((rst_byte >> 2) & 1u);
    st->port_strobe  = pr_u8(&r);
    st->port_bit[0]  = pr_u8(&r);
    st->port_bit[1]  = pr_u8(&r);
    st->start_mode   = pr_u8(&r);
    st->ghost_tick   = pr_u16(&r);
    if (r.err) return false;

    Provenance *p = &st->prov;
    prov_clear(p);
    for (int ri = 0; ri < 3; ri++) {
        p->reg_alias[ri] = pr_i16(&r);
        p->reg_alias_off[ri] = pr_u8(&r);
    }
    p->nz_reg           = (int8_t)pr_u8(&r);
    p->nz_ram           = pr_i16(&r);
    p->cmp_reg          = (int8_t)pr_u8(&r);
    p->cmp_lhs_ram      = pr_i16(&r);
    p->cmp_lhs_off      = pr_u8(&r);
    p->cmp_rhs_ram      = pr_i16(&r);
    p->cmp_rhs_val      = pr_val(&r);
    p->and_ram          = pr_i16(&r);
    p->and_mask         = pr_u8(&r);
    p->bit_ram          = pr_i16(&r);
    p->carry_ram        = pr_i16(&r);
    p->carry_bit        = pr_u8(&r);
    p->idx_alias_val_reg = (int8_t)pr_u8(&r);
    p->idx_alias_reg    = (int8_t)pr_u8(&r);
    p->idx_alias_base   = pr_u16(&r);
    p->idx_alias_zp     = (pr_u8(&r) != 0);
    p->idx_guard_reg    = (int8_t)pr_u8(&r);
    p->idx_guard_base   = pr_u16(&r);
    p->idx_guard_zp     = (pr_u8(&r) != 0);
    p->idx_guard_val    = pr_val(&r);
    p->rom_val_reg      = (int8_t)pr_u8(&r);
    p->rom_idx_reg      = (int8_t)pr_u8(&r);
    p->rom_idx_ram      = pr_i16(&r);
    p->rom_idx_ram_off  = pr_u8(&r);
    p->rom_is_izy       = (pr_u8(&r) != 0);
    p->rom_zp           = pr_u8(&r);
    p->rom_base         = pr_u16(&r);
    p->rom_mask         = pr_u8(&r);
    p->rom_shift        = (int8_t)pr_u8(&r);
    p->rom_add_off      = pr_u8(&r);
    p->srom_val_ram     = pr_i16(&r);
    p->srom_idx_ram     = pr_i16(&r);
    p->srom_idx_ram_off = pr_u8(&r);
    p->srom_is_izy      = (pr_u8(&r) != 0);
    p->srom_zp          = pr_u8(&r);
    p->srom_base        = pr_u16(&r);
    p->srom_mask        = pr_u8(&r);
    p->srom_shift       = (int8_t)pr_u8(&r);
    p->srom_add_off     = pr_u8(&r);
    p->has_c_split      = (pr_u8(&r) != 0);
    if (p->has_c_split) {
        p->c_split_0 = pr_val(&r);
        p->c_split_1 = pr_val(&r);
    }
    p->cmp_rhs_rom_idx_reg = (int8_t)pr_u8(&r);
    p->cmp_rhs_rom_idx_ram = pr_i16(&r);
    p->cmp_rhs_rom_base    = pr_u16(&r);

    st->ptr16_n = pr_u8(&r);
    if (r.err || st->ptr16_n > MAX_PTR16_SLOTS) return false;
    for (int i = 0; i < st->ptr16_n; i++) {
        st->ptr16[i].zp = pr_u8(&r);
        st->ptr16[i].count = pr_u8(&r);
        if (r.err || st->ptr16[i].count > MAX_PTR16_VALS) return false;
        for (int j = 0; j < st->ptr16[i].count; j++) st->ptr16[i].addrs[j] = pr_u16(&r);
    }
    st->rel_diff_n = 0;
    st->rel_bud_n = 0;
    if (!r.err && r.pos < r.len) {
        st->rel_diff_n = pr_u8(&r);
        if (r.err || st->rel_diff_n > MAX_REL_DIFF) return false;
        for (int i = 0; i < st->rel_diff_n; i++) {
            st->rel_diff_a[i] = pr_u16(&r) & 0x07FFu;
            st->rel_diff_b[i] = pr_u16(&r) & 0x07FFu;
            st->rel_diff[i] = pr_val(&r);
        }
        st->rel_bud_n = pr_u8(&r);
        if (r.err || st->rel_bud_n > MAX_REL_BUDGET) return false;
        for (int i = 0; i < st->rel_bud_n; i++) {
            st->rel_bud_ctr[i] = pr_u16(&r) & 0x07FFu;
            st->rel_bud_lo[i]  = pr_u16(&r) & 0x07FFu;
            st->rel_bud_hi[i]  = pr_u16(&r) & 0x07FFu;
            st->rel_bud_w1[i]  = pr_u8(&r);
            st->rel_bud_w2[i]  = pr_u8(&r);
            st->rel_bud_sum[i] = pr_u8(&r);
        }
        p->izy_alias_reg = (int8_t)pr_u8(&r);
        if (p->izy_alias_reg != -1) {
            p->izy_alias_zp = pr_u8(&r);
            p->izy_alias_lo = pr_u16(&r);
            p->izy_alias_hi = pr_u16(&r);
            p->izy_alias_y_ram = pr_i16(&r);
        }
        p->izy_guard_zp = pr_i16(&r);
        if (p->izy_guard_zp >= 0) {
            p->izy_guard_lo = pr_u16(&r);
            p->izy_guard_hi = pr_u16(&r);
            p->izy_guard_y_ram = pr_i16(&r);
            p->izy_guard_y_live = (pr_u8(&r) != 0);
            p->izy_guard_val = pr_val(&r);
        }
    }
    return !r.err && r.pos == r.len && cert_validate_meta_and_prov(st);
}

static inline uint32_t cert_pack_state(uint8_t *out, uint32_t cap, const AbsState *st) {
    PackWriter w = { out, 0, cap, false };
    pw_val(&w, st->a);
    pw_val(&w, st->x);
    pw_val(&w, st->y);
    pw_val(&w, st->s);
    pw_u8(&w, st->p_can0);
    pw_u8(&w, st->p_can1);
    pw_u8(&w, st->nmi_en);
    pw_u8(&w, st->nmi_disabled);
    pw_u8(&w, st->vbl_cleared);
    pw_u8(&w, (uint8_t)((st->in_reset & 1u) | ((st->nmi_inhibit & 1u) << 1) | ((st->reset_nmi_ever & 1u) << 2)));
    pw_u8(&w, st->port_strobe);
    pw_u8(&w, st->port_bit[0]);
    pw_u8(&w, st->port_bit[1]);
    pw_u8(&w, st->start_mode);
    pw_u16(&w, st->ghost_tick);

    /* RLE-compressed RAM encoding (tags 5 = run of identical singletons, 6 = run of top) */
    int a = 0;
    while (a < 2048) {
        Val v = st->ram[a];
        int c = val_count(v);
        if (c == 1) {
            uint8_t b = val_min(v);
            int run = 1;
            while (a + run < 2048 && run < 256 && val_eq(st->ram[a + run], v)) run++;
            if (run >= 2) {
                pw_u8(&w, 5);
                pw_u8(&w, b);
                pw_u8(&w, (uint8_t)(run - 1));
                a += run;
                continue;
            }
        } else if (c == 256) {
            int run = 1;
            while (a + run < 2048 && run < 256 && val_eq(st->ram[a + run], v)) run++;
            if (run >= 3) {
                pw_u8(&w, 6);
                pw_u8(&w, (uint8_t)(run - 1));
                a += run;
                continue;
            }
        }
        pw_val(&w, v);
        a++;
    }

    const Provenance *p = &st->prov;
    for (int r = 0; r < 3; r++) { pw_i16(&w, p->reg_alias[r]); pw_u8(&w, p->reg_alias_off[r]); }
    pw_u8(&w, (uint8_t)p->nz_reg);
    pw_i16(&w, p->nz_ram);
    pw_u8(&w, (uint8_t)p->cmp_reg);
    pw_i16(&w, p->cmp_lhs_ram);
    pw_u8(&w, p->cmp_lhs_off);
    pw_i16(&w, p->cmp_rhs_ram);
    pw_val(&w, p->cmp_rhs_val);
    pw_i16(&w, p->and_ram);
    pw_u8(&w, p->and_mask);
    pw_i16(&w, p->bit_ram);
    pw_i16(&w, p->carry_ram);
    pw_u8(&w, p->carry_bit);
    pw_u8(&w, (uint8_t)p->idx_alias_val_reg);
    pw_u8(&w, (uint8_t)p->idx_alias_reg);
    pw_u16(&w, p->idx_alias_base);
    pw_u8(&w, p->idx_alias_zp ? 1u : 0u);
    pw_u8(&w, (uint8_t)p->idx_guard_reg);
    pw_u16(&w, p->idx_guard_base);
    pw_u8(&w, p->idx_guard_zp ? 1u : 0u);
    pw_val(&w, p->idx_guard_val);
    pw_u8(&w, (uint8_t)p->rom_val_reg);
    pw_u8(&w, (uint8_t)p->rom_idx_reg);
    pw_i16(&w, p->rom_idx_ram);
    pw_u8(&w, p->rom_idx_ram_off);
    pw_u8(&w, p->rom_is_izy ? 1u : 0u);
    pw_u8(&w, p->rom_zp);
    pw_u16(&w, p->rom_base);
    pw_u8(&w, p->rom_mask);
    pw_u8(&w, (uint8_t)p->rom_shift);
    pw_u8(&w, p->rom_add_off);
    pw_i16(&w, p->srom_val_ram);
    pw_i16(&w, p->srom_idx_ram);
    pw_u8(&w, p->srom_idx_ram_off);
    pw_u8(&w, p->srom_is_izy ? 1u : 0u);
    pw_u8(&w, p->srom_zp);
    pw_u16(&w, p->srom_base);
    pw_u8(&w, p->srom_mask);
    pw_u8(&w, (uint8_t)p->srom_shift);
    pw_u8(&w, p->srom_add_off);
    pw_u8(&w, p->has_c_split ? 1u : 0u);
    if (p->has_c_split) {
        pw_val(&w, p->c_split_0);
        pw_val(&w, p->c_split_1);
    }
    pw_u8(&w, (uint8_t)p->cmp_rhs_rom_idx_reg);
    pw_i16(&w, p->cmp_rhs_rom_idx_ram);
    pw_u16(&w, p->cmp_rhs_rom_base);

    pw_u8(&w, st->ptr16_n);
    for (int i = 0; i < st->ptr16_n; i++) {
        pw_u8(&w, st->ptr16[i].zp);
        pw_u8(&w, st->ptr16[i].count);
        for (int j = 0; j < st->ptr16[i].count; j++) pw_u16(&w, st->ptr16[i].addrs[j]);
    }
    if (st->rel_diff_n > 0 || st->rel_bud_n > 0) {
        pw_u8(&w, st->rel_diff_n);
        for (int i = 0; i < st->rel_diff_n; i++) {
            pw_u16(&w, st->rel_diff_a[i]);
            pw_u16(&w, st->rel_diff_b[i]);
            pw_val(&w, st->rel_diff[i]);
        }
        pw_u8(&w, st->rel_bud_n);
        for (int i = 0; i < st->rel_bud_n; i++) {
            pw_u16(&w, st->rel_bud_ctr[i]);
            pw_u16(&w, st->rel_bud_lo[i]);
            pw_u16(&w, st->rel_bud_hi[i]);
            pw_u8(&w, st->rel_bud_w1[i]);
            pw_u8(&w, st->rel_bud_w2[i]);
            pw_u8(&w, st->rel_bud_sum[i]);
        }
        pw_u8(&w, (uint8_t)p->izy_alias_reg);
        if (p->izy_alias_reg != -1) {
            pw_u8(&w, p->izy_alias_zp);
            pw_u16(&w, p->izy_alias_lo);
            pw_u16(&w, p->izy_alias_hi);
            pw_i16(&w, p->izy_alias_y_ram);
        }
        pw_i16(&w, p->izy_guard_zp);
        if (p->izy_guard_zp >= 0) {
            pw_u16(&w, p->izy_guard_lo);
            pw_u16(&w, p->izy_guard_hi);
            pw_i16(&w, p->izy_guard_y_ram);
            pw_u8(&w, p->izy_guard_y_live ? 1u : 0u);
            pw_val(&w, p->izy_guard_val);
        }
    }
    return w.err ? 0u : w.pos;
}

static inline bool cert_unpack_state(const uint8_t *in, uint32_t len, AbsState *st) {
    PackReader r = { in, 0, len, false };
    abs_init_bot(st);
    st->a = pr_val(&r);
    st->x = pr_val(&r);
    st->y = pr_val(&r);
    st->s = pr_val(&r);
    st->p_can0       = pr_u8(&r);
    st->p_can1       = pr_u8(&r);
    st->nmi_en       = pr_u8(&r);
    st->nmi_disabled = pr_u8(&r);
    st->vbl_cleared  = pr_u8(&r);
    uint8_t rst_byte = pr_u8(&r);
    if ((rst_byte & ~0x07u) != 0) return false;
    st->in_reset       = (uint8_t)(rst_byte & 1u);
    st->nmi_inhibit    = (uint8_t)((rst_byte >> 1) & 1u);
    st->reset_nmi_ever = (uint8_t)((rst_byte >> 2) & 1u);
    st->port_strobe  = pr_u8(&r);
    st->port_bit[0]  = pr_u8(&r);
    st->port_bit[1]  = pr_u8(&r);
    st->start_mode   = pr_u8(&r);
    st->ghost_tick   = pr_u16(&r);
    if (r.err) return false;

    int a = 0;
    while (a < 2048) {
        if (r.pos >= r.len) return false;
        uint8_t tag = r.p[r.pos];
        if (tag == 5) {
            r.pos++;
            uint8_t b = pr_u8(&r);
            int run = (int)pr_u8(&r) + 1;
            if (r.err || a + run > 2048) return false;
            Val vc = val_const(b);
            for (int k = 0; k < run; k++) st->ram[a + k] = vc;
            a += run;
        } else if (tag == 6) {
            r.pos++;
            int run = (int)pr_u8(&r) + 1;
            if (r.err || a + run > 2048) return false;
            Val vt = val_top();
            for (int k = 0; k < run; k++) st->ram[a + k] = vt;
            a += run;
        } else {
            st->ram[a++] = pr_val(&r);
            if (r.err) return false;
        }
    }

    Provenance *p = &st->prov;
    prov_clear(p);
    for (int ri = 0; ri < 3; ri++) {
        p->reg_alias[ri] = pr_i16(&r);
        p->reg_alias_off[ri] = pr_u8(&r);
    }
    p->nz_reg           = (int8_t)pr_u8(&r);
    p->nz_ram           = pr_i16(&r);
    p->cmp_reg          = (int8_t)pr_u8(&r);
    p->cmp_lhs_ram      = pr_i16(&r);
    p->cmp_lhs_off      = pr_u8(&r);
    p->cmp_rhs_ram      = pr_i16(&r);
    p->cmp_rhs_val      = pr_val(&r);
    p->and_ram          = pr_i16(&r);
    p->and_mask         = pr_u8(&r);
    p->bit_ram          = pr_i16(&r);
    p->carry_ram        = pr_i16(&r);
    p->carry_bit        = pr_u8(&r);
    p->idx_alias_val_reg = (int8_t)pr_u8(&r);
    p->idx_alias_reg    = (int8_t)pr_u8(&r);
    p->idx_alias_base   = pr_u16(&r);
    p->idx_alias_zp     = (pr_u8(&r) != 0);
    p->idx_guard_reg    = (int8_t)pr_u8(&r);
    p->idx_guard_base   = pr_u16(&r);
    p->idx_guard_zp     = (pr_u8(&r) != 0);
    p->idx_guard_val    = pr_val(&r);
    p->rom_val_reg      = (int8_t)pr_u8(&r);
    p->rom_idx_reg      = (int8_t)pr_u8(&r);
    p->rom_idx_ram      = pr_i16(&r);
    p->rom_idx_ram_off  = pr_u8(&r);
    p->rom_is_izy       = (pr_u8(&r) != 0);
    p->rom_zp           = pr_u8(&r);
    p->rom_base         = pr_u16(&r);
    p->rom_mask         = pr_u8(&r);
    p->rom_shift        = (int8_t)pr_u8(&r);
    p->rom_add_off      = pr_u8(&r);
    p->srom_val_ram     = pr_i16(&r);
    p->srom_idx_ram     = pr_i16(&r);
    p->srom_idx_ram_off = pr_u8(&r);
    p->srom_is_izy      = (pr_u8(&r) != 0);
    p->srom_zp          = pr_u8(&r);
    p->srom_base        = pr_u16(&r);
    p->srom_mask        = pr_u8(&r);
    p->srom_shift       = (int8_t)pr_u8(&r);
    p->srom_add_off     = pr_u8(&r);
    p->has_c_split      = (pr_u8(&r) != 0);
    if (p->has_c_split) {
        p->c_split_0 = pr_val(&r);
        p->c_split_1 = pr_val(&r);
    }
    p->cmp_rhs_rom_idx_reg = (int8_t)pr_u8(&r);
    p->cmp_rhs_rom_idx_ram = pr_i16(&r);
    p->cmp_rhs_rom_base    = pr_u16(&r);

    st->ptr16_n = pr_u8(&r);
    if (r.err || st->ptr16_n > MAX_PTR16_SLOTS) return false;
    for (int i = 0; i < st->ptr16_n; i++) {
        st->ptr16[i].zp = pr_u8(&r);
        st->ptr16[i].count = pr_u8(&r);
        if (r.err || st->ptr16[i].count > MAX_PTR16_VALS) return false;
        for (int j = 0; j < st->ptr16[i].count; j++) st->ptr16[i].addrs[j] = pr_u16(&r);
    }
    st->rel_diff_n = 0;
    st->rel_bud_n = 0;
    if (!r.err && r.pos < r.len) {
        st->rel_diff_n = pr_u8(&r);
        if (r.err || st->rel_diff_n > MAX_REL_DIFF) return false;
        for (int i = 0; i < st->rel_diff_n; i++) {
            st->rel_diff_a[i] = pr_u16(&r) & 0x07FFu;
            st->rel_diff_b[i] = pr_u16(&r) & 0x07FFu;
            st->rel_diff[i] = pr_val(&r);
        }
        st->rel_bud_n = pr_u8(&r);
        if (r.err || st->rel_bud_n > MAX_REL_BUDGET) return false;
        for (int i = 0; i < st->rel_bud_n; i++) {
            st->rel_bud_ctr[i] = pr_u16(&r) & 0x07FFu;
            st->rel_bud_lo[i]  = pr_u16(&r) & 0x07FFu;
            st->rel_bud_hi[i]  = pr_u16(&r) & 0x07FFu;
            st->rel_bud_w1[i]  = pr_u8(&r);
            st->rel_bud_w2[i]  = pr_u8(&r);
            st->rel_bud_sum[i] = pr_u8(&r);
        }
        p->izy_alias_reg = (int8_t)pr_u8(&r);
        if (p->izy_alias_reg != -1) {
            p->izy_alias_zp = pr_u8(&r);
            p->izy_alias_lo = pr_u16(&r);
            p->izy_alias_hi = pr_u16(&r);
            p->izy_alias_y_ram = pr_i16(&r);
        }
        p->izy_guard_zp = pr_i16(&r);
        if (p->izy_guard_zp >= 0) {
            p->izy_guard_lo = pr_u16(&r);
            p->izy_guard_hi = pr_u16(&r);
            p->izy_guard_y_ram = pr_i16(&r);
            p->izy_guard_y_live = (pr_u8(&r) != 0);
            p->izy_guard_val = pr_val(&r);
        }
    }
    return !r.err && r.pos == r.len && cert_validate_full_state(st);
}

static inline bool cert_write_state(FILE *f, const AbsState *st) {
    uint8_t buf[CERT_PACK_MAX];
    uint32_t n = cert_pack_state(buf, CERT_PACK_MAX, st);
    if (n == 0u) return false;
    return cert_w_u32(f, n) && fwrite(buf, 1, n, f) == n;
}

static inline bool cert_read_state_digest(FILE *f, AbsState *st, char out_hex[65]) {
    uint32_t n = 0;
    if (!cert_r_u32(f, &n) || n == 0u || n > CERT_PACK_MAX) return false;
    uint8_t buf[CERT_PACK_MAX];
    if (fread(buf, 1, n, f) != n) return false;
    if (out_hex) cert_sha256_hex(buf, n, out_hex);
    return cert_unpack_state(buf, n, st);
}

static inline bool cert_read_state(FILE *f, AbsState *st) {
    return cert_read_state_digest(f, st, NULL);
}

static inline bool cert_skip_state(FILE *f) {
    uint32_t n = 0;
    if (!cert_r_u32(f, &n) || n == 0u || n > CERT_PACK_MAX) return false;
    return fseek(f, (long)n, SEEK_CUR) == 0;
}

static inline bool cert_read_abs_file(const char *path, uint16_t *idle_pc_out, AbsState *st) {
    FILE *f = fopen(path, "rb");
    if (!f) return false;
    uint8_t magic[8];
    uint16_t ipc = 0, mlen = 0;
    if (fread(magic, 1, 8, f) != 8 || memcmp(magic, "VSAABS01", 8) != 0 ||
        !cert_r_u16(f, &ipc) || !cert_r_u16(f, &mlen) || mlen == 0u || mlen > CERT_META_PACK_MAX) {
        fclose(f); return false;
    }
    uint8_t mbuf[CERT_META_PACK_MAX];
    if (fread(mbuf, 1, mlen, f) != mlen || !cert_unpack_meta(mbuf, mlen, st)) {
        fclose(f); return false;
    }
    for (uint32_t c = 0; c < CERT_RAM_CHUNKS; c++) {
        uint16_t clen = 0;
        uint8_t cbuf[CERT_CHUNK_PACK_MAX];
        if (!cert_r_u16(f, &clen) || clen == 0u || clen > CERT_CHUNK_PACK_MAX ||
            fread(cbuf, 1, clen, f) != clen ||
            !cert_unpack_chunk(cbuf, clen, &st->ram[c * CERT_CHUNK_BYTES])) {
            fclose(f); return false;
        }
    }
    fclose(f);
    if (idle_pc_out) *idle_pc_out = ipc;
    return true;
}

#endif /* LIFT_VSA_CERT_H */
