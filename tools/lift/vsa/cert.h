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
static const uint8_t CERT_MAGIC[CERT_MAGIC_LEN] = { 'R','A','T','V','S','A','0','1' };

#define CERT_MAX_SPLITS  16
#define CERT_MAX_TARGETS 1024
#define CERT_MAX_SCOPE   8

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

typedef enum {
    CERT_INIT_POWER_ON = 0,
    CERT_INIT_IDLE_RAM = 1
} CertInitKind;

typedef enum {
    CERT_TERM_INSTR       = 0, /* normal abs_step_instr (branch/JMP/JSR/RTS/RTI/yield) */
    CERT_TERM_JUMP_ENGINE = 1, /* JSR JumpEngine (re-verified by checker from ROM) */
    CERT_TERM_YIELD       = 2  /* direct yield to leader at current pc (no instruction) */
} CertTermKind;

typedef struct {
    uint64_t rom_hash;
    uint16_t idle_pc;
    uint8_t  init_kind;
    uint8_t  n_scope;
    uint32_t n_nodes;
    uint32_t init_node_id;
    uint32_t n_idle_edges;
    uint32_t n_body_edges;
    CertScopeClause scope[CERT_MAX_SCOPE];
} CertHeader;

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

static inline bool cert_write_state(FILE *f, const AbsState *st) {
    if (!cert_write_val(f, st->a)) return false;
    if (!cert_write_val(f, st->x)) return false;
    if (!cert_write_val(f, st->y)) return false;
    if (!cert_write_val(f, st->s)) return false;
    uint8_t meta[6] = {
        st->p_can0, st->p_can1, st->nmi_en,
        st->nmi_disabled, st->vbl_cleared, st->in_reset
    };
    if (fwrite(meta, 1, 6, f) != 6) return false;
    for (int a = 0; a < 2048; a++) {
        if (!cert_write_val(f, st->ram[a])) return false;
    }
    if (!cert_write_prov(f, &st->prov)) return false;
    if (!cert_w_u8(f, st->ptr16_n)) return false;
    for (int i = 0; i < st->ptr16_n; i++) {
        if (!cert_w_u8(f, st->ptr16[i].zp)) return false;
        if (!cert_w_u8(f, st->ptr16[i].count)) return false;
        for (int j = 0; j < st->ptr16[i].count; j++) {
            if (!cert_w_u16(f, st->ptr16[i].addrs[j])) return false;
        }
    }
    return true;
}

static inline bool cert_read_state(FILE *f, AbsState *st) {
    abs_init_bot(st);
    if (!cert_read_val(f, &st->a)) return false;
    if (!cert_read_val(f, &st->x)) return false;
    if (!cert_read_val(f, &st->y)) return false;
    if (!cert_read_val(f, &st->s)) return false;
    uint8_t meta[6];
    if (fread(meta, 1, 6, f) != 6) return false;
    st->p_can0       = meta[0];
    st->p_can1       = meta[1];
    st->nmi_en       = meta[2];
    st->nmi_disabled = meta[3];
    st->vbl_cleared  = meta[4];
    st->in_reset     = meta[5];
    for (int a = 0; a < 2048; a++) {
        if (!cert_read_val(f, &st->ram[a])) return false;
    }
    if (!cert_read_prov(f, &st->prov)) return false;
    if (!cert_r_u8(f, &st->ptr16_n) || st->ptr16_n > MAX_PTR16_SLOTS) return false;
    for (int i = 0; i < st->ptr16_n; i++) {
        if (!cert_r_u8(f, &st->ptr16[i].zp)) return false;
        if (!cert_r_u8(f, &st->ptr16[i].count) || st->ptr16[i].count > MAX_PTR16_VALS) return false;
        for (int j = 0; j < st->ptr16[i].count; j++) {
            if (!cert_r_u16(f, &st->ptr16[i].addrs[j])) return false;
        }
    }
    return true;
}

#endif /* LIFT_VSA_CERT_H */
