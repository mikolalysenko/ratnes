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
    CERT_INIT_IDLE_RAM = 1
} CertInitKind;

typedef enum {
    CERT_TERM_INSTR       = 0, /* normal abs_step_instr (branch/JMP/JSR/RTS/RTI/yield) */
    CERT_TERM_JUMP_ENGINE = 1, /* JSR JumpEngine (re-verified by checker from ROM) */
    CERT_TERM_YIELD       = 2  /* direct yield to leader at current pc (no instruction) */
} CertTermKind;

#define CERT_HDR_FLAG_REL 0x01u /* reserved bit 0: header includes RelDiff/RelBudget config */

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
    pw_u8(&w, st->in_reset);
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
    st->in_reset     = pr_u8(&r);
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
    return !r.err && r.pos == r.len;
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
    pw_u8(&w, st->in_reset);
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
    st->in_reset     = pr_u8(&r);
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
    return !r.err && r.pos == r.len;
}

static inline bool cert_write_state(FILE *f, const AbsState *st) {
    uint8_t buf[CERT_PACK_MAX];
    uint32_t n = cert_pack_state(buf, CERT_PACK_MAX, st);
    if (n == 0u) return false;
    return cert_w_u32(f, n) && fwrite(buf, 1, n, f) == n;
}

static inline bool cert_read_state(FILE *f, AbsState *st) {
    uint32_t n = 0;
    if (!cert_r_u32(f, &n) || n == 0u || n > CERT_PACK_MAX) return false;
    uint8_t buf[CERT_PACK_MAX];
    if (fread(buf, 1, n, f) != n) return false;
    return cert_unpack_state(buf, n, st);
}

static inline bool cert_skip_state(FILE *f) {
    uint32_t n = 0;
    if (!cert_r_u32(f, &n) || n == 0u || n > CERT_PACK_MAX) return false;
    return fseek(f, (long)n, SEEK_CUR) == 0;
}

#endif /* LIFT_VSA_CERT_H */
