/*
 * Standalone sound certificate checker for VSA invariants of NROM images
 * under machine L (docs/optimality.md).
 *
 * Shares NO fixpoint, worklist, call-string, or partitioning code with vsa.c.
 * Re-validates every node and transition in one linear pass of abstract
 * transfer functions and inclusion checks (abs_subset), and can also test
 * concrete RAM snapshots / traces against the certified idle-loop invariant I.
 */

#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include <time.h>
#include "cpu6502.h"
#include "rom.h"
#include "domain.h"
#include "abs_step.h"
#include "cert.h"

#define CHK_BLOB_CHUNK_SZ (16u * 1024u * 1024u)
#define CHK_CACHE_SZ      1024u

typedef struct {
    uint32_t page;
    uint32_t off;
    uint16_t len;
    uint16_t pad;
} ChunkBlobRef;

typedef struct {
    uint16_t pc;
    uint8_t  is_idle;
    uint8_t  flags;
    uint16_t ghost_tick;
    uint16_t meta_len;
    uint32_t meta_page;
    uint32_t meta_off;
    uint32_t ram_cid[CERT_RAM_CHUNKS];
} CertNode;

typedef struct {
    CertNode     *nodes;
    uint32_t      n_nodes;
    ChunkBlobRef *ram_chunks;
    uint32_t      n_ram_chunks;
    uint8_t     **pages;
    uint32_t      n_pages;
    uint32_t      cap_pages;
    uint32_t      cur_used;
    AbsState     *cache;
    uint32_t      cache_id[CHK_CACHE_SZ];
} CertStore;

static void chk_store_init(CertStore *cs, uint32_t n_nodes, uint32_t n_ram_chunks) {
    memset(cs, 0, sizeof(*cs));
    cs->n_nodes = n_nodes;
    cs->n_ram_chunks = n_ram_chunks;
    cs->nodes = (CertNode *)calloc(n_nodes, sizeof(CertNode));
    cs->ram_chunks = (ChunkBlobRef *)calloc(n_ram_chunks ? n_ram_chunks : 1u, sizeof(ChunkBlobRef));
    cs->cache = (AbsState *)malloc(CHK_CACHE_SZ * sizeof(AbsState));
    for (uint32_t i = 0; i < CHK_CACHE_SZ; i++) cs->cache_id[i] = UINT32_MAX;
}

static void chk_store_free(CertStore *cs) {
    for (uint32_t i = 0; i < cs->n_pages; i++) free(cs->pages[i]);
    free(cs->pages);
    free(cs->ram_chunks);
    free(cs->nodes);
    free(cs->cache);
    memset(cs, 0, sizeof(*cs));
}

static bool chk_store_alloc_read(CertStore *cs, uint32_t len, FILE *f,
                                 uint32_t *page_out, uint32_t *off_out) {
    if (cs->n_pages == 0 || cs->cur_used + len > CHK_BLOB_CHUNK_SZ) {
        if (cs->n_pages == cs->cap_pages) {
            cs->cap_pages = cs->cap_pages ? cs->cap_pages * 2u : 64u;
            cs->pages = (uint8_t **)realloc(cs->pages, cs->cap_pages * sizeof(uint8_t *));
        }
        cs->pages[cs->n_pages] = (uint8_t *)malloc(CHK_BLOB_CHUNK_SZ);
        if (!cs->pages[cs->n_pages]) return false;
        cs->n_pages++;
        cs->cur_used = 0u;
    }
    uint32_t pi = cs->n_pages - 1u;
    uint32_t off = cs->cur_used;
    if (fread(cs->pages[pi] + off, 1, len, f) != len) return false;
    cs->cur_used += len;
    *page_out = pi;
    *off_out = off;
    return true;
}

static bool chk_store_read_ram_chunk(CertStore *cs, uint32_t cid, FILE *f) {
    uint16_t len = 0;
    if (!cert_r_u16(f, &len) || len == 0u || len > CERT_CHUNK_PACK_MAX) return false;
    uint32_t page = 0, off = 0;
    if (!chk_store_alloc_read(cs, len, f, &page, &off)) return false;
    Val tmp[CERT_CHUNK_BYTES];
    if (!cert_unpack_chunk(cs->pages[page] + off, len, tmp)) return false;
    cs->ram_chunks[cid].page = page;
    cs->ram_chunks[cid].off  = off;
    cs->ram_chunks[cid].len  = len;
    return true;
}

static bool chk_store_read_node_blob(CertStore *cs, uint32_t id, FILE *f) {
    for (uint32_t c = 0; c < CERT_RAM_CHUNKS; c++) {
        uint32_t cid = 0;
        if (!cert_r_u32(f, &cid) || cid >= cs->n_ram_chunks) return false;
        cs->nodes[id].ram_cid[c] = cid;
    }
    uint16_t mlen = 0;
    if (!cert_r_u16(f, &mlen) || mlen == 0u || mlen > CERT_META_PACK_MAX) return false;
    uint32_t page = 0, off = 0;
    if (!chk_store_alloc_read(cs, mlen, f, &page, &off)) return false;
    cs->nodes[id].meta_page = page;
    cs->nodes[id].meta_off  = off;
    cs->nodes[id].meta_len  = mlen;
    return true;
}

static const AbsState *chk_get_state(CertStore *cs, uint32_t id) {
    uint32_t slot = id & (CHK_CACHE_SZ - 1u);
    if (cs->cache_id[slot] == id) return &cs->cache[slot];
    const CertNode *nd = &cs->nodes[id];
    AbsState *dst = &cs->cache[slot];
    if (!cert_unpack_meta(cs->pages[nd->meta_page] + nd->meta_off, nd->meta_len, dst)) {
        return NULL;
    }
    for (uint32_t c = 0; c < CERT_RAM_CHUNKS; c++) {
        const ChunkBlobRef *cr = &cs->ram_chunks[nd->ram_cid[c]];
        if (!cert_unpack_chunk(cs->pages[cr->page] + cr->off, cr->len,
                               &dst->ram[c * CERT_CHUNK_BYTES])) {
            return NULL;
        }
    }
    cs->cache_id[slot] = id;
    return dst;
}

