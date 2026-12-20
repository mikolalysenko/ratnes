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
    return abs_diag_has_error(d);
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

typedef struct {
    bool     got_one;
    bool     got_multi;
    uint16_t next_pc;
    AbsState post_st;
} IdleSelfCtx;

static void idle_self_cb(uint16_t next_pc, const AbsState *st, void *vctx) {
    IdleSelfCtx *sc = (IdleSelfCtx *)vctx;
    if (sc->got_one) sc->got_multi = true;
    sc->got_one = true;
    sc->next_pc = next_pc;
    sc->post_st = *st;
}

/* Directed weighted edge vector for DAG and cycle-budget checks (Findings 1, 3, 4). */
typedef struct {
    uint32_t u;
    uint32_t v;
    uint32_t w;
} GraphEdge;

typedef struct {
    GraphEdge *items;
    uint32_t   n;
    uint32_t   cap;
} GraphEdgeVec;

static void ge_push(GraphEdgeVec *gv, uint32_t u, uint32_t v, uint32_t w) {
    if (gv->n == gv->cap) {
        gv->cap = gv->cap ? gv->cap * 2u : 1024u;
        gv->items = (GraphEdge *)realloc(gv->items, gv->cap * sizeof(GraphEdge));
    }
    gv->items[gv->n].u = u;
    gv->items[gv->n].v = v;
    gv->items[gv->n].w = w;
    gv->n++;
}

/* Returns: 0 = acyclic (and within budget), 1 = cycle found, 2 = cycle budget exceeded. */
static int graph_check_dag_budget(uint32_t n_nodes, const GraphEdgeVec *gv,
                                  const bool *starts, const uint32_t *exit_wt,
                                  uint32_t max_excl, uint32_t *worst_out) {
    if (worst_out) *worst_out = 0u;
    if (gv->n == 0u && !starts) return 0;
    uint32_t *head  = (uint32_t *)calloc((size_t)n_nodes + 1u, sizeof(uint32_t));
    uint32_t *indeg = (uint32_t *)calloc(n_nodes, sizeof(uint32_t));
    uint32_t *to    = (uint32_t *)malloc((gv->n ? gv->n : 1u) * sizeof(uint32_t));
    uint32_t *wt    = (uint32_t *)malloc((gv->n ? gv->n : 1u) * sizeof(uint32_t));
    uint32_t *q     = (uint32_t *)malloc(n_nodes * sizeof(uint32_t));
    uint32_t *dist  = starts ? (uint32_t *)malloc(n_nodes * sizeof(uint32_t)) : NULL;
    if (!head || !indeg || !to || !wt || !q || (starts && !dist)) {
        free(head); free(indeg); free(to); free(wt); free(q); free(dist);
        return 1;
    }
    for (uint32_t i = 0; i < gv->n; i++) {
        head[gv->items[i].u + 1u]++;
        indeg[gv->items[i].v]++;
    }
    for (uint32_t u = 0; u < n_nodes; u++) head[u + 1u] += head[u];
    uint32_t *pos = (uint32_t *)malloc(n_nodes * sizeof(uint32_t));
    memcpy(pos, head, n_nodes * sizeof(uint32_t));
    for (uint32_t i = 0; i < gv->n; i++) {
        uint32_t idx = pos[gv->items[i].u]++;
        to[idx] = gv->items[i].v;
        wt[idx] = gv->items[i].w;
    }
    free(pos);

    uint32_t qh = 0, qt = 0;
    for (uint32_t u = 0; u < n_nodes; u++) {
        if (dist) dist[u] = starts[u] ? 0u : UINT32_MAX;
        if (indeg[u] == 0u) q[qt++] = u;
    }
    uint32_t visited = 0;
    while (qh < qt) {
        uint32_t u = q[qh++];
        visited++;
        for (uint32_t e = head[u]; e < head[u + 1u]; e++) {
            uint32_t v = to[e];
            if (dist && dist[u] != UINT32_MAX) {
                uint32_t cand = (dist[u] > UINT32_MAX - 1u - wt[e])
                                ? (UINT32_MAX - 1u) : (dist[u] + wt[e]);
                if (dist[v] == UINT32_MAX || cand > dist[v]) dist[v] = cand;
            }
            if (--indeg[v] == 0u) q[qt++] = v;
        }
    }
    int res = (visited < n_nodes) ? 1 : 0;
    if (res == 0 && dist) {
        uint32_t worst = 0;
        for (uint32_t u = 0; u < n_nodes; u++) {
            if (dist[u] == UINT32_MAX) continue;
            uint32_t ex = exit_wt ? exit_wt[u] : 0u;
            uint32_t tot = (dist[u] > UINT32_MAX - 1u - ex) ? (UINT32_MAX - 1u) : (dist[u] + ex);
            if (tot > worst) worst = tot;
        }
        if (worst_out) *worst_out = worst;
        if (worst >= max_excl) res = 2;
    }
    free(head); free(indeg); free(to); free(wt); free(q); free(dist);
    return res;
}

/* Callback context for terminal transition inclusion check */
typedef struct {
    CertStore      *store;
    const NromRom  *rom;
    uint16_t        idle_pc;
    uint16_t        from_pc;
    OpKind          op;
    bool            is_je;
    bool            is_yield;
    uint8_t         n_splits;
    uint16_t        split_addrs[CERT_MAX_SPLITS];
    uint16_t        n_targets;
    uint32_t        target_ids[CERT_MAX_TARGETS];
    uint8_t         n_assume;
    const CertAssumeClause *assume;
    bool            has_rank;
    const CertRankSpec *rank;
    uint8_t         n_scope;
    const CertScopeClause *scope;
    bool            from_reset;
    uint32_t       *min_reset_rank;
    bool            ok;
    char            err[256];
    uint64_t        inclusions_checked;
} VerifyCtx;

static bool check_covered_by_targets(VerifyCtx *vc, uint16_t next_pc,
                                     const AbsState *st, uint8_t expect_idle) {
    vc->inclusions_checked++;
    for (uint16_t i = 0; i < vc->n_targets; i++) {
        uint32_t tid = vc->target_ids[i];
        if (tid >= vc->store->n_nodes) continue;
        const CertNode *tn = &vc->store->nodes[tid];
        if (tn->pc == next_pc && tn->is_idle == expect_idle) {
            const AbsState *ts = chk_get_state(vc->store, tid);
            if (!ts) continue;
            if (vc->has_rank && st->ghost_tick != ts->ghost_tick) continue;
            if (abs_subset(st, ts)) return true;
        }
    }
    return false;
}

typedef struct {
    VerifyCtx *vc;
    uint16_t   next_pc;
    uint16_t   src_rank;
} ChkRankLeafCtx;

static void chk_rank_box_cb(const AbsState *box, uint16_t rank_v, void *vctx) {
    ChkRankLeafCtx *rc = (ChkRankLeafCtx *)vctx;
    VerifyCtx *vc = rc->vc;
    if (!vc->ok) return;
    if (vc->from_reset && vc->min_reset_rank && (uint32_t)rank_v < *vc->min_reset_rank) {
        *vc->min_reset_rank = (uint32_t)rank_v;
    }
    AbsState b = *box;
    b.ghost_tick = rank_v;
    if (!check_covered_by_targets(vc, rc->next_pc, &b, 1u)) {
        vc->ok = false;
        snprintf(vc->err, sizeof(vc->err),
                 "rank box (r=%u) at idle pc=$%04X not covered by any declared target",
                 rank_v, rc->next_pc);
    }
}

static void chk_rank_scope_cb(const AbsState *piece, bool is_exit, void *vctx) {
    ChkRankLeafCtx *rc = (ChkRankLeafCtx *)vctx;
    VerifyCtx *vc = rc->vc;
    if (!vc->ok || abs_is_bot(piece)) return;
    if (is_exit) {
        if (vc->from_reset || rc->src_rank == GHOST_NONE) {
            vc->ok = false;
            snprintf(vc->err, sizeof(vc->err), "reset/unranked transition exited scope");
            return;
        }
        AbsState ex = *piece;
        ex.ghost_tick = rc->src_rank;
        if (!check_covered_by_targets(vc, rc->next_pc, &ex, 1u)) {
            vc->ok = false;
            snprintf(vc->err, sizeof(vc->err),
                     "exiting idle post-state (pre_r=%u) at pc=$%04X not covered by any declared target",
                     rc->src_rank, rc->next_pc);
        }
        return;
    }
    uint32_t rmin = 0, rmax = 0;
    if (!cert_rank_bounds(vc->rank, piece, &rmin, &rmax)) return;
    if (!vc->from_reset) {
        if (rc->src_rank == GHOST_NONE) {
            vc->ok = false;
            snprintf(vc->err, sizeof(vc->err), "missing pre-step rank on RTI");
            return;
        }
        uint32_t min_ok = (rc->src_rank > 0u) ? (uint32_t)(rc->src_rank - 1u) : 0u;
        if (rmin < min_ok) {
            vc->ok = false;
            snprintf(vc->err, sizeof(vc->err),
                     "rank drop: pre_r=%u -> post_r=[%u..%u] (min_ok=%u, D=%u)",
                     rc->src_rank, rmin, rmax, min_ok, vc->rank->divisor);
            return;
        }
    }
    cert_split_state_by_rank(piece, vc->rank, chk_rank_box_cb, rc);
}