static inline bool diag_has_error(const StepDiag *d) {
    return d->illegal_op || d->out_of_rom || d->side_cond_fail ||
           d->stack_corrupt || d->unbounded_write || d->unbounded_rts ||
           d->indirect_jmp;
}

/* Callback context for straight-line replay */
typedef struct {
    bool     got_one;
    bool     got_multi;
    uint16_t next_pc;
} SingleCtx;

static void single_cb(uint16_t next_pc, const AbsState *st, void *vctx) {
    SingleCtx *sc = (SingleCtx *)vctx;
    (void)st;
    if (sc->got_one) sc->got_multi = true;
    sc->got_one = true;
    sc->next_pc = next_pc;
}

/* Callback context for terminal transition inclusion check */
typedef struct {
    CertStore      *store;
    uint16_t        idle_pc;
    uint16_t        from_pc;
    OpKind          op;
    bool            is_je;
    bool            is_yield;
    uint8_t         n_splits;
    uint16_t        split_addrs[CERT_MAX_SPLITS];
    uint16_t        n_targets;
    uint32_t        target_ids[CERT_MAX_TARGETS];
    bool            ok;
    char            err[256];
    uint64_t        inclusions_checked;
} VerifyCtx;

static bool check_covered_by_targets(VerifyCtx *vc, uint16_t next_pc,
                                     const AbsState *st, bool expect_idle) {
    vc->inclusions_checked++;
    for (uint16_t i = 0; i < vc->n_targets; i++) {
        uint32_t tid = vc->target_ids[i];
        if (tid >= vc->store->n_nodes) continue;
        const CertNode *tn = &vc->store->nodes[tid];
        if (tn->pc == next_pc && tn->is_idle == (expect_idle ? 1u : 0u)) {
            const AbsState *ts = chk_get_state(vc->store, tid);
            if (ts && abs_subset(st, ts)) return true;
        }
    }
    return false;
}

static void split_and_verify_rec(VerifyCtx *vc, uint16_t next_pc,
                                 AbsState *st, int idx, bool expect_idle) {
    if (!vc->ok) return;
    if (idx == (int)vc->n_splits) {
        if (!check_covered_by_targets(vc, next_pc, st, expect_idle)) {
            vc->ok = false;
            snprintf(vc->err, sizeof(vc->err),
                     "post-state at pc=$%04X (idle=%d) not covered by any declared target",
                     next_pc, expect_idle ? 1 : 0);
        }
        return;
    }
    uint16_t raw = vc->split_addrs[idx];
    uint16_t addr = raw & 0x07FFu;
    bool is_pred = (raw & CERT_SPLIT_PRED_BIT) != 0;
    uint8_t mod_bits = (uint8_t)((raw & CERT_SPLIT_MOD_MASK) >> CERT_SPLIT_MOD_SHIFT);
    Val saved = st->ram[addr];
    int cnt = val_count(saved);
    if (cnt == 0) return;
    if (mod_bits >= 1u && mod_bits <= 4u) {
        int n_rem = 1 << mod_bits;
        for (int rem = 0; rem < n_rem && vc->ok; rem++) {
            Val piece = val_meet(saved, cert_mod_mask_val(mod_bits, (uint8_t)rem));
            if (val_is_bot(piece)) continue;
            st->ram[addr] = piece;
            Val saved_r[3];
            bool ref_r[3] = { false, false, false };
            for (int r = 0; r < 3; r++) {
                if (st->prov.reg_alias[r] == (int16_t)addr) {
                    Val *rp = abs_reg_ptr(st, r);
                    saved_r[r] = *rp;
                    *rp = val_meet(*rp, val_rotl(st->ram[addr], st->prov.reg_alias_off[r]));
                    ref_r[r] = true;
                }
            }
            if (!abs_is_bot(st)) {
                split_and_verify_rec(vc, next_pc, st, idx + 1, expect_idle);
            }
            for (int r = 0; r < 3; r++) {
                if (ref_r[r]) *abs_reg_ptr(st, r) = saved_r[r];
            }
        }
        st->ram[addr] = saved;
        return;
    }
    if (is_pred) {
        Val parts[2] = {
            val_meet(saved, val_const(0)),
            val_meet(saved, val_range(1, 255))
        };
        for (int k = 0; k < 2 && vc->ok; k++) {
            if (val_is_bot(parts[k])) continue;
            st->ram[addr] = parts[k];
            Val saved_r[3];
            bool ref_r[3] = { false, false, false };
            for (int r = 0; r < 3; r++) {
                if (st->prov.reg_alias[r] == (int16_t)addr) {
                    Val *rp = abs_reg_ptr(st, r);
                    saved_r[r] = *rp;
                    *rp = val_meet(*rp, val_rotl(st->ram[addr], st->prov.reg_alias_off[r]));
                    ref_r[r] = true;
                }
            }
            if (!abs_is_bot(st)) {
                split_and_verify_rec(vc, next_pc, st, idx + 1, expect_idle);
            }
            for (int r = 0; r < 3; r++) {
                if (ref_r[r]) *abs_reg_ptr(st, r) = saved_r[r];
            }
        }
        st->ram[addr] = saved;
        return;
    }
    if (cnt > 32) {
        /* Unsplit (sound: larger set must still be covered) */
        split_and_verify_rec(vc, next_pc, st, idx + 1, expect_idle);
        return;
    }
    for (int w = 0; w < 4 && vc->ok; w++) {
        uint64_t m = saved.w[w];
        while (m && vc->ok) {
            int b = __builtin_ctzll(m); m &= m - 1;
            uint8_t val = (uint8_t)((w << 6) | b);
            st->ram[addr] = val_const(val);
            Val saved_r[3];
            bool ref_r[3] = { false, false, false };
            for (int r = 0; r < 3; r++) {
                if (st->prov.reg_alias[r] == (int16_t)addr) {
                    Val *rp = abs_reg_ptr(st, r);
                    saved_r[r] = *rp;
                    *rp = val_meet(*rp, val_rotl(st->ram[addr], st->prov.reg_alias_off[r]));
                    ref_r[r] = true;
                }
            }
            if (!abs_is_bot(st)) {
                split_and_verify_rec(vc, next_pc, st, idx + 1, expect_idle);
            }
            for (int r = 0; r < 3; r++) {
                if (ref_r[r]) *abs_reg_ptr(st, r) = saved_r[r];
            }
        }
    }
    st->ram[addr] = saved;
}

static void term_verify_cb(uint16_t next_pc, const AbsState *next_st, void *vctx) {
    VerifyCtx *vc = (VerifyCtx *)vctx;
    if (!vc->ok) return;
    if (abs_is_bot(next_st)) return;
    if (next_pc < 0x8000u) {
        vc->ok = false;
        snprintf(vc->err, sizeof(vc->err), "successor pc=$%04X outside ROM", next_pc);
        return;
    }

    AbsState tmp = *next_st;
    bool expect_idle = false;

    if (!vc->is_yield && !vc->is_je && vc->op == OP_JMP &&
        next_pc == vc->from_pc && next_pc == vc->idle_pc &&
        tmp.in_reset && tmp.nmi_en == 2) {
        abs_normalize_idle(&tmp);
        expect_idle = true;
    } else if (!vc->is_yield && !vc->is_je && vc->op == OP_RTI &&
               next_pc == vc->idle_pc) {
        abs_normalize_idle(&tmp);
        expect_idle = true;
    }

    split_and_verify_rec(vc, next_pc, &tmp, 0, expect_idle);
}

static bool ram_in_invariant(CertStore *cs, const uint32_t *idle_ids, uint32_t n_idle,
                             uint32_t *hint_idx, const uint8_t ram[2048],
                             bool check_ghost, uint16_t max_ghost) {
    if (n_idle == 0) return false;
    uint32_t start = (*hint_idx < n_idle) ? *hint_idx : 0u;
    for (uint32_t k = 0; k < n_idle; k++) {
        uint32_t idx = (start + k) % n_idle;
        uint32_t id = idle_ids[idx];
        if (check_ghost && cs->nodes[id].ghost_tick > max_ghost) continue;
        const AbsState *st = chk_get_state(cs, id);
        if (!st) continue;
        bool match = true;
        for (int a = 0; a < 2048; a++) {
            if (!val_has(st->ram[a], ram[a])) {
                match = false;
                break;
            }
        }
        if (match) {
            *hint_idx = idx;
            return true;
        }
    }
    return false;
}

static uint8_t parse_pad_field_chk(const char *s) {
    /* RLDUTSBA -> bit7=R .. bit3=T(Start) .. bit0=A */
    uint8_t v = 0;
    for (int i = 0; i < 8 && s[i] && s[i] != '|' && s[i] != '\n' && s[i] != '\r' && s[i] != ' '; i++) {
        if (s[i] != '.') v |= (uint8_t)(1u << (7 - i));
    }
    return v;
}

static bool load_pad_start_flags(const char *path, uint8_t **start_out, size_t *n_out) {
    FILE *f = fopen(path, "r");
    if (!f) return false;
    size_t cap = 65536, n = 0;
    uint8_t *sf = (uint8_t *)malloc(cap);
    char line[256];
    while (fgets(line, sizeof(line), f)) {
        if (line[0] == '#' || line[0] == '\n' || line[0] == '\r') continue;
        if (n == cap) { cap *= 2; sf = (uint8_t *)realloc(sf, cap); }
        uint8_t p1 = parse_pad_field_chk(line);
        const char *bar = strchr(line, '|');
        uint8_t p2 = bar ? parse_pad_field_chk(bar + 1) : 0;
        sf[n++] = (((p1 | p2) & 0x08u) != 0) ? 1u : 0u;
    }
    fclose(f);
    *start_out = sf;
    *n_out = n;
    return true;
}