static void split_and_verify_rec(VerifyCtx *vc, uint16_t next_pc,
                                 AbsState *st, int idx, uint8_t expect_idle) {
    if (!vc->ok) return;
    if (idx == (int)vc->n_splits) {
        if (expect_idle == 1u && vc->has_rank) {
            AbsState tmp = *st;
            ChkRankLeafCtx rc = { vc, next_pc, st->ghost_tick };
            cert_split_state_by_scope_rec(&tmp, vc->n_scope, vc->scope, 0, chk_rank_scope_cb, &rc);
            return;
        }
        if (!check_covered_by_targets(vc, next_pc, st, expect_idle)) {
            vc->ok = false;
            snprintf(vc->err, sizeof(vc->err),
                     "post-state at pc=$%04X (idle=%u) not covered by any declared target",
                     next_pc, expect_idle);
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
    if (vc->n_assume > 0 && !cert_apply_assume(&tmp, vc->n_assume, vc->assume)) return;
    uint8_t expect_idle = 0u;
    vc->from_reset = false;

    if (!vc->is_yield && !vc->is_je && vc->op == OP_JMP &&
        next_pc == vc->from_pc && next_pc == vc->idle_pc &&
        tmp.in_reset && tmp.nmi_en == 2) {
        vc->from_reset = true;
        abs_normalize_idle(&tmp);
        expect_idle = 1u;
    } else if (!vc->is_yield && !vc->is_je && vc->op == OP_RTI &&
               next_pc == vc->idle_pc) {
        abs_normalize_idle(&tmp);
        expect_idle = 1u;
    } else if (!vc->is_yield && !vc->is_je && vc->op == OP_RTI &&
               next_pc != vc->idle_pc) {
        /* RTI returning to a non-idle PC (e.g. mid-reset preempted PC): preemptable node */
        abs_normalize_preempt(&tmp);
        expect_idle = 2u;
    } else if (tmp.in_reset && (tmp.nmi_en & 2u) != 0 && !tmp.nmi_inhibit &&
               !(next_pc == vc->idle_pc && vc->rom && nrom_read(vc->rom, next_pc) == 0x4Cu)) {
        /* Reset instruction with NMI enabled and uninhibited: preemptable node (Finding 4) */
        abs_normalize_preempt(&tmp);
        expect_idle = 2u;
    }

    split_and_verify_rec(vc, next_pc, &tmp, 0, expect_idle);
}

/* Intermediate state check callback for table dispatch & body boundaries (Findings 2B, 4, 11B). */
typedef struct {
    const CertHeader *hdr;
    const NromRom    *rom;
    uint32_t          src_id;
    int32_t          *max_exit_rank;
    int32_t          *other_exit_max;
    bool              failed;
    char              err[256];
} BodyStateCheckCtx;

static void chk_record_rank_body_exits(const CertHeader *hdr, const AbsState *st,
                                       int32_t *max_exit_rank, int32_t *other_exit_max) {
    if (!hdr->has_rank || st->in_reset) return;
    int32_t rk = (int32_t)st->ghost_tick;
    for (int k = 0; k < hdr->n_exit_kinds; k++) {
        if (cert_exit_kind_can_match(st, &hdr->exit_kinds[k])) {
            if (rk > max_exit_rank[k]) max_exit_rank[k] = rk;
        }
    }
    if (!cert_state_all_in_scope(st, hdr->n_scope, hdr->scope) &&
        cert_state_has_unnamed_scope_exit(st, hdr->n_scope, hdr->scope,
                                          hdr->n_exit_kinds, hdr->exit_kinds)) {
        if (rk > *other_exit_max) *other_exit_max = rk;
    }
}

static bool chk_dispatch_state_cb(uint16_t pc, const AbsState *st, void *vctx) {
    BodyStateCheckCtx *ctx = (BodyStateCheckCtx *)vctx;
    const CertHeader *hdr = ctx->hdr;
    if (pc < 0x8000u || pc > 0xFFFDu) {
        ctx->failed = true;
        snprintf(ctx->err, sizeof(ctx->err), "dispatch intermediate pc=$%04X outside R1 range", pc);
        return false;
    }
    if ((st->p_can0 & FLAG_I) != 0) {
        ctx->failed = true;
        snprintf(ctx->err, sizeof(ctx->err), "dispatch intermediate pc=$%04X R1 I flag may be clear", pc);
        return false;
    }
    if (st->in_reset && (st->nmi_en & 2u) != 0 && !st->nmi_inhibit) {
        ctx->failed = true;
        snprintf(ctx->err, sizeof(ctx->err), "dispatch intermediate pc=$%04X unpreempted reset with NMI enabled", pc);
        return false;
    }
    if (hdr->bound_n > 0 && st->ghost_tick < hdr->bound_n &&
        cert_state_can_match_goal(st, hdr->n_goal, hdr->goal)) {
        ctx->failed = true;
        snprintf(ctx->err, sizeof(ctx->err),
                 "node %u dispatch intermediate pc=$%04X (ghost=%u) satisfies goal before bound %u",
                 ctx->src_id, pc, st->ghost_tick, hdr->bound_n);
        return false;
    }
    if (hdr->has_rank && !st->in_reset) {
        chk_record_rank_body_exits(hdr, st, ctx->max_exit_rank, ctx->other_exit_max);
    }
    return true;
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
    if ((hdr.reserved & CERT_HDR_FLAG_R1) == 0u) {
        fprintf(stderr, "CERT_FAIL: certificate lacks R1 safety flag (bit 1 of header flags)\n");
        fclose(f);
        return 1;
    }
    if (hdr.n_nodes == 0 || hdr.n_ram_chunks == 0 || hdr.init_node_id >= hdr.n_nodes ||
        hdr.idle_pc < 0x8000u || hdr.idle_pc > 0xFFFDu) {
        fprintf(stderr, "CERT_FAIL: invalid header counts/addresses\n");
        fclose(f);
        return 1;
    }
    if (hdr.bound_n > 0 && (hdr.n_goal == 0 || hdr.bound_n == GHOST_NONE)) {
        fprintf(stderr, "CERT_FAIL: bounded certificate requires valid bound_n and >=1 goal clause\n");
        fclose(f);
        return 1;
    }
    if (hdr.bound_n > 0 && hdr.n_scope > 0) {
        fprintf(stderr, "CERT_FAIL: bounded certificate cannot use --scope (Finding 9A)\n");
        fclose(f);
        return 1;
    }
    if (hdr.has_rank && (hdr.bound_n > 0 || hdr.n_scope == 0)) {
        fprintf(stderr, "CERT_FAIL: rank certificate requires bound_n==0 and >=1 scope clause\n");
        fclose(f);
        return 1;
    }

    char rom_sha[65];
    cert_rom_sha256_hex(&rom, rom_sha);
    char init_sha[65];
    init_sha[0] = '\0';

    uint8_t init_ram[2048];
    AbsState init_abs_st;
    abs_init_bot(&init_abs_st);
    if (hdr.init_kind == CERT_INIT_IDLE_RAM) {
        if (fread(init_ram, 1, 2048, f) != 2048) {
            fprintf(stderr, "CERT_FAIL: truncated init_ram\n");
            fclose(f);
            return 1;
        }
        cert_sha256_hex(init_ram, 2048u, init_sha);
    } else if (hdr.init_kind == CERT_INIT_IDLE_ABS) {
        if (!cert_read_state_digest(f, &init_abs_st, init_sha) ||
            !cert_validate_full_state(&init_abs_st)) {
            fprintf(stderr, "CERT_FAIL: truncated/corrupt/invalid init_abs_st\n");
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
    bool *body_checked = (bool *)calloc(hdr.n_nodes, sizeof(bool));
    bool *idle_checked = (bool *)calloc(hdr.n_nodes, sizeof(bool));
    uint8_t *idle_mask = (uint8_t *)calloc(hdr.n_nodes, sizeof(uint8_t));
    bool *nmi_entry_node = (bool *)calloc(hdr.n_nodes, sizeof(bool));
    bool *node_nmi_on = (bool *)calloc(hdr.n_nodes, sizeof(bool));
    uint32_t *node_nmi_on_cycles = (uint32_t *)calloc(hdr.n_nodes, sizeof(uint32_t));
    GraphEdgeVec yield_edges = { NULL, 0, 0 };
    GraphEdgeVec nmi_on_edges = { NULL, 0, 0 };
    if (!cs.nodes || !cs.ram_chunks || !cs.cache || !body_checked || !idle_checked ||
        !idle_mask || !nmi_entry_node || !node_nmi_on || !node_nmi_on_cycles) {
        fprintf(stderr, "CERT_FAIL: out of memory\n");
        chk_store_free(&cs); free(body_checked); free(idle_checked); free(idle_mask);
        free(nmi_entry_node); free(node_nmi_on); free(node_nmi_on_cycles); fclose(f);
        return 1;
    }
#define CHK_FAIL_CLEANUP() do { \
    chk_store_free(&cs); free(body_checked); free(idle_checked); free(idle_mask); \
    free(nmi_entry_node); free(node_nmi_on); free(node_nmi_on_cycles); \
    free(yield_edges.items); free(nmi_on_edges.items); \
} while (0)

    for (uint32_t c = 0; c < hdr.n_ram_chunks; c++) {
        if (!chk_store_read_ram_chunk(&cs, c, f)) {
            fprintf(stderr, "CERT_FAIL: truncated/corrupt RAM chunk %u\n", c);
            CHK_FAIL_CLEANUP(); fclose(f);
            return 1;
        }
    }

    uint32_t idle_node_count = 0;
    uint32_t preempt_node_count = 0;
    for (uint32_t i = 0; i < hdr.n_nodes; i++) {
        if (!cert_r_u16(f, &cs.nodes[i].pc) ||
            !cert_r_u8(f, &cs.nodes[i].is_idle) ||
            !cert_r_u8(f, &cs.nodes[i].flags) ||
            !chk_store_read_node_blob(&cs, i, f)) {
            fprintf(stderr, "CERT_FAIL: truncated/corrupt node %u\n", i);
            CHK_FAIL_CLEANUP(); fclose(f);
            return 1;
        }
        if (cs.nodes[i].is_idle > 2u) {
            fprintf(stderr, "CERT_FAIL: node %u has invalid is_idle=%u\n", i, cs.nodes[i].is_idle);
            CHK_FAIL_CLEANUP(); fclose(f);
            return 1;
        }
        if (cs.nodes[i].pc < 0x8000u || cs.nodes[i].pc > 0xFFFDu) {
            fprintf(stderr, "CERT_FAIL: node %u has pc=$%04X outside R1 range $8000..$FFFD\n", i, cs.nodes[i].pc);
            CHK_FAIL_CLEANUP(); fclose(f);
            return 1;
        }
        const AbsState *st = chk_get_state(&cs, i);
        if (!st || !cert_validate_full_state(st)) {
            fprintf(stderr, "CERT_FAIL: corrupt/invalid state on node %u\n", i);
            CHK_FAIL_CLEANUP(); fclose(f);
            return 1;
        }
        cs.nodes[i].ghost_tick = st->ghost_tick;
        if (!st->in_reset && (st->nmi_en & 2u) != 0 && cs.nodes[i].is_idle == 0u) {
            node_nmi_on[i] = true;
        }
        if (hdr.bound_n > 0) {
            if (st->ghost_tick > hdr.bound_n) {
                fprintf(stderr, "CERT_FAIL: node %u has invalid ghost_tick=%u (bound_n=%u)\n",
                        i, st->ghost_tick, hdr.bound_n);
                CHK_FAIL_CLEANUP(); fclose(f);
                return 1;
            }
        } else if (hdr.has_rank) {
            uint32_t max_rk = hdr.rank.target / hdr.rank.divisor;
            if (st->in_reset != 0) {
                if (cs.nodes[i].is_idle == 1u || hdr.init_kind != CERT_INIT_POWER_ON ||
                    st->ghost_tick != GHOST_NONE) {
                    fprintf(stderr, "CERT_FAIL: rank cert reset node %u invalid (idle=%u g=%u)\n",
                            i, cs.nodes[i].is_idle, st->ghost_tick);
                    CHK_FAIL_CLEANUP(); fclose(f);
                    return 1;
                }
            } else if ((uint32_t)st->ghost_tick > max_rk) {
                fprintf(stderr, "CERT_FAIL: rank cert node %u has invalid rank=%u (max=%u)\n",
                        i, st->ghost_tick, max_rk);
                CHK_FAIL_CLEANUP(); fclose(f);
                return 1;
            }
        } else {
            if (st->ghost_tick != GHOST_NONE) {
                fprintf(stderr, "CERT_FAIL: unbounded cert node %u has ghost_tick=%u\n",
                        i, st->ghost_tick);
                CHK_FAIL_CLEANUP(); fclose(f);
                return 1;
            }
        }
        if (hdr.reserved & CERT_HDR_FLAG_REL) {
            if (st->rel_diff_n != hdr.n_rel_diff || st->rel_bud_n != hdr.n_rel_bud) {
                fprintf(stderr, "CERT_FAIL: node %u rel config count mismatch\n", i);
                CHK_FAIL_CLEANUP(); fclose(f);
                return 1;
            }
            for (int r = 0; r < hdr.n_rel_diff; r++) {
                if (st->rel_diff_a[r] != (hdr.rel_diff[r].addr_a & 0x07FFu) ||
                    st->rel_diff_b[r] != (hdr.rel_diff[r].addr_b & 0x07FFu)) {
                    fprintf(stderr, "CERT_FAIL: node %u rel_diff[%d] addr mismatch\n", i, r);
                    CHK_FAIL_CLEANUP(); fclose(f);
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
                    CHK_FAIL_CLEANUP(); fclose(f);
                    return 1;
                }
            }
        }
        if (cs.nodes[i].is_idle == 1u) idle_node_count++;
        else if (cs.nodes[i].is_idle == 2u) preempt_node_count++;
    }

    /* 1. Verify initial state inclusion */
    AbsState init_st;
    abs_init_power_on(&init_st);
    init_st.ghost_tick = (hdr.bound_n > 0) ? GHOST_PRE_START : GHOST_NONE;
    uint32_t init_rank = UINT32_MAX;
    if (hdr.init_kind == CERT_INIT_POWER_ON) {
        if (hdr.reserved & CERT_HDR_FLAG_REL) cert_apply_rel_config(&init_st, &hdr);
        const CertNode *rn = &cs.nodes[hdr.init_node_id];
        const AbsState *rs = chk_get_state(&cs, hdr.init_node_id);
        if (!rs || rn->pc != rom.reset_vec || rn->is_idle != 0u || !abs_subset(&init_st, rs) ||
            (hdr.bound_n > 0 && rs->ghost_tick != GHOST_PRE_START) ||
            (hdr.has_rank && rs->ghost_tick != GHOST_NONE)) {
            fprintf(stderr, "CERT_FAIL: power-on state not covered by init_node %u (pc=$%04X expected $%04X)\n",
                    hdr.init_node_id, rn->pc, rom.reset_vec);
            CHK_FAIL_CLEANUP(); fclose(f);
            return 1;
        }
    } else if (hdr.init_kind == CERT_INIT_IDLE_ABS) {
        init_st = init_abs_st;
        abs_normalize_idle(&init_st);
        init_st.nmi_en = 2;
        init_st.nmi_disabled = 1;
        init_st.vbl_cleared = 1;
        init_st.ptr16_n = 0;
        init_st.ghost_tick = (hdr.bound_n > 0) ? GHOST_PRE_START : GHOST_NONE;
        if (hdr.has_rank) {
            uint32_t rmin = 0, rmax = 0;
            if (!cert_state_all_in_scope(&init_st, hdr.n_scope, hdr.scope) ||
                !cert_rank_bounds(&hdr.rank, &init_st, &rmin, &rmax) || rmin != rmax) {
                fprintf(stderr, "CERT_FAIL: rank seed abs state not purely in-scope with single rank\n");
                CHK_FAIL_CLEANUP(); fclose(f);
                return 1;
            }
            init_st.ghost_tick = (uint16_t)rmin;
            init_rank = rmin;
        }
        if (hdr.reserved & CERT_HDR_FLAG_REL) cert_apply_rel_config(&init_st, &hdr);
        const CertNode *in = &cs.nodes[hdr.init_node_id];
        const AbsState *is = chk_get_state(&cs, hdr.init_node_id);
        if (!is || in->pc != hdr.idle_pc || in->is_idle != 1u || !abs_subset(&init_st, is) ||
            (hdr.has_rank && is->ghost_tick != init_st.ghost_tick)) {
            fprintf(stderr, "CERT_FAIL: seed idle abs state not covered by init_node %u\n", hdr.init_node_id);
            CHK_FAIL_CLEANUP(); fclose(f);
            return 1;
        }
    } else {
        init_st.in_reset = 0;
        init_st.nmi_en = 2;
        init_st.nmi_disabled = 1;
        init_st.vbl_cleared = 1;
        init_st.nmi_inhibit = 0;
        init_st.reset_nmi_ever = 0;
        init_st.a = val_top();
        init_st.x = val_top();
        init_st.y = val_top();
        init_st.s = val_const(0xFFu);
        init_st.p_can0 = (uint8_t)(0xFFu & ~(FLAG_U | FLAG_I));
        init_st.p_can1 = (uint8_t)(0xFFu & ~FLAG_B);
        for (int a = 0; a < 2048; a++) init_st.ram[a] = val_const(init_ram[a]);
        if (hdr.has_rank) {
            uint32_t rmin = 0, rmax = 0;
            if (!cert_state_all_in_scope(&init_st, hdr.n_scope, hdr.scope) ||
                !cert_rank_bounds(&hdr.rank, &init_st, &rmin, &rmax) || rmin != rmax) {
                fprintf(stderr, "CERT_FAIL: rank seed RAM not purely in-scope with single rank\n");
                CHK_FAIL_CLEANUP(); fclose(f);
                return 1;
            }
            init_st.ghost_tick = (uint16_t)rmin;
            init_rank = rmin;
        }
        if (hdr.reserved & CERT_HDR_FLAG_REL) cert_apply_rel_config(&init_st, &hdr);
        const CertNode *in = &cs.nodes[hdr.init_node_id];
        const AbsState *is = chk_get_state(&cs, hdr.init_node_id);
        if (!is || in->pc != hdr.idle_pc || in->is_idle != 1u || !abs_subset(&init_st, is) ||
            (hdr.has_rank && is->ghost_tick != init_st.ghost_tick)) {
            fprintf(stderr, "CERT_FAIL: seed idle RAM not covered by init_node %u\n", hdr.init_node_id);
            CHK_FAIL_CLEANUP(); fclose(f);
            return 1;
        }
    }

    /* 2. Verify all idle-loop and preemptable-node NMI entry edges */
    for (uint32_t e = 0; e < hdr.n_idle_edges; e++) {
        uint32_t idle_id, nmi_tgt;
        uint8_t  start_mode, pad;
        uint16_t next_ghost;
        if (!cert_r_u32(f, &idle_id) || !cert_r_u8(f, &start_mode) || !cert_r_u8(f, &pad) ||
            !cert_r_u16(f, &next_ghost) || !cert_r_u32(f, &nmi_tgt)) {
            fprintf(stderr, "CERT_FAIL: truncated idle edge %u\n", e);
            CHK_FAIL_CLEANUP(); fclose(f);
            return 1;
        }
        if (idle_id >= hdr.n_nodes || nmi_tgt >= hdr.n_nodes) {
            fprintf(stderr, "CERT_FAIL: idle edge %u out-of-range node id\n", e);
            CHK_FAIL_CLEANUP(); fclose(f);
            return 1;
        }
        const CertNode *src = &cs.nodes[idle_id];
        const CertNode *dst = &cs.nodes[nmi_tgt];
        const AbsState *src_sp = chk_get_state(&cs, idle_id);
        if (!src_sp) {
            fprintf(stderr, "CERT_FAIL: corrupt idle node %u\n", idle_id);
            CHK_FAIL_CLEANUP(); fclose(f);
            return 1;
        }
        AbsState src_st = *src_sp;
        if (src->is_idle == 1u) {
            if (src->pc != hdr.idle_pc || src_st.in_reset != 0 || src_st.nmi_en != 2 || src_st.nmi_inhibit != 0) {
                fprintf(stderr, "CERT_FAIL: invalid idle node %u (pc=$%04X idle=%u rst=%u nmi=%u inh=%u)\n",
                        idle_id, src->pc, src->is_idle, src_st.in_reset, src_st.nmi_en, src_st.nmi_inhibit);
                CHK_FAIL_CLEANUP(); fclose(f);
                return 1;
            }
            /* Verify R1 safety AND state preservation at the idle loop instruction (Finding 13) */
            AbsState idle_tmp = src_st;
            idle_tmp.nmi_disabled = 0;
            idle_tmp.vbl_cleared = 0;
            IdleSelfCtx sc_i;
            sc_i.got_one = false; sc_i.got_multi = false; sc_i.next_pc = 0;
            StepDiag d_i;
            abs_step_instr(&idle_tmp, &rom, hdr.idle_pc, idle_self_cb, &sc_i, &d_i);
            if (!d_i.nmi_re_enabled && sc_i.got_one && sc_i.post_st.nmi_en == 2u && !sc_i.post_st.nmi_disabled) {
                sc_i.post_st.nmi_disabled = src_st.nmi_disabled;
                sc_i.post_st.vbl_cleared = src_st.vbl_cleared;
            }
            if (diag_has_error(&d_i) || !sc_i.got_one || sc_i.got_multi ||
                sc_i.next_pc != hdr.idle_pc || sc_i.post_st.nmi_en != 2u ||
                !abs_subset(&sc_i.post_st, &src_st)) {
                fprintf(stderr, "CERT_FAIL: idle node %u fails R1/self-loop inclusion check at $%04X (i_clr=%d pc_rng=%d brk=%d rmw4016=%d)\n",
                        idle_id, hdr.idle_pc, d_i.r1_irq_clear, d_i.r1_pc_range, d_i.r1_brk, d_i.r1_rmw_4016);
                CHK_FAIL_CLEANUP(); fclose(f);
                return 1;
            }
        } else if (src->is_idle == 2u) {
            if ((src_st.nmi_en & 2u) == 0 || src_st.nmi_inhibit != 0 ||
                (src_st.p_can0 & FLAG_I) != 0) {
                fprintf(stderr, "CERT_FAIL: invalid preemptable node %u (pc=$%04X nmi=%u inh=%u)\n",
                        idle_id, src->pc, src_st.nmi_en, src_st.nmi_inhibit);
                CHK_FAIL_CLEANUP(); fclose(f);
                return 1;
            }
        } else {
            fprintf(stderr, "CERT_FAIL: idle edge %u from non-idle/non-preempt node %u\n", e, idle_id);
            CHK_FAIL_CLEANUP(); fclose(f);
            return 1;
        }
        AbsState nmi_st;
        StepDiag d;
        memset(&d, 0, sizeof(d));
        if (hdr.bound_n == 0 && !hdr.has_rank) {
            if (start_mode != 1u || next_ghost != GHOST_NONE) {
                fprintf(stderr, "CERT_FAIL: unbounded cert idle edge %u has mode=%u next_g=%u\n",
                        e, start_mode, next_ghost);
                CHK_FAIL_CLEANUP(); fclose(f);
                return 1;
            }
            abs_nmi_entry(&src_st, src->pc, &nmi_st, &d);
            idle_mask[idle_id] |= 2u;
        } else if (hdr.has_rank) {
            if (start_mode != 1u || next_ghost != src_st.ghost_tick || src_st.ghost_tick == GHOST_NONE) {
                fprintf(stderr, "CERT_FAIL: rank cert idle edge %u has mode=%u next_g=%u (expected %u)\n",
                        e, start_mode, next_ghost, src_st.ghost_tick);
                CHK_FAIL_CLEANUP(); fclose(f);
                return 1;
            }
            abs_nmi_entry_ghost(&src_st, src->pc, 1u, src_st.ghost_tick, &nmi_st, &d);
            idle_mask[idle_id] |= 2u;
        } else {
            uint16_t sg = src_st.ghost_tick;
            if (sg == GHOST_PRE_START) {
                if (start_mode == 0u) {
                    if (next_ghost != GHOST_PRE_START) {
                        fprintf(stderr, "CERT_FAIL: idle edge %u PRE_START mode=0 has next_g=%u\n",
                                e, next_ghost);
                        CHK_FAIL_CLEANUP(); fclose(f);
                        return 1;
                    }
                    abs_nmi_entry_ghost(&src_st, src->pc, 0u, GHOST_PRE_START, &nmi_st, &d);
                    idle_mask[idle_id] |= 1u;
                } else if (start_mode == 1u) {
                    if (next_ghost != 1u) {
                        fprintf(stderr, "CERT_FAIL: idle edge %u PRE_START mode=1 has next_g=%u (expected 1)\n",
                                e, next_ghost);
                        CHK_FAIL_CLEANUP(); fclose(f);
                        return 1;
                    }
                    abs_nmi_entry_ghost(&src_st, src->pc, 1u, 1u, &nmi_st, &d);
                    idle_mask[idle_id] |= 2u;
                } else {
                    fprintf(stderr, "CERT_FAIL: idle edge %u invalid start_mode=%u\n", e, start_mode);
                    CHK_FAIL_CLEANUP(); fclose(f);
                    return 1;
                }
            } else if (sg >= 1u && sg < hdr.bound_n) {
                if (start_mode != 1u || next_ghost != (uint16_t)(sg + 1u)) {
                    fprintf(stderr, "CERT_FAIL: idle edge %u ghost=%u has mode=%u next_g=%u (expected mode=1 next_g=%u)\n",
                            e, sg, start_mode, next_ghost, sg + 1u);
                    CHK_FAIL_CLEANUP(); fclose(f);
                    return 1;
                }
                abs_nmi_entry_ghost(&src_st, src->pc, 1u, (uint16_t)(sg + 1u), &nmi_st, &d);
                idle_mask[idle_id] |= 2u;
            } else {
                fprintf(stderr, "CERT_FAIL: idle edge %u from saturated/invalid ghost=%u\n", e, sg);
                CHK_FAIL_CLEANUP(); fclose(f);
                return 1;
            }
        }
        if (diag_has_error(&d)) {
            fprintf(stderr, "CERT_FAIL: NMI entry error at idle node %u\n", idle_id);
            CHK_FAIL_CLEANUP(); fclose(f);
            return 1;
        }
        const AbsState *dst_st = chk_get_state(&cs, nmi_tgt);
        if (!dst_st || dst->is_idle != 0u || dst->pc != rom.nmi_vec || !abs_subset(&nmi_st, dst_st) ||
            (hdr.has_rank && dst_st->ghost_tick != src_st.ghost_tick)) {
            fprintf(stderr, "CERT_FAIL: NMI entry from idle node %u (g=%u mode=%u->%u) not covered by node %u (g=%u)\n",
                    idle_id, src_st.ghost_tick, start_mode, next_ghost, nmi_tgt, dst->ghost_tick);
            CHK_FAIL_CLEANUP(); fclose(f);
            return 1;
        }
        nmi_entry_node[nmi_tgt] = true;
        idle_checked[idle_id] = true;
    }

    /* 3. Verify all body node transitions in one linear pass */
    int32_t  max_exit_rank[CERT_MAX_EXIT_KINDS];
    for (int k = 0; k < CERT_MAX_EXIT_KINDS; k++) max_exit_rank[k] = -1;
    int32_t  other_exit_max = -1;
    uint64_t total_steps = 0;
    uint64_t total_inclusions = 0;
    uint64_t cnt_multi_disp = 0;
    uint64_t cnt_multi_s = 0;
    uint64_t cnt_dummy_reg = 0;
    uint64_t cnt_rmw_reg = 0;
    uint64_t cnt_rst_post_en = 0;
    uint8_t  seen_rst_pc[4096];
    memset(seen_rst_pc, 0, sizeof(seen_rst_pc));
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
            CHK_FAIL_CLEANUP(); fclose(f);
            return 1;
        }
        for (uint8_t k = 0; k < n_splits; k++) {
            if (!cert_r_u16(f, &split_addrs[k])) {
                fprintf(stderr, "CERT_FAIL: truncated split_addrs in edge %u\n", e);
                CHK_FAIL_CLEANUP(); fclose(f);
                return 1;
            }
        }
        if (!cert_r_u16(f, &n_targets) || n_targets > CERT_MAX_TARGETS) {
            fprintf(stderr, "CERT_FAIL: invalid n_targets in edge %u\n", e);
            CHK_FAIL_CLEANUP(); fclose(f);
            return 1;
        }
        for (uint16_t k = 0; k < n_targets; k++) {
            if (!cert_r_u32(f, &target_ids[k]) || target_ids[k] >= hdr.n_nodes) {
                fprintf(stderr, "CERT_FAIL: truncated/out-of-range target_id in edge %u\n", e);
                CHK_FAIL_CLEANUP(); fclose(f);
                return 1;
            }
        }
        if (src_id >= hdr.n_nodes || cs.nodes[src_id].is_idle == 1u) {
            fprintf(stderr, "CERT_FAIL: invalid body src_id %u\n", src_id);
            CHK_FAIL_CLEANUP(); fclose(f);
            return 1;
        }
        if (body_checked[src_id]) {
            fprintf(stderr, "CERT_FAIL: duplicate body edge for node %u\n", src_id);
            CHK_FAIL_CLEANUP(); fclose(f);
            return 1;
        }

        const AbsState *src_sp = chk_get_state(&cs, src_id);
        if (!src_sp) {
            fprintf(stderr, "CERT_FAIL: corrupt body node %u\n", src_id);
            CHK_FAIL_CLEANUP(); fclose(f);
            return 1;
        }
        AbsState cur = *src_sp;
        uint16_t pc = cs.nodes[src_id].pc;
        bool early_bot = false;
        uint32_t edge_nmi_on_cycles = 0u;

        for (uint16_t s = 0; s < straight_steps; s++) {
            if (hdr.n_assume > 0 && !cert_apply_assume(&cur, hdr.n_assume, hdr.assume)) {
                early_bot = true;
                break;
            }
            if (hdr.bound_n > 0 && cur.ghost_tick < hdr.bound_n &&
                cert_state_can_match_goal(&cur, hdr.n_goal, hdr.goal)) {
                fprintf(stderr, "CERT_FAIL: node %u step %u (pc=$%04X ghost=%u) satisfies goal before bound %u\n",
                        src_id, s, pc, cur.ghost_tick, hdr.bound_n);
                CHK_FAIL_CLEANUP(); fclose(f);
                return 1;
            }
            if (hdr.has_rank && !cur.in_reset) {
                chk_record_rank_body_exits(&hdr, &cur, max_exit_rank, &other_exit_max);
            }
            if (pc < 0x8000u || pc > 0xFFFDu) {
                fprintf(stderr, "CERT_FAIL: node %u step %u pc=$%04X outside R1 range $8000..$FFFD\n", src_id, s, pc);
                CHK_FAIL_CLEANUP(); fclose(f);
                return 1;
            }
            if ((cur.p_can0 & FLAG_I) != 0) {
                fprintf(stderr, "CERT_FAIL: node %u step %u pc=$%04X R1 interrupt-disable flag I may be clear\n", src_id, s, pc);
                CHK_FAIL_CLEANUP(); fclose(f);
                return 1;
            }
            uint8_t opcode = nrom_read(&rom, pc);
            InstrInfo inf = CPU6502_TABLE[opcode];
            /* Finding 4: uninhibited reset instruction with NMI enabled must be preemptable */
            if (cur.in_reset && (cur.nmi_en & 2u) != 0 && !cur.nmi_inhibit &&
                !(pc == hdr.idle_pc && opcode == 0x4Cu)) {
                if (!(s == 0 && cs.nodes[src_id].is_idle == 2u)) {
                    fprintf(stderr, "CERT_FAIL: node %u step %u pc=$%04X unpreempted reset instruction with NMI enabled\n",
                            src_id, s, pc);
                    CHK_FAIL_CLEANUP(); fclose(f);
                    return 1;
                }
            }
            if (cur.in_reset && cur.reset_nmi_ever && !(pc == hdr.idle_pc && opcode == 0x4Cu)) {
                uint16_t off = (uint16_t)(pc - 0x8000u);
                if (!(seen_rst_pc[off >> 3] & (uint8_t)(1u << (off & 7u)))) {
                    seen_rst_pc[off >> 3] |= (uint8_t)(1u << (off & 7u));
                    cnt_rst_post_en++;
                }
            }
            total_steps++;
            if (inf.op == OP_ILL) {
                fprintf(stderr, "CERT_FAIL: node %u illegal opcode $%02X at $%04X\n", src_id, opcode, pc);
                CHK_FAIL_CLEANUP(); fclose(f);
                return 1;
            }
            bool was_nmi_on = (!cur.in_reset && (cur.nmi_en & 2u) != 0);
            if (inf.mode == AM_REL) {
                if (!cur.in_reset && cur.nmi_disabled && (cur.nmi_en & 2u) != 0) {
                    fprintf(stderr, "CERT_FAIL: node %u step %u branch after NMI re-enable at $%04X\n", src_id, s, pc);
                    CHK_FAIL_CLEANUP(); fclose(f);
                    return 1;
                }
                cur.nmi_inhibit = 0;
                if (was_nmi_on) edge_nmi_on_cycles += cpu6502_max_cycles(inf);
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
                    CHK_FAIL_CLEANUP(); fclose(f);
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
                CHK_FAIL_CLEANUP(); fclose(f);
                return 1;
            }
            SingleCtx sc = { false, false, 0 };
            StepDiag d;
            abs_step_instr(&cur, &rom, pc, single_cb, &sc, &d);
            if (d.multi_s_stack) cnt_multi_s++;
            if (d.dummy_read_reg) cnt_dummy_reg++;
            if (d.rmw_on_reg) cnt_rmw_reg++;
            if (was_nmi_on) {
                edge_nmi_on_cycles += cpu6502_max_cycles(inf) + (d.oam_dma_write ? 514u : 0u);
            }
            if (diag_has_error(&d)) {
                fprintf(stderr, "CERT_FAIL: node %u step %u diagnostic error at $%04X (ill=%d rom=%d sc=%d stk=%d wr=%d rts=%d r1_pc=%d r1_i=%d r1_brk=%d r1_4016=%d dmc=%d)\n",
                        src_id, s, pc, d.illegal_op, d.out_of_rom, d.side_cond_fail,
                        d.stack_corrupt, d.unbounded_write, d.unbounded_rts,
                        d.r1_pc_range, d.r1_irq_clear, d.r1_brk, d.r1_rmw_4016, d.r1_dmc_enable);
                CHK_FAIL_CLEANUP(); fclose(f);
                return 1;
            }
            if (!sc.got_one || sc.got_multi || (inf.op == OP_JMP && sc.next_pc == pc)) {
                if (!sc.got_one) { early_bot = true; break; }
                fprintf(stderr, "CERT_FAIL: node %u step %u multi-target/self-jmp straight step at $%04X\n", src_id, s, pc);
                CHK_FAIL_CLEANUP(); fclose(f);
                return 1;
            }
            if (hdr.n_assume > 0 && !cert_apply_assume(&cur, hdr.n_assume, hdr.assume)) {
                early_bot = true;
                break;
            }
            pc = sc.next_pc;
        }

        if (!early_bot) {
            if (hdr.n_assume > 0 && !cert_apply_assume(&cur, hdr.n_assume, hdr.assume)) {
                early_bot = true;
            }
        }
        if (!early_bot) {
            if (hdr.bound_n > 0 && cur.ghost_tick < hdr.bound_n &&
                cert_state_can_match_goal(&cur, hdr.n_goal, hdr.goal)) {
                fprintf(stderr, "CERT_FAIL: node %u terminal (pc=$%04X ghost=%u) satisfies goal before bound %u\n",
                        src_id, pc, cur.ghost_tick, hdr.bound_n);
                CHK_FAIL_CLEANUP(); fclose(f);
                return 1;
            }
            if (hdr.has_rank && !cur.in_reset) {
                chk_record_rank_body_exits(&hdr, &cur, max_exit_rank, &other_exit_max);
            }
            VerifyCtx vc;
            vc.store = &cs;
            vc.rom = &rom;
            vc.idle_pc = hdr.idle_pc;
            vc.from_pc = pc;
            vc.op = OP_NOP;
            vc.is_je = (term_kind == CERT_TERM_JUMP_ENGINE);
            vc.is_yield = (term_kind == CERT_TERM_YIELD);
            vc.n_splits = n_splits;
            memcpy(vc.split_addrs, split_addrs, n_splits * sizeof(uint16_t));
            vc.n_targets = n_targets;
            memcpy(vc.target_ids, target_ids, n_targets * sizeof(uint32_t));
            vc.n_assume = hdr.n_assume;
            vc.assume = hdr.assume;
            vc.has_rank = (hdr.has_rank != 0);
            vc.rank = &hdr.rank;
            vc.n_scope = hdr.n_scope;
            vc.scope = hdr.scope;
            vc.from_reset = false;
            vc.min_reset_rank = &init_rank;
            vc.ok = true;
            vc.err[0] = '\0';
            vc.inclusions_checked = 0;

            if (term_kind == CERT_TERM_YIELD) {
                /* Finding 1: verify R1 safety on yield and record 0-step edges for cycle check */
                if (pc < 0x8000u || pc > 0xFFFDu || (cur.p_can0 & FLAG_I) != 0) {
                    fprintf(stderr, "CERT_FAIL: node %u yield fails R1 safety at $%04X\n", src_id, pc);
                    CHK_FAIL_CLEANUP(); fclose(f);
                    return 1;
                }
                InstrInfo yinf = CPU6502_TABLE[nrom_read(&rom, pc)];
                if (yinf.op == OP_ILL || yinf.op == OP_BRK) {
                    fprintf(stderr, "CERT_FAIL: node %u yield at illegal/BRK opcode at $%04X\n", src_id, pc);
                    CHK_FAIL_CLEANUP(); fclose(f);
                    return 1;
                }
                if (straight_steps == 0u) {
                    for (uint16_t k = 0; k < n_targets; k++) {
                        ge_push(&yield_edges, src_id, target_ids[k], 0u);
                    }
                }
                term_verify_cb(pc, &cur, &vc);
            } else if (term_kind == CERT_TERM_JUMP_ENGINE) {
                if (cur.in_reset && (cur.nmi_en & 2u) != 0 && !cur.nmi_inhibit &&
                    !(straight_steps == 0u && cs.nodes[src_id].is_idle == 2u)) {
                    fprintf(stderr, "CERT_FAIL: node %u unpreempted reset table dispatch at $%04X\n", src_id, pc);
                    CHK_FAIL_CLEANUP(); fclose(f);
                    return 1;
                }
                if (pc < 0x8000u || nrom_read(&rom, pc) != 0x20u) {
                    fprintf(stderr, "CERT_FAIL: node %u claimed table dispatch at $%04X is not JSR\n", src_id, pc);
                    CHK_FAIL_CLEANUP(); fclose(f);
                    return 1;
                }
                uint16_t tgt = (uint16_t)(nrom_read(&rom, (uint16_t)(pc + 1u)) |
                                          ((uint16_t)nrom_read(&rom, (uint16_t)(pc + 2u)) << 8));
                TableDispatchInfo je;
                if (tgt < 0x8000u || !nrom_is_table_dispatch(&rom, tgt, &je)) {
                    fprintf(stderr, "CERT_FAIL: node %u JSR $%04X at $%04X is not a valid table dispatcher\n",
                            src_id, tgt, pc);
                    CHK_FAIL_CLEANUP(); fclose(f);
                    return 1;
                }
                vc.op = OP_JSR;
                bool was_nmi_on = (!cur.in_reset && (cur.nmi_en & 2u) != 0);
                BodyStateCheckCtx dchk = { &hdr, &rom, src_id, max_exit_rank, &other_exit_max, false, "" };
                StepDiag d;
                total_steps++;
                abs_step_table_dispatch_ex(&cur, &rom, pc, &je, term_verify_cb, &vc,
                                           chk_dispatch_state_cb, &dchk, &d);
                if (d.dispatch_targets > 1) cnt_multi_disp++;
                if (d.multi_s_stack) cnt_multi_s++;
                if (d.dummy_read_reg) cnt_dummy_reg++;
                if (d.rmw_on_reg) cnt_rmw_reg++;
                if (was_nmi_on) {
                    edge_nmi_on_cycles += 6u + (uint32_t)je.instr_count * 7u + (d.oam_dma_write ? 514u : 0u);
                }
                if (dchk.failed) {
                    fprintf(stderr, "CERT_FAIL: %s\n", dchk.err);
                    CHK_FAIL_CLEANUP(); fclose(f);
                    return 1;
                }
                if (diag_has_error(&d)) {
                    fprintf(stderr, "CERT_FAIL: node %u table dispatch error at $%04X (ill=%d rom=%d sc=%d stk=%d wr=%d rts=%d ind=%d r1_pc=%d r1_i=%d r1_brk=%d r1_4016=%d dmc=%d)\n",
                            src_id, pc, d.illegal_op, d.out_of_rom, d.side_cond_fail,
                            d.stack_corrupt, d.unbounded_write, d.unbounded_rts, d.indirect_jmp,
                            d.r1_pc_range, d.r1_irq_clear, d.r1_brk, d.r1_rmw_4016, d.r1_dmc_enable);
                    CHK_FAIL_CLEANUP(); fclose(f);
                    return 1;
                }
            } else if (term_kind == CERT_TERM_INSTR) {
                if (pc < 0x8000u || pc > 0xFFFDu) {
                    fprintf(stderr, "CERT_FAIL: node %u terminal pc=$%04X outside R1 range\n", src_id, pc);
                    CHK_FAIL_CLEANUP(); fclose(f);
                    return 1;
                }
                uint8_t opcode = nrom_read(&rom, pc);
                InstrInfo inf = CPU6502_TABLE[opcode];
                if (cur.in_reset && (cur.nmi_en & 2u) != 0 && !cur.nmi_inhibit &&
                    !(pc == hdr.idle_pc && opcode == 0x4Cu)) {
                    if (!(straight_steps == 0u && cs.nodes[src_id].is_idle == 2u)) {
                        fprintf(stderr, "CERT_FAIL: node %u terminal pc=$%04X unpreempted reset instruction with NMI enabled\n",
                                src_id, pc);
                        CHK_FAIL_CLEANUP(); fclose(f);
                        return 1;
                    }
                }
                if (cur.in_reset && cur.reset_nmi_ever && !(pc == hdr.idle_pc && opcode == 0x4Cu)) {
                    uint16_t off = (uint16_t)(pc - 0x8000u);
                    if (!(seen_rst_pc[off >> 3] & (uint8_t)(1u << (off & 7u)))) {
                        seen_rst_pc[off >> 3] |= (uint8_t)(1u << (off & 7u));
                        cnt_rst_post_en++;
                    }
                }
                vc.op = inf.op;
                bool was_nmi_on = (!cur.in_reset && (cur.nmi_en & 2u) != 0);
                StepDiag d;
                total_steps++;
                abs_step_instr(&cur, &rom, pc, term_verify_cb, &vc, &d);
                if (d.multi_s_stack) cnt_multi_s++;
                if (d.dummy_read_reg) cnt_dummy_reg++;
                if (d.rmw_on_reg) cnt_rmw_reg++;
                if (was_nmi_on) {
                    edge_nmi_on_cycles += cpu6502_max_cycles(inf) + (d.oam_dma_write ? 514u : 0u);
                }
                if (diag_has_error(&d)) {
                    fprintf(stderr, "CERT_FAIL: node %u terminal diagnostic error at $%04X (ill=%d rom=%d sc=%d stk=%d wr=%d rts=%d r1_pc=%d r1_i=%d r1_brk=%d r1_4016=%d dmc=%d)\n",
                            src_id, pc, d.illegal_op, d.out_of_rom, d.side_cond_fail,
                            d.stack_corrupt, d.unbounded_write, d.unbounded_rts,
                            d.r1_pc_range, d.r1_irq_clear, d.r1_brk, d.r1_rmw_4016, d.r1_dmc_enable);
                    CHK_FAIL_CLEANUP(); fclose(f);
                    return 1;
                }
            } else {
                fprintf(stderr, "CERT_FAIL: node %u unknown term_kind %u\n", src_id, term_kind);
                CHK_FAIL_CLEANUP(); fclose(f);
                return 1;
            }

            if (!vc.ok) {
                fprintf(stderr, "CERT_FAIL: node %u (pc=$%04X -> $%04X): %s\n",
                        src_id, cs.nodes[src_id].pc, pc, vc.err);
                CHK_FAIL_CLEANUP(); fclose(f);
                return 1;
            }
            total_inclusions += vc.inclusions_checked;
            if (node_nmi_on[src_id]) {
                node_nmi_on_cycles[src_id] = edge_nmi_on_cycles;
                for (uint16_t k = 0; k < n_targets; k++) {
                    uint32_t tid = target_ids[k];
                    if (node_nmi_on[tid]) {
                        ge_push(&nmi_on_edges, src_id, tid, edge_nmi_on_cycles);
                    }
                }
            }
        }
        body_checked[src_id] = true;
    }
    fclose(f);

    /* 3b. Finding 1: verify zero-instruction yield subgraph is a DAG */
    {
        int yc = graph_check_dag_budget(hdr.n_nodes, &yield_edges, NULL, NULL, 0u, NULL);
        if (yc != 0) {
            fprintf(stderr, "CERT_FAIL: zero-instruction CERT_TERM_YIELD cycle detected (Finding 1)\n");
            CHK_FAIL_CLEANUP();
            return 1;
        }
    }

    /* 3c. Findings 3 & 4: verify non-idle NMI-enabled subgraph is acyclic AND < 20,000 cycles */
    {
        uint32_t worst_nmi_cyc = 0u;
        int nc = graph_check_dag_budget(hdr.n_nodes, &nmi_on_edges, nmi_entry_node,
                                        node_nmi_on_cycles, 20000u, &worst_nmi_cyc);
        if (nc == 1) {
            fprintf(stderr, "CERT_FAIL: non-idle body cycle with NMI enabled detected (Finding 3)\n");
            CHK_FAIL_CLEANUP();
            return 1;
        }
        if (nc == 2) {
            fprintf(stderr, "CERT_FAIL: NMI prologue reaches %u >= 20000 cycles before disabling NMI (Finding 4)\n",
                    worst_nmi_cyc);
            CHK_FAIL_CLEANUP();
            return 1;
        }
    }

    /* 4. Completeness & Goal/Rank safety verification */
    uint32_t exit_idle_count = 0;
    uint32_t pre_idle_count = 0, active_idle_count = 0, sat_idle_count = 0;
    uint32_t *idle_ids = (uint32_t *)malloc((idle_node_count ? idle_node_count : 1u) * sizeof(uint32_t));
    uint32_t n_idle_ids = 0;
    for (uint32_t i = 0; i < hdr.n_nodes; i++) {
        if (cs.nodes[i].is_idle == 0u) {
            if (!body_checked[i]) {
                fprintf(stderr, "CERT_FAIL: body node %u (pc=$%04X) has no transition record\n",
                        i, cs.nodes[i].pc);
                free(idle_ids); CHK_FAIL_CLEANUP();
                return 1;
            }
            continue;
        }
        if (cs.nodes[i].is_idle == 2u) {
            /* Preemptable node must have BOTH its body transition (unless saturated/exiting) AND NMI edges */
            const AbsState *pst = chk_get_state(&cs, i);
            if (!pst) {
                fprintf(stderr, "CERT_FAIL: corrupt preemptable node %u\n", i);
                free(idle_ids); CHK_FAIL_CLEANUP();
                return 1;
            }
            if (hdr.bound_n > 0 && pst->ghost_tick == hdr.bound_n) {
                sat_idle_count++;
                continue;
            }
            if (hdr.bound_n == 0 && hdr.n_scope > 0 &&
                cert_state_exits_scope(pst, hdr.n_scope, hdr.scope)) {
                exit_idle_count++;
                continue;
            }
            if (!body_checked[i]) {
                fprintf(stderr, "CERT_FAIL: preemptable node %u (pc=$%04X) has no body transition\n",
                        i, cs.nodes[i].pc);
                free(idle_ids); CHK_FAIL_CLEANUP();
                return 1;
            }
            if (hdr.bound_n > 0) {
                if (cert_state_can_match_goal(pst, hdr.n_goal, hdr.goal)) {
                    fprintf(stderr, "CERT_FAIL: goal reachable at preemptable node %u (ghost=%u < %u)\n",
                            i, pst->ghost_tick, hdr.bound_n);
                    free(idle_ids); CHK_FAIL_CLEANUP();
                    return 1;
                }
                uint8_t want_mask = (pst->ghost_tick == GHOST_PRE_START) ? 3u : 2u;
                if (idle_mask[i] != want_mask) {
                    fprintf(stderr, "CERT_FAIL: preemptable node %u (ghost=%u) missing NMI edge (mask=%u expected %u)\n",
                            i, pst->ghost_tick, idle_mask[i], want_mask);
                    free(idle_ids); CHK_FAIL_CLEANUP();
                    return 1;
                }
            } else if (!hdr.has_rank) {
                if (!idle_checked[i]) {
                    fprintf(stderr, "CERT_FAIL: preemptable node %u (pc=$%04X) missing NMI edge\n",
                            i, cs.nodes[i].pc);
                    free(idle_ids); CHK_FAIL_CLEANUP();
                    return 1;
                }
            }
            continue;
        }
        idle_ids[n_idle_ids++] = i;
        const AbsState *ist = chk_get_state(&cs, i);
        if (!ist) {
            fprintf(stderr, "CERT_FAIL: corrupt idle node %u\n", i);
            free(idle_ids); CHK_FAIL_CLEANUP();
            return 1;
        }
        if (hdr.has_rank) {
            if (cert_state_exits_scope(ist, hdr.n_scope, hdr.scope)) {
                exit_idle_count++;
                for (int k = 0; k < hdr.n_exit_kinds; k++) {
                    if (cert_exit_kind_can_match(ist, &hdr.exit_kinds[k])) {
                        if ((int32_t)ist->ghost_tick > max_exit_rank[k])
                            max_exit_rank[k] = (int32_t)ist->ghost_tick;
                    }
                }
                /* Finding 11A: report unnamed exit whenever ANY concrete state matches no declared kind */
                if (cert_state_has_unnamed_exit(ist, hdr.n_exit_kinds, hdr.exit_kinds) &&
                    (int32_t)ist->ghost_tick > other_exit_max) {
                    other_exit_max = (int32_t)ist->ghost_tick;
                }
                continue;
            }
            if (!cert_state_all_in_scope(ist, hdr.n_scope, hdr.scope)) {
                fprintf(stderr, "CERT_FAIL: rank idle node %u mixes in-scope and exiting states\n", i);
                free(idle_ids); CHK_FAIL_CLEANUP();
                return 1;
            }
            if (!idle_checked[i]) {
                fprintf(stderr, "CERT_FAIL: rank in-scope idle node %u (r=%u) has no NMI edge\n",
                        i, ist->ghost_tick);
                free(idle_ids); CHK_FAIL_CLEANUP();
                return 1;
            }
            uint32_t rmin = 0, rmax = 0;
            if (!cert_rank_bounds(&hdr.rank, ist, &rmin, &rmax) ||
                rmin != rmax || rmin != (uint32_t)ist->ghost_tick) {
                fprintf(stderr, "CERT_FAIL: rank idle node %u rank mismatch (node=%u ram_r=[%u..%u])\n",
                        i, ist->ghost_tick, rmin, rmax);
                free(idle_ids); CHK_FAIL_CLEANUP();
                return 1;
            }
            continue;
        }
        if (hdr.bound_n == 0) {
            if (!idle_checked[i]) {
                if (hdr.n_scope > 0 &&
                    cert_state_exits_scope(ist, hdr.n_scope, hdr.scope)) {
                    exit_idle_count++;
                    continue;
                }
                fprintf(stderr, "CERT_FAIL: idle node %u (pc=$%04X) has no transition record\n",
                        i, cs.nodes[i].pc);
                free(idle_ids); CHK_FAIL_CLEANUP();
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
            free(idle_ids); CHK_FAIL_CLEANUP();
            return 1;
        }
        if (g == GHOST_PRE_START) {
            if (idle_mask[i] != 3u) {
                fprintf(stderr, "CERT_FAIL: PRE_START idle node %u missing NMI edge (mask=%u expected 3)\n",
                        i, idle_mask[i]);
                free(idle_ids); CHK_FAIL_CLEANUP();
                return 1;
            }
            pre_idle_count++;
        } else {
            if (idle_mask[i] != 2u) {
                fprintf(stderr, "CERT_FAIL: active idle node %u (ghost=%u) missing NMI edge (mask=%u expected 2)\n",
                        i, g, idle_mask[i]);
                free(idle_ids); CHK_FAIL_CLEANUP();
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
        if (idle_checked[i]) {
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

    /* Format verdict commitments (Finding 9) */
    char init_buf[96];
    if (hdr.init_kind == CERT_INIT_POWER_ON) {
        snprintf(init_buf, sizeof(init_buf), "power_on");
    } else if (hdr.init_kind == CERT_INIT_IDLE_RAM) {
        snprintf(init_buf, sizeof(init_buf), "idle_ram(%.16s)", init_sha);
    } else {
        snprintf(init_buf, sizeof(init_buf), "idle_abs(%.16s)", init_sha);
    }

    char goal_buf[256];
    if (hdr.n_goal == 0) {
        snprintf(goal_buf, sizeof(goal_buf), "none");
    } else {
        int gp = 0;
        for (int g = 0; g < hdr.n_goal; g++) {
            gp += snprintf(goal_buf + gp, sizeof(goal_buf) - (size_t)gp, "%s$%04X%s$%02X",
                           g ? "," : "", hdr.goal[g].addr,
                           hdr.goal[g].is_neq ? "!=" : "=", hdr.goal[g].val);
        }
    }

    char scope_buf[256];
    if (hdr.n_scope == 0) {
        snprintf(scope_buf, sizeof(scope_buf), "none");
    } else {
        int sp = 0;
        for (int s = 0; s < hdr.n_scope; s++) {
            sp += snprintf(scope_buf + sp, sizeof(scope_buf) - (size_t)sp, "%s$%04X%s$%02X",
                           s ? "," : "", hdr.scope[s].addr,
                           hdr.scope[s].is_neq ? "!=" : "=", hdr.scope[s].val);
        }
    }

    char clock_buf[128];
    char rbuf[512];
    rbuf[0] = '\0';
    if (hdr.has_rank) {
        if (init_rank == UINT32_MAX) {
            fprintf(stderr, "CERT_FAIL: rank certificate reached no in-scope idle state from init\n");
            free(idle_ids); CHK_FAIL_CLEANUP();
            return 1;
        }
        snprintf(clock_buf, sizeof(clock_buf), "rank(D=%u,target=%u,init_r=%u)",
                 hdr.rank.divisor, hdr.rank.target, init_rank);
        int rp = snprintf(rbuf, sizeof(rbuf), "rank D=%u target=%u init_r=%u exits=[",
                          hdr.rank.divisor, hdr.rank.target, init_rank);
        bool first = true;
        for (int k = 0; k < hdr.n_exit_kinds; k++) {
            if (!first) rp += snprintf(rbuf + rp, sizeof(rbuf) - (size_t)rp, ",");
            first = false;
            if (max_exit_rank[k] < 0) {
                rp += snprintf(rbuf + rp, sizeof(rbuf) - (size_t)rp, "%s:unreach", hdr.exit_kinds[k].name);
            } else {
                uint32_t er = (uint32_t)max_exit_rank[k];
                uint32_t min_s = (init_rank >= er) ? (init_rank - er + 1u) : 1u;
                rp += snprintf(rbuf + rp, sizeof(rbuf) - (size_t)rp, "%s:max_r=%u(>=%u)",
                               hdr.exit_kinds[k].name, er, min_s);
            }
        }
        if (other_exit_max >= 0) {
            uint32_t er = (uint32_t)other_exit_max;
            uint32_t min_s = (init_rank >= er) ? (init_rank - er + 1u) : 1u;
            if (!first) rp += snprintf(rbuf + rp, sizeof(rbuf) - (size_t)rp, ",");
            rp += snprintf(rbuf + rp, sizeof(rbuf) - (size_t)rp, "other:max_r=%u(>=%u)", er, min_s);
        }
        snprintf(rbuf + rp, sizeof(rbuf) - (size_t)rp, "] ");
    } else if (hdr.bound_n > 0) {
        snprintf(clock_buf, sizeof(clock_buf), "from_start(bound_n=%u)", hdr.bound_n);
    } else {
        snprintf(clock_buf, sizeof(clock_buf), "none");
    }

    const char *verdict = "CERT_OK";
    if (hdr.n_assume > 0) {
        verdict = "CERT_CONDITIONAL";
    } else if (hdr.n_scope > 0 || hdr.init_kind != CERT_INIT_POWER_ON) {
        verdict = "CERT_SCOPED";
    }

    char abuf[160];
    abuf[0] = '\0';
    if (hdr.n_assume > 0) {
        int ap = snprintf(abuf, sizeof(abuf), "assume=");
        for (int a = 0; a < hdr.n_assume; a++) {
            ap += snprintf(abuf + ap, sizeof(abuf) - (size_t)ap, "%s$%04X%s$%02X",
                           a ? "," : "", hdr.assume[a].addr,
                           cert_assume_op_str(hdr.assume[a].op), hdr.assume[a].val);
        }
        snprintf(abuf + ap, sizeof(abuf) - (size_t)ap, " ");
    }

    if (hdr.bound_n > 0) {
        printf("%s: %sinit=%s rom=%.16s clock=%s goal=%s scope=%s unfollowed_exits=%u bound_n=%u r1=1 dmc_silent=1 pre_idle=%u active_idle=%u sat_idle=%u preempt=%u nodes=%u steps=%llu inclusions=%llu bounded=%d/2048 (const=%d bounded=%d top=%d) mech=(multi_disp=%llu,multi_s=%llu,dummy_reg=%llu,rmw_reg=%llu,rst_post_en=%llu) elapsed_ms=%.2f\n",
               verdict, abuf, init_buf, rom_sha, clock_buf, goal_buf, scope_buf,
               exit_idle_count, hdr.bound_n, pre_idle_count, active_idle_count, sat_idle_count,
               preempt_node_count, hdr.n_nodes, (unsigned long long)total_steps,
               (unsigned long long)total_inclusions,
               c_const + c_bounded, c_const, c_bounded, c_top,
               (unsigned long long)cnt_multi_disp, (unsigned long long)cnt_multi_s,
               (unsigned long long)cnt_dummy_reg, (unsigned long long)cnt_rmw_reg,
               (unsigned long long)cnt_rst_post_en, elapsed_ms);
    } else {
        printf("%s: %sinit=%s rom=%.16s clock=%s goal=%s scope=%s unfollowed_exits=%u %sr1=1 dmc_silent=1 nodes=%u idle_parts=%u (in_scope=%u exits=%u preempt=%u) steps=%llu inclusions=%llu bounded=%d/2048 (const=%d bounded=%d top=%d) mech=(multi_disp=%llu,multi_s=%llu,dummy_reg=%llu,rmw_reg=%llu,rst_post_en=%llu) elapsed_ms=%.2f\n",
               verdict, abuf, init_buf, rom_sha, clock_buf, goal_buf, scope_buf,
               exit_idle_count, rbuf, hdr.n_nodes, idle_node_count, hdr.n_idle_edges,
               exit_idle_count, preempt_node_count, (unsigned long long)total_steps,
               (unsigned long long)total_inclusions,
               c_const + c_bounded, c_const, c_bounded, c_top,
               (unsigned long long)cnt_multi_disp, (unsigned long long)cnt_multi_s,
               (unsigned long long)cnt_dummy_reg, (unsigned long long)cnt_rmw_reg,
               (unsigned long long)cnt_rst_post_en, elapsed_ms);
    }

    if (trace_path) {
        FILE *tf = fopen(trace_path, "rb");
        if (!tf) {
            fprintf(stderr, "TRACE_FAIL: cannot open %s\n", trace_path);
            free(idle_ids); CHK_FAIL_CLEANUP();
            return 1;
        }
        uint8_t *start_flags = NULL;
        size_t n_pads = 0;
        if (pad_path) {
            if (!load_pad_start_flags(pad_path, &start_flags, &n_pads)) {
                fprintf(stderr, "TRACE_FAIL: cannot open pad %s\n", pad_path);
                fclose(tf); free(idle_ids); CHK_FAIL_CLEANUP();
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
            if (hdr.has_rank) {
                uint32_t rk = cert_rank_of_ram(&hdr.rank, buf);
                /* Match an in-scope idle node with exact rank rk */
                bool matched = false;
                uint32_t start_i = (hint_idx < n_idle_ids) ? hint_idx : 0u;
                for (uint32_t k = 0; k < n_idle_ids; k++) {
                    uint32_t idx = (start_i + k) % n_idle_ids;
                    uint32_t nid = idle_ids[idx];
                    if (!idle_checked[nid] || cs.nodes[nid].ghost_tick != (uint16_t)rk) continue;
                    const AbsState *st = chk_get_state(&cs, nid);
                    if (!st) continue;
                    bool ok = true;
                    for (int a = 0; a < 2048; a++) {
                        if (!val_has(st->ram[a], buf[a])) { ok = false; break; }
                    }
                    if (ok) { hint_idx = idx; matched = true; break; }
                }
                if (matched) inside++; else outside++;
            } else if (ram_in_invariant(&cs, idle_ids, n_idle_ids, &hint_idx, buf, check_g, (uint16_t)cur_ghost)) inside++;
            else outside++;
        }
        fclose(tf);
        free(start_flags);
        printf("TRACE_CHECK: checked=%zu inside=%zu outside=%zu sat_skipped=%zu goal_viol=%zu\n",
               inside + outside, inside, outside, sat_skipped, goal_viol);
        if (outside > 0) {
            free(idle_ids); CHK_FAIL_CLEANUP();
            return 1;
        }
    }

    free(idle_ids);
    CHK_FAIL_CLEANUP();
#undef CHK_FAIL_CLEANUP
    return 0;
}