int main(int argc, char **argv) {
    if (argc < 3) {
        fprintf(stderr,
            "Usage: %s ROM.nes CERT.bin [--check-ramtrace TRACE.bin [--step-pad PAD.pad] [--skip-reset N]]\n",
            argv[0]);
        return 2;
    }
    const char *rom_path = argv[1];
    const char *cert_path = argv[2];
    const char *trace_path = NULL;
    const char *pad_path = NULL;
    int skip_reset = 3;
    for (int i = 3; i < argc; i++) {
        if (strcmp(argv[i], "--check-ramtrace") == 0 && i + 1 < argc) trace_path = argv[++i];
        else if (strcmp(argv[i], "--step-pad") == 0 && i + 1 < argc) pad_path = argv[++i];
        else if (strcmp(argv[i], "--skip-reset") == 0 && i + 1 < argc) skip_reset = atoi(argv[++i]);
    }

    NromRom rom;
    char err[256];
    if (!nrom_load(rom_path, &rom, err, sizeof(err))) {
        fprintf(stderr, "CERT_FAIL: ROM load error: %s\n", err);
        return 1;
    }

    struct timespec t0, t1;
    clock_gettime(CLOCK_MONOTONIC, &t0);

    FILE *f = fopen(cert_path, "rb");
    if (!f) {
        fprintf(stderr, "CERT_FAIL: cannot open certificate %s\n", cert_path);
        return 1;
    }

    CertHeader hdr;
    if (!cert_read_header(f, &hdr)) {
        fprintf(stderr, "CERT_FAIL: bad magic or truncated header\n");
        fclose(f);
        return 1;
    }

    if (hdr.rom_hash != cert_rom_hash(&rom)) {
        fprintf(stderr, "CERT_FAIL: ROM hash mismatch\n");
        fclose(f);
        return 1;
    }
    if (hdr.n_nodes == 0 || hdr.n_ram_chunks == 0 || hdr.init_node_id >= hdr.n_nodes ||
        hdr.idle_pc < 0x8000u) {
        fprintf(stderr, "CERT_FAIL: invalid header counts/addresses\n");
        fclose(f);
        return 1;
    }
    if (hdr.bound_n > 0 && (hdr.n_goal == 0 || hdr.bound_n == GHOST_NONE)) {
        fprintf(stderr, "CERT_FAIL: bounded certificate requires valid bound_n and >=1 goal clause\n");
        fclose(f);
        return 1;
    }

    uint8_t init_ram[2048];
    if (hdr.init_kind == CERT_INIT_IDLE_RAM) {
        if (fread(init_ram, 1, 2048, f) != 2048) {
            fprintf(stderr, "CERT_FAIL: truncated init_ram\n");
            fclose(f);
            return 1;
        }
    } else if (hdr.init_kind != CERT_INIT_POWER_ON) {
        fprintf(stderr, "CERT_FAIL: unknown init_kind %u\n", hdr.init_kind);
        fclose(f);
        return 1;
    }

    CertStore cs;
    chk_store_init(&cs, hdr.n_nodes, hdr.n_ram_chunks);
    bool *checked = (bool *)calloc(hdr.n_nodes, sizeof(bool));
    uint8_t *idle_mask = (uint8_t *)calloc(hdr.n_nodes, sizeof(uint8_t));
    if (!cs.nodes || !cs.ram_chunks || !cs.cache || !checked || !idle_mask) {
        fprintf(stderr, "CERT_FAIL: out of memory\n");
        chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
        return 1;
    }

    for (uint32_t c = 0; c < hdr.n_ram_chunks; c++) {
        if (!chk_store_read_ram_chunk(&cs, c, f)) {
            fprintf(stderr, "CERT_FAIL: truncated/corrupt RAM chunk %u\n", c);
            chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
            return 1;
        }
    }

    uint32_t idle_node_count = 0;
    for (uint32_t i = 0; i < hdr.n_nodes; i++) {
        if (!cert_r_u16(f, &cs.nodes[i].pc) ||
            !cert_r_u8(f, &cs.nodes[i].is_idle) ||
            !cert_r_u8(f, &cs.nodes[i].flags) ||
            !chk_store_read_node_blob(&cs, i, f)) {
            fprintf(stderr, "CERT_FAIL: truncated/corrupt node %u\n", i);
            chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
            return 1;
        }
        if (cs.nodes[i].pc < 0x8000u) {
            fprintf(stderr, "CERT_FAIL: node %u has pc=$%04X outside ROM\n", i, cs.nodes[i].pc);
            chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
            return 1;
        }
        const AbsState *st = chk_get_state(&cs, i);
        if (!st) {
            fprintf(stderr, "CERT_FAIL: corrupt packed state on node %u\n", i);
            chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
            return 1;
        }
        cs.nodes[i].ghost_tick = st->ghost_tick;
        if (hdr.bound_n > 0) {
            if (st->ghost_tick > hdr.bound_n) {
                fprintf(stderr, "CERT_FAIL: node %u has invalid ghost_tick=%u (bound_n=%u)\n",
                        i, st->ghost_tick, hdr.bound_n);
                chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
                return 1;
            }
        } else {
            if (st->ghost_tick != GHOST_NONE) {
                fprintf(stderr, "CERT_FAIL: unbounded cert node %u has ghost_tick=%u\n",
                        i, st->ghost_tick);
                chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
                return 1;
            }
        }
        if (hdr.reserved & CERT_HDR_FLAG_REL) {
            if (st->rel_diff_n != hdr.n_rel_diff || st->rel_bud_n != hdr.n_rel_bud) {
                fprintf(stderr, "CERT_FAIL: node %u rel config count mismatch\n", i);
                chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
                return 1;
            }
            for (int r = 0; r < hdr.n_rel_diff; r++) {
                if (st->rel_diff_a[r] != (hdr.rel_diff[r].addr_a & 0x07FFu) ||
                    st->rel_diff_b[r] != (hdr.rel_diff[r].addr_b & 0x07FFu)) {
                    fprintf(stderr, "CERT_FAIL: node %u rel_diff[%d] addr mismatch\n", i, r);
                    chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
                    return 1;
                }
            }
            for (int r = 0; r < hdr.n_rel_bud; r++) {
                if (st->rel_bud_ctr[r] != (hdr.rel_bud[r].ctr_addr & 0x07FFu) ||
                    st->rel_bud_lo[r]  != (hdr.rel_bud[r].reg_lo & 0x07FFu) ||
                    st->rel_bud_hi[r]  != (hdr.rel_bud[r].reg_hi & 0x07FFu) ||
                    st->rel_bud_w1[r]  != hdr.rel_bud[r].watch1 ||
                    st->rel_bud_w2[r]  != hdr.rel_bud[r].watch2) {
                    fprintf(stderr, "CERT_FAIL: node %u rel_bud[%d] config mismatch\n", i, r);
                    chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
                    return 1;
                }
            }
        }
        if (cs.nodes[i].is_idle) idle_node_count++;
    }

    /* 1. Verify initial state inclusion */
    AbsState init_st;
    abs_init_power_on(&init_st);
    init_st.ghost_tick = (hdr.bound_n > 0) ? GHOST_PRE_START : GHOST_NONE;
    if (hdr.init_kind == CERT_INIT_POWER_ON) {
        if (hdr.reserved & CERT_HDR_FLAG_REL) cert_apply_rel_config(&init_st, &hdr);
        const CertNode *rn = &cs.nodes[hdr.init_node_id];
        const AbsState *rs = chk_get_state(&cs, hdr.init_node_id);
        if (!rs || rn->pc != rom.reset_vec || rn->is_idle || !abs_subset(&init_st, rs) ||
            (hdr.bound_n > 0 && rs->ghost_tick != GHOST_PRE_START)) {
            fprintf(stderr, "CERT_FAIL: power-on state not covered by init_node %u (pc=$%04X expected $%04X)\n",
                    hdr.init_node_id, rn->pc, rom.reset_vec);
            chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
            return 1;
        }
    } else {
        init_st.in_reset = 0;
        init_st.nmi_en = 2;
        init_st.nmi_disabled = 1;
        init_st.vbl_cleared = 1;
        init_st.a = val_top();
        init_st.x = val_top();
        init_st.y = val_top();
        init_st.s = val_const(0xFFu);
        init_st.p_can0 = (uint8_t)(0xFFu & ~FLAG_U);
        init_st.p_can1 = (uint8_t)(0xFFu & ~FLAG_B);
        for (int a = 0; a < 2048; a++) init_st.ram[a] = val_const(init_ram[a]);
        if (hdr.reserved & CERT_HDR_FLAG_REL) cert_apply_rel_config(&init_st, &hdr);
        const CertNode *in = &cs.nodes[hdr.init_node_id];
        const AbsState *is = chk_get_state(&cs, hdr.init_node_id);
        if (!is || in->pc != hdr.idle_pc || !in->is_idle || !abs_subset(&init_st, is)) {
            fprintf(stderr, "CERT_FAIL: seed idle RAM not covered by init_node %u\n", hdr.init_node_id);
            chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
            return 1;
        }
    }

    /* 2. Verify all idle-loop NMI entry edges */
    for (uint32_t e = 0; e < hdr.n_idle_edges; e++) {
        uint32_t idle_id, nmi_tgt;
        uint8_t  start_mode, pad;
        uint16_t next_ghost;
        if (!cert_r_u32(f, &idle_id) || !cert_r_u8(f, &start_mode) || !cert_r_u8(f, &pad) ||
            !cert_r_u16(f, &next_ghost) || !cert_r_u32(f, &nmi_tgt)) {
            fprintf(stderr, "CERT_FAIL: truncated idle edge %u\n", e);
            chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
            return 1;
        }
        if (idle_id >= hdr.n_nodes || nmi_tgt >= hdr.n_nodes) {
            fprintf(stderr, "CERT_FAIL: idle edge %u out-of-range node id\n", e);
            chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
            return 1;
        }
        const CertNode *src = &cs.nodes[idle_id];
        const CertNode *dst = &cs.nodes[nmi_tgt];
        const AbsState *src_sp = chk_get_state(&cs, idle_id);
        if (!src_sp) {
            fprintf(stderr, "CERT_FAIL: corrupt idle node %u\n", idle_id);
            chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
            return 1;
        }
        AbsState src_st = *src_sp;
        if (!src->is_idle || src->pc != hdr.idle_pc || src_st.in_reset != 0 || src_st.nmi_en != 2) {
            fprintf(stderr, "CERT_FAIL: invalid idle node %u (pc=$%04X idle=%u rst=%u nmi=%u)\n",
                    idle_id, src->pc, src->is_idle, src_st.in_reset, src_st.nmi_en);
            chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
            return 1;
        }
        AbsState nmi_st;
        StepDiag d;
        memset(&d, 0, sizeof(d));
        if (hdr.bound_n == 0) {
            if (start_mode != 1u || next_ghost != GHOST_NONE) {
                fprintf(stderr, "CERT_FAIL: unbounded cert idle edge %u has mode=%u next_g=%u\n",
                        e, start_mode, next_ghost);
                chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
                return 1;
            }
            abs_nmi_entry(&src_st, hdr.idle_pc, &nmi_st, &d);
            idle_mask[idle_id] |= 2u;
        } else {
            uint16_t sg = src_st.ghost_tick;
            if (sg == GHOST_PRE_START) {
                if (start_mode == 0u) {
                    if (next_ghost != GHOST_PRE_START) {
                        fprintf(stderr, "CERT_FAIL: idle edge %u PRE_START mode=0 has next_g=%u\n",
                                e, next_ghost);
                        chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
                        return 1;
                    }
                    abs_nmi_entry_ghost(&src_st, hdr.idle_pc, 0u, GHOST_PRE_START, &nmi_st, &d);
                    idle_mask[idle_id] |= 1u;
                } else if (start_mode == 1u) {
                    if (next_ghost != 1u) {
                        fprintf(stderr, "CERT_FAIL: idle edge %u PRE_START mode=1 has next_g=%u (expected 1)\n",
                                e, next_ghost);
                        chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
                        return 1;
                    }
                    abs_nmi_entry_ghost(&src_st, hdr.idle_pc, 1u, 1u, &nmi_st, &d);
                    idle_mask[idle_id] |= 2u;
                } else {
                    fprintf(stderr, "CERT_FAIL: idle edge %u invalid start_mode=%u\n", e, start_mode);
                    chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
                    return 1;
                }
            } else if (sg >= 1u && sg < hdr.bound_n) {
                if (start_mode != 1u || next_ghost != (uint16_t)(sg + 1u)) {
                    fprintf(stderr, "CERT_FAIL: idle edge %u ghost=%u has mode=%u next_g=%u (expected mode=1 next_g=%u)\n",
                            e, sg, start_mode, next_ghost, sg + 1u);
                    chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
                    return 1;
                }
                abs_nmi_entry_ghost(&src_st, hdr.idle_pc, 1u, (uint16_t)(sg + 1u), &nmi_st, &d);
                idle_mask[idle_id] |= 2u;
            } else {
                fprintf(stderr, "CERT_FAIL: idle edge %u from saturated/invalid ghost=%u\n", e, sg);
                chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
                return 1;
            }
        }
        if (diag_has_error(&d)) {
            fprintf(stderr, "CERT_FAIL: NMI entry error at idle node %u\n", idle_id);
            chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
            return 1;
        }
        const AbsState *dst_st = chk_get_state(&cs, nmi_tgt);
        if (!dst_st || dst->is_idle || dst->pc != rom.nmi_vec || !abs_subset(&nmi_st, dst_st)) {
            fprintf(stderr, "CERT_FAIL: NMI entry from idle node %u (g=%u mode=%u->%u) not covered by node %u (g=%u)\n",
                    idle_id, src_st.ghost_tick, start_mode, next_ghost, nmi_tgt, dst->ghost_tick);
            chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
            return 1;
        }
        checked[idle_id] = true;
    }

    /* 3. Verify all body node transitions in one linear pass */
    uint64_t total_steps = 0;
    uint64_t total_inclusions = 0;
    for (uint32_t e = 0; e < hdr.n_body_edges; e++) {
        uint32_t src_id;
        uint16_t straight_steps;
        uint8_t  term_kind;
        uint8_t  n_splits;
        uint16_t split_addrs[CERT_MAX_SPLITS];
        uint16_t n_targets;
        uint32_t target_ids[CERT_MAX_TARGETS];

        if (!cert_r_u32(f, &src_id) ||
            !cert_r_u16(f, &straight_steps) ||
            !cert_r_u8(f, &term_kind) ||
            !cert_r_u8(f, &n_splits) || n_splits > CERT_MAX_SPLITS) {
            fprintf(stderr, "CERT_FAIL: truncated/invalid body edge %u\n", e);
            chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
            return 1;
        }
        for (uint8_t k = 0; k < n_splits; k++) {
            if (!cert_r_u16(f, &split_addrs[k])) {
                fprintf(stderr, "CERT_FAIL: truncated split_addrs in edge %u\n", e);
                chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
                return 1;
            }
        }
        if (!cert_r_u16(f, &n_targets) || n_targets > CERT_MAX_TARGETS) {
            fprintf(stderr, "CERT_FAIL: invalid n_targets in edge %u\n", e);
            chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
            return 1;
        }
        for (uint16_t k = 0; k < n_targets; k++) {
            if (!cert_r_u32(f, &target_ids[k])) {
                fprintf(stderr, "CERT_FAIL: truncated target_ids in edge %u\n", e);
                chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
                return 1;
            }
        }
        if (src_id >= hdr.n_nodes || cs.nodes[src_id].is_idle) {
            fprintf(stderr, "CERT_FAIL: invalid body src_id %u\n", src_id);
            chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
            return 1;
        }

        const AbsState *src_sp = chk_get_state(&cs, src_id);
        if (!src_sp) {
            fprintf(stderr, "CERT_FAIL: corrupt body node %u\n", src_id);
            chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
            return 1;
        }
        AbsState cur = *src_sp;
        uint16_t pc = cs.nodes[src_id].pc;
        bool early_bot = false;

        for (uint16_t s = 0; s < straight_steps; s++) {
            if (hdr.bound_n > 0 && cur.ghost_tick < hdr.bound_n &&
                cert_state_can_match_goal(&cur, hdr.n_goal, hdr.goal)) {
                fprintf(stderr, "CERT_FAIL: node %u step %u (pc=$%04X ghost=%u) satisfies goal before bound %u\n",
                        src_id, s, pc, cur.ghost_tick, hdr.bound_n);
                chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
                return 1;
            }
            if (pc < 0x8000u) {
                fprintf(stderr, "CERT_FAIL: node %u step %u pc=$%04X outside ROM\n", src_id, s, pc);
                chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
                return 1;
            }
            uint8_t opcode = nrom_read(&rom, pc);
            InstrInfo inf = CPU6502_TABLE[opcode];
            total_steps++;
            if (inf.op == OP_ILL) {
                fprintf(stderr, "CERT_FAIL: node %u illegal opcode $%02X at $%04X\n", src_id, opcode, pc);
                chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
                return 1;
            }
            if (inf.mode == AM_REL) {
                uint8_t fl = 0; bool want1 = false;
                switch (inf.op) {
                    case OP_BPL: fl = FLAG_N; want1 = false; break;
                    case OP_BMI: fl = FLAG_N; want1 = true;  break;
                    case OP_BVC: fl = FLAG_V; want1 = false; break;
                    case OP_BVS: fl = FLAG_V; want1 = true;  break;
                    case OP_BCC: fl = FLAG_C; want1 = false; break;
                    case OP_BCS: fl = FLAG_C; want1 = true;  break;
                    case OP_BNE: fl = FLAG_Z; want1 = false; break;
                    case OP_BEQ: fl = FLAG_Z; want1 = true;  break;
                    default: break;
                }
                bool can_take = want1 ? ((cur.p_can1 & fl) != 0) : ((cur.p_can0 & fl) != 0);
                bool can_fall = want1 ? ((cur.p_can0 & fl) != 0) : ((cur.p_can1 & fl) != 0);
                if (can_take == can_fall) {
                    fprintf(stderr, "CERT_FAIL: node %u step %u non-deterministic branch at $%04X\n", src_id, s, pc);
                    chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
                    return 1;
                }
                uint8_t rel = nrom_read(&rom, (uint16_t)(pc + 1u));
                uint16_t fall_pc = (uint16_t)(pc + 2u);
                uint16_t next_pc = can_take ? (uint16_t)(fall_pc + (int8_t)rel) : fall_pc;
                if (!abs_refine_branch(&cur, &rom, inf.op, can_take)) {
                    early_bot = true;
                    break;
                }
                pc = next_pc;
                continue;
            }
            if (inf.op == OP_RTI || inf.op == OP_BRK) {
                fprintf(stderr, "CERT_FAIL: node %u step %u unexpected RTI/BRK at $%04X\n", src_id, s, pc);
                chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
                return 1;
            }
            SingleCtx sc = { false, false, 0 };
            StepDiag d;
            abs_step_instr(&cur, &rom, pc, single_cb, &sc, &d);
            if (diag_has_error(&d)) {
                fprintf(stderr, "CERT_FAIL: node %u step %u diagnostic error at $%04X (ill=%d rom=%d sc=%d stk=%d wr=%d rts=%d)\n",
                        src_id, s, pc, d.illegal_op, d.out_of_rom, d.side_cond_fail,
                        d.stack_corrupt, d.unbounded_write, d.unbounded_rts);
                chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
                return 1;
            }
            if (!sc.got_one || sc.got_multi || (inf.op == OP_JMP && sc.next_pc == pc)) {
                if (!sc.got_one) { early_bot = true; break; }
                fprintf(stderr, "CERT_FAIL: node %u step %u multi-target/self-jmp straight step at $%04X\n", src_id, s, pc);
                chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
                return 1;
            }
            pc = sc.next_pc;
        }

        if (!early_bot) {
            if (hdr.bound_n > 0 && cur.ghost_tick < hdr.bound_n &&
                cert_state_can_match_goal(&cur, hdr.n_goal, hdr.goal)) {
                fprintf(stderr, "CERT_FAIL: node %u terminal (pc=$%04X ghost=%u) satisfies goal before bound %u\n",
                        src_id, pc, cur.ghost_tick, hdr.bound_n);
                chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
                return 1;
            }
            VerifyCtx vc;
            vc.store = &cs;
            vc.idle_pc = hdr.idle_pc;
            vc.from_pc = pc;
            vc.op = OP_NOP;
            vc.is_je = (term_kind == CERT_TERM_JUMP_ENGINE);
            vc.is_yield = (term_kind == CERT_TERM_YIELD);
            vc.n_splits = n_splits;
            memcpy(vc.split_addrs, split_addrs, n_splits * sizeof(uint16_t));
            vc.n_targets = n_targets;
            memcpy(vc.target_ids, target_ids, n_targets * sizeof(uint32_t));
            vc.ok = true;
            vc.err[0] = '\0';
            vc.inclusions_checked = 0;

            if (term_kind == CERT_TERM_YIELD) {
                term_verify_cb(pc, &cur, &vc);
            } else if (term_kind == CERT_TERM_JUMP_ENGINE) {
                if (pc < 0x8000u || nrom_read(&rom, pc) != 0x20u) {
                    fprintf(stderr, "CERT_FAIL: node %u claimed JumpEngine at $%04X is not JSR\n", src_id, pc);
                    chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
                    return 1;
                }
                uint16_t tgt = (uint16_t)(nrom_read(&rom, (uint16_t)(pc + 1u)) |
                                          ((uint16_t)nrom_read(&rom, (uint16_t)(pc + 2u)) << 8));
                JumpEngineInfo je;
                if (tgt < 0x8000u || !nrom_is_jump_engine(&rom, tgt, &je)) {
                    fprintf(stderr, "CERT_FAIL: node %u JSR $%04X at $%04X is not a valid JumpEngine\n",
                            src_id, tgt, pc);
                    chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
                    return 1;
                }
                vc.op = OP_JSR;
                StepDiag d;
                total_steps++;
                abs_step_jump_engine(&cur, &rom, pc, &je, term_verify_cb, &vc, &d);
                if (diag_has_error(&d)) {
                    fprintf(stderr, "CERT_FAIL: node %u JumpEngine error at $%04X\n", src_id, pc);
                    chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
                    return 1;
                }
            } else if (term_kind == CERT_TERM_INSTR) {
                if (pc < 0x8000u) {
                    fprintf(stderr, "CERT_FAIL: node %u terminal pc=$%04X outside ROM\n", src_id, pc);
                    chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
                    return 1;
                }
                uint8_t opcode = nrom_read(&rom, pc);
                InstrInfo inf = CPU6502_TABLE[opcode];
                vc.op = inf.op;
                StepDiag d;
                total_steps++;
                abs_step_instr(&cur, &rom, pc, term_verify_cb, &vc, &d);
                if (diag_has_error(&d)) {
                    fprintf(stderr, "CERT_FAIL: node %u terminal diagnostic error at $%04X (ill=%d rom=%d sc=%d stk=%d wr=%d rts=%d)\n",
                            src_id, pc, d.illegal_op, d.out_of_rom, d.side_cond_fail,
                            d.stack_corrupt, d.unbounded_write, d.unbounded_rts);
                    chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
                    return 1;
                }
            } else {
                fprintf(stderr, "CERT_FAIL: node %u unknown term_kind %u\n", src_id, term_kind);
                chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
                return 1;
            }

            if (!vc.ok) {
                fprintf(stderr, "CERT_FAIL: node %u (pc=$%04X -> $%04X): %s\n",
                        src_id, cs.nodes[src_id].pc, pc, vc.err);
                chk_store_free(&cs); free(checked); free(idle_mask); fclose(f);
                return 1;
            }
            total_inclusions += vc.inclusions_checked;
        }
        checked[src_id] = true;
    }
    fclose(f);

    /* 4. Completeness & Goal safety verification */
    uint32_t exit_idle_count = 0;
    uint32_t pre_idle_count = 0, active_idle_count = 0, sat_idle_count = 0;
    uint32_t *idle_ids = (uint32_t *)malloc((idle_node_count ? idle_node_count : 1u) * sizeof(uint32_t));
    uint32_t n_idle_ids = 0;
    for (uint32_t i = 0; i < hdr.n_nodes; i++) {
        if (!cs.nodes[i].is_idle) {
            if (!checked[i]) {
                fprintf(stderr, "CERT_FAIL: body node %u (pc=$%04X) has no transition record\n",
                        i, cs.nodes[i].pc);
                free(idle_ids); chk_store_free(&cs); free(checked); free(idle_mask);
                return 1;
            }
            continue;
        }
        idle_ids[n_idle_ids++] = i;
        const AbsState *ist = chk_get_state(&cs, i);
        if (!ist) {
            fprintf(stderr, "CERT_FAIL: corrupt idle node %u\n", i);
            free(idle_ids); chk_store_free(&cs); free(checked); free(idle_mask);
            return 1;
        }
        if (hdr.bound_n == 0) {
            if (!checked[i]) {
                if (hdr.n_scope > 0 &&
                    cert_state_exits_scope(ist, hdr.n_scope, hdr.scope)) {
                    exit_idle_count++;
                    continue;
                }
                fprintf(stderr, "CERT_FAIL: idle node %u (pc=$%04X) has no transition record\n",
                        i, cs.nodes[i].pc);
                free(idle_ids); chk_store_free(&cs); free(checked); free(idle_mask);
                return 1;
            }
            continue;
        }
        /* Bounded lower-bound certificate checks */
        uint16_t g = ist->ghost_tick;
        if (g == hdr.bound_n) {
            sat_idle_count++;
            continue; /* saturated sink: goal allowed, no outgoing transition needed */
        }
        if (cert_state_can_match_goal(ist, hdr.n_goal, hdr.goal)) {
            fprintf(stderr, "CERT_FAIL: goal reachable at idle node %u with ghost_tick=%u (< bound_n=%u)\n",
                    i, g, hdr.bound_n);
            free(idle_ids); chk_store_free(&cs); free(checked); free(idle_mask);
            return 1;
        }
        if (hdr.n_scope > 0 &&
            cert_state_exits_scope(ist, hdr.n_scope, hdr.scope)) {
            exit_idle_count++;
            continue;
        }
        if (g == GHOST_PRE_START) {
            if (idle_mask[i] != 3u) {
                fprintf(stderr, "CERT_FAIL: PRE_START idle node %u missing NMI edge (mask=%u expected 3)\n",
                        i, idle_mask[i]);
                free(idle_ids); chk_store_free(&cs); free(checked); free(idle_mask);
                return 1;
            }
            pre_idle_count++;
        } else {
            if (idle_mask[i] != 2u) {
                fprintf(stderr, "CERT_FAIL: active idle node %u (ghost=%u) missing NMI edge (mask=%u expected 2)\n",
                        i, g, idle_mask[i]);
                free(idle_ids); chk_store_free(&cs); free(checked); free(idle_mask);
                return 1;
            }
            active_idle_count++;
        }
    }

    clock_gettime(CLOCK_MONOTONIC, &t1);
    double elapsed_ms = ((double)(t1.tv_sec - t0.tv_sec) * 1e3) +
                        ((double)(t1.tv_nsec - t0.tv_nsec) * 1e-6);

    /* Compute joined RAM bounds across certified non-saturated in-scope idle partitions */
    AbsState joined;
    abs_init_bot(&joined);
    for (uint32_t k = 0; k < n_idle_ids; k++) {
        uint32_t i = idle_ids[k];
        if (checked[i]) {
            const AbsState *ist = chk_get_state(&cs, i);
            if (ist) abs_join(&joined, ist);
        }
    }
    int c_const = 0, c_bounded = 0, c_top = 0;
    for (int a = 0; a < 2048; a++) {
        int n = val_count(joined.ram[a]);
        if (n == 1) c_const++;
        else if (n < 256) c_bounded++;
        else c_top++;
    }

    if (hdr.bound_n > 0) {
        printf("CERT_OK: bound_n=%u pre_idle=%u active_idle=%u sat_idle=%u nodes=%u steps=%llu inclusions=%llu bounded=%d/2048 (const=%d bounded=%d top=%d) elapsed_ms=%.2f\n",
               hdr.bound_n, pre_idle_count, active_idle_count, sat_idle_count,
               hdr.n_nodes, (unsigned long long)total_steps, (unsigned long long)total_inclusions,
               c_const + c_bounded, c_const, c_bounded, c_top, elapsed_ms);
    } else {
        printf("CERT_OK: nodes=%u idle_parts=%u (in_scope=%u exits=%u) steps=%llu inclusions=%llu bounded=%d/2048 (const=%d bounded=%d top=%d) elapsed_ms=%.2f\n",
               hdr.n_nodes, idle_node_count, hdr.n_idle_edges, exit_idle_count,
               (unsigned long long)total_steps, (unsigned long long)total_inclusions,
               c_const + c_bounded, c_const, c_bounded, c_top, elapsed_ms);
    }

    if (trace_path) {
        FILE *tf = fopen(trace_path, "rb");
        if (!tf) {
            fprintf(stderr, "TRACE_FAIL: cannot open %s\n", trace_path);
            free(idle_ids); chk_store_free(&cs); free(checked); free(idle_mask);
            return 1;
        }
        uint8_t *start_flags = NULL;
        size_t n_pads = 0;
        if (pad_path) {
            if (!load_pad_start_flags(pad_path, &start_flags, &n_pads)) {
                fprintf(stderr, "TRACE_FAIL: cannot open pad %s\n", pad_path);
                fclose(tf); free(idle_ids); chk_store_free(&cs); free(checked); free(idle_mask);
                return 1;
            }
        }
        fseek(tf, 0, SEEK_END);
        long sz = ftell(tf);
        fseek(tf, 0, SEEK_SET);
        size_t n_frames = (size_t)sz / 2048u;
        uint8_t buf[2048];
        size_t inside = 0, outside = 0, sat_skipped = 0, goal_viol = 0;
        uint32_t cur_ghost = 0; /* 0 = PRE_START; >= 1 = ticks since first Start */
        uint32_t hint_idx = 0;
        for (size_t fr = 0; fr < n_frames; fr++) {
            if (fread(buf, 1, 2048, tf) != 2048) break;
            if ((int)fr < skip_reset) continue;
            if (hdr.bound_n > 0 && start_flags) {
                size_t step_idx = fr - (size_t)skip_reset;
                if (step_idx > 0) {
                    uint8_t st_held = ((step_idx - 1) < n_pads) ? start_flags[step_idx - 1] : 0u;
                    if (cur_ghost > 0) {
                        if (cur_ghost < hdr.bound_n) cur_ghost++;
                    } else if (st_held) {
                        cur_ghost = 1;
                    }
                }
                if (cur_ghost >= hdr.bound_n) {
                    sat_skipped++;
                    continue;
                }
                if (cert_ram_matches_goal(buf, hdr.n_goal, hdr.goal)) {
                    goal_viol++;
                    outside++;
                    continue;
                }
            }
            if (hdr.n_scope > 0) {
                bool in_sc = true;
                for (int s = 0; s < hdr.n_scope; s++) {
                    uint8_t b = buf[hdr.scope[s].addr & 0x07FFu];
                    if (hdr.scope[s].is_neq ? (b == hdr.scope[s].val) : (b != hdr.scope[s].val)) {
                        in_sc = false; break;
                    }
                }
                if (!in_sc) continue;
            }
            bool check_g = (hdr.bound_n > 0 && start_flags != NULL);
            if (ram_in_invariant(&cs, idle_ids, n_idle_ids, &hint_idx, buf, check_g, (uint16_t)cur_ghost)) inside++;
            else outside++;
        }
        fclose(tf);
        free(start_flags);
        printf("TRACE_CHECK: checked=%zu inside=%zu outside=%zu sat_skipped=%zu goal_viol=%zu\n",
               inside + outside, inside, outside, sat_skipped, goal_viol);
        if (outside > 0) {
            free(idle_ids); chk_store_free(&cs); free(checked); free(idle_mask);
            return 1;
        }
    }

    free(idle_ids);
    chk_store_free(&cs);
    free(checked);
    free(idle_mask);
    return 0;
}
