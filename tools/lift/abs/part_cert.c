/*
 * Partitioned certificate generator with automatic key refinement from give-ups
 * (docs/optimality.md section 3, CERT_CLOCK_AFTER_START & CERT_CLOCK_ALL_STEPS).
 *
 * Completely separate from cert_check.c: the standalone checker never compiles
 * or links this file.
 *
 * Algorithm:
 *   1. Phase 0 (not yet started, cost 0 on no-Start): chaotic fixpoint joining
 *      states that share the same partition key (pc + key RAM bytes), until
 *      closed under all inputs without Start on either controller.
 *   2. Transition Phase 0 -> Phase 1 via both Start cubes (P1 Start, P2 Start,
 *      cost 1), forming Layer 1 of Phase 1.
 *   3. Phase 1 (started, cost 1): layered BFS (up to 4 threads per layer),
 *      reusing earlier Phase-1 members on subset cover (closing wait loops and
 *      post-Start self-loops), and joining within each (layer, partition key)
 *      bucket.
 *   4. Auto-key refinement: if any joined member triggers a give-up or unsafe
 *      step, binary-search the RAM bytes widened by that join to find the
 *      exact byte(s) forcing the failure, add them to the partition key, log
 *      the retry, and restart (up to --max-retries).
 *   5. Backward Bellman-Ford relaxation computes the exact maximum valid h(m)
 *      satisfying all five checker conditions, and writes a compact RATABS02
 *      certificate (Top + all positive-h members).
 */

#include "cert_gen.h"

#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/time.h>

static double pc_wall_s(void) {
    struct timeval tv;
    gettimeofday(&tv, NULL);
    return (double)tv.tv_sec + (double)tv.tv_usec * 1e-6;
}

/* ---- Partition Key (byte address + bitmask of bits kept exact) ---- */
#define PART_KEY_MAX 256u

typedef struct {
    uint16_t addrs[PART_KEY_MAX];
    uint8_t  masks[PART_KEY_MAX];
    uint32_t len;
} PartKey;

static uint8_t pk_mask_of(const PartKey *pk, uint16_t addr) {
    addr &= 0x7FFu;
    for (uint32_t i = 0; i < pk->len; i++) {
        if (pk->addrs[i] == addr) return pk->masks[i];
    }
    return 0u;
}

static bool pk_has(const PartKey *pk, uint16_t addr) {
    return pk_mask_of(pk, addr) != 0u;
}

static bool pk_add_mask(PartKey *pk, uint16_t addr, uint8_t mask) {
    addr &= 0x7FFu;
    if (mask == 0u) return false;
    for (uint32_t i = 0; i < pk->len; i++) {
        if (pk->addrs[i] == addr) {
            uint8_t nm = (uint8_t)(pk->masks[i] | mask);
            if (nm == pk->masks[i]) return false;
            pk->masks[i] = nm;
            return true;
        }
    }
    if (pk->len >= PART_KEY_MAX) return false;
    pk->addrs[pk->len] = addr;
    pk->masks[pk->len] = mask;
    pk->len++;
    return true;
}

static bool pk_add(PartKey *pk, uint16_t addr) {
    return pk_add_mask(pk, addr, 0xFFu);
}

static uint64_t pk_hash(const AbsState *st, const PartKey *pk) {
    uint64_t h = 14695981039346656037ull ^ (uint64_t)st->pc;
    h *= 1099511628211ull;
    for (uint32_t i = 0; i < pk->len; i++) {
        uint16_t a = pk->addrs[i];
        uint8_t m = pk->masks[i];
        uint16_t pair;
        if (m == 0xFFu) {
            pair = (st->ram_mask.b[a] == 0xFFu)
                 ? (uint16_t)(0x0100u | (uint16_t)st->ram_val.b[a])
                 : 0x0000u;
        } else {
            pair = (uint16_t)((uint16_t)(st->ram_val.b[a] & m) |
                              ((uint16_t)(st->ram_mask.b[a] & m) << 8));
        }
        h ^= pair;
        h *= 1099511628211ull;
    }
    return h;
}

static bool pk_eq(const AbsState *a, const AbsState *b, const PartKey *pk) {
    if (a->pc != b->pc) return false;
    for (uint32_t i = 0; i < pk->len; i++) {
        uint16_t addr = pk->addrs[i];
        uint8_t m = pk->masks[i];
        if (m == 0xFFu) {
            bool ea = (a->ram_mask.b[addr] == 0xFFu);
            bool eb = (b->ram_mask.b[addr] == 0xFFu);
            if (ea != eb) return false;
            if (ea && a->ram_val.b[addr] != b->ram_val.b[addr]) return false;
        } else {
            if (((a->ram_val.b[addr] ^ b->ram_val.b[addr]) & m) != 0u ||
                ((a->ram_mask.b[addr] ^ b->ram_mask.b[addr]) & m) != 0u) {
                return false;
            }
        }
    }
    return true;
}

static void pk_print(const char *prefix, const PartKey *pk) {
    printf("%s (%u bytes):", prefix, pk->len);
    for (uint32_t i = 0; i < pk->len; i++) {
        if (pk->masks[i] == 0xFFu) printf(" $%04X", pk->addrs[i]);
        else printf(" $%04X:%02X", pk->addrs[i], pk->masks[i]);
    }
    printf("\n");
}

static bool pk_save(const char *path, const PartKey *pk) {
    FILE *f = fopen(path, "w");
    if (!f) return false;
    for (uint32_t i = 0; i < pk->len; i++) {
        if (pk->masks[i] == 0xFFu) fprintf(f, "%04X\n", pk->addrs[i]);
        else fprintf(f, "%04X:%02X\n", pk->addrs[i], pk->masks[i]);
    }
    fclose(f);
    return true;
}

static void pk_parse_one(const char *p, PartKey *pk) {
    while (*p == ' ' || *p == '\t' || *p == '$') p++;
    if (*p == '\0' || *p == '\n' || *p == '\r' || *p == '#') return;
    char *end = NULL;
    unsigned long v = strtoul(p, &end, 16);
    if (end == p || v >= RAM_SIZE) return;
    uint8_t m = 0xFFu;
    if (*end == ':') {
        char *end2 = NULL;
        unsigned long mv = strtoul(end + 1, &end2, 16);
        if (end2 != end + 1 && mv > 0 && mv <= 0xFFu) m = (uint8_t)mv;
    }
    pk_add_mask(pk, (uint16_t)v, m);
}

static bool pk_load_file(const char *path, PartKey *pk) {
    FILE *f = fopen(path, "r");
    if (!f) return false;
    char line[128];
    while (fgets(line, sizeof(line), f)) pk_parse_one(line, pk);
    fclose(f);
    return true;
}

static void pk_parse_csv(const char *csv, PartKey *pk) {
    char *dup = strdup(csv);
    if (!dup) return;
    for (char *tok = strtok(dup, ", "); tok; tok = strtok(NULL, ", ")) {
        pk_parse_one(tok, pk);
    }
    free(dup);
}

/* ---- Graph structures ---- */
typedef struct {
    AbsState st;
    uint32_t h;
    uint32_t parent;
    uint16_t depth;
    uint8_t  phase;
    uint8_t  expanded;
    uint8_t  goal_at_state;
    uint8_t  hit_goal_mid_c0;
    uint8_t  hit_goal_mid_c1;
    uint8_t  in_queue;
    uint8_t  was_joined;
    uint8_t  failed;
    uint8_t  _pad[2];
} PNode;

typedef struct {
    uint32_t from;
    uint32_t to;
    uint8_t  cost;
    uint8_t  _pad[3];
} PEdge;

typedef struct {
    PNode   *nodes;
    uint32_t n_nodes;
    uint32_t cap_nodes;

    PEdge   *edges;
    uint32_t n_edges;
    uint32_t cap_edges;

    /* Pre-join seed states for auto-key binary search (kept for first ORIG_CAP nodes). */
    AbsState *orig_st;
    uint32_t  orig_cap;
} PGraph;

#define ORIG_CAP_DEFAULT 16384u

static void pg_init(PGraph *g, uint32_t orig_cap) {
    memset(g, 0, sizeof(*g));
    g->orig_cap = orig_cap;
    if (orig_cap > 0u) {
        g->orig_st = (AbsState *)calloc(orig_cap, sizeof(AbsState));
    }
}

static void pg_free(PGraph *g) {
    free(g->nodes);
    free(g->edges);
    free(g->orig_st);
    memset(g, 0, sizeof(*g));
}

static uint32_t pg_add_node(PGraph *g, const AbsState *st, uint8_t phase, uint16_t depth,
                            uint32_t parent, const GoalSpec *goal) {
    if (g->n_nodes >= g->cap_nodes) {
        uint32_t ncap = g->cap_nodes ? g->cap_nodes * 2u : 1024u;
        PNode *p = (PNode *)realloc(g->nodes, (size_t)ncap * sizeof(PNode));
        if (!p) { fprintf(stderr, "part-cert: OOM allocating %u nodes\n", ncap); exit(1); }
        g->nodes = p;
        g->cap_nodes = ncap;
    }
    uint32_t id = g->n_nodes++;
    PNode *nd = &g->nodes[id];
    memset(nd, 0, sizeof(*nd));
    nd->st = *st;
    state_zero_pad(&nd->st);
    nd->parent = parent;
    nd->phase = phase;
    nd->depth = depth;
    nd->goal_at_state = goal_may_hold(&nd->st, goal) ? 1u : 0u;
    if (id < g->orig_cap && g->orig_st) {
        g->orig_st[id] = nd->st;
    }
    return id;
}

static void pg_add_edge(PGraph *g, uint32_t from, uint32_t to, uint8_t cost) {
    if (g->n_edges >= g->cap_edges) {
        uint32_t ncap = g->cap_edges ? g->cap_edges * 2u : 4096u;
        PEdge *p = (PEdge *)realloc(g->edges, (size_t)ncap * sizeof(PEdge));
        if (!p) { fprintf(stderr, "part-cert: OOM allocating %u edges\n", ncap); exit(1); }
        g->edges = p;
        g->cap_edges = ncap;
    }
    PEdge *e = &g->edges[g->n_edges++];
    e->from = from;
    e->to = to;
    e->cost = cost;
    e->_pad[0] = e->_pad[1] = e->_pad[2] = 0;
}

/* ---- Partition Hash Map (maps PartKey(st) -> node_id, or bucket list for prev-layer lookup) ---- */
typedef struct {
    int32_t *head;
    int32_t *next;
    uint32_t *val;
    uint32_t nbuckets;
    uint32_t len;
    uint32_t cap;
} KeyMap;

static void km_init(KeyMap *m, uint32_t nbuckets) {
    memset(m, 0, sizeof(*m));
    m->nbuckets = nbuckets;
    m->head = (int32_t *)malloc((size_t)nbuckets * sizeof(int32_t));
    for (uint32_t i = 0; i < nbuckets; i++) m->head[i] = -1;
}

static void km_free(KeyMap *m) {
    free(m->head);
    free(m->next);
    free(m->val);
    memset(m, 0, sizeof(*m));
}

static void km_clear(KeyMap *m) {
    for (uint32_t i = 0; i < m->nbuckets; i++) m->head[i] = -1;
    m->len = 0;
}

static void km_put(KeyMap *m, uint64_t h, uint32_t node_id) {
    if (m->len >= m->cap) {
        uint32_t ncap = m->cap ? m->cap * 2u : 1024u;
        m->next = (int32_t *)realloc(m->next, (size_t)ncap * sizeof(int32_t));
        m->val  = (uint32_t *)realloc(m->val, (size_t)ncap * sizeof(uint32_t));
        m->cap = ncap;
    }
    uint32_t slot = (uint32_t)(h & (m->nbuckets - 1u));
    int32_t idx = (int32_t)m->len++;
    m->val[idx] = node_id;
    m->next[idx] = m->head[slot];
    m->head[slot] = idx;
}

static int32_t km_find_key(const KeyMap *m, const PGraph *g, const AbsState *st,
                           const PartKey *pk, uint64_t h) {
    uint32_t slot = (uint32_t)(h & (m->nbuckets - 1u));
    for (int32_t e = m->head[slot]; e >= 0; e = m->next[e]) {
        uint32_t nid = m->val[e];
        if (pk_eq(st, &g->nodes[nid].st, pk)) return (int32_t)nid;
    }
    return -1;
}

static int32_t km_find_exact(const KeyMap *m, const PGraph *g, const AbsState *st, uint64_t h) {
    uint32_t slot = (uint32_t)(h & (m->nbuckets - 1u));
    for (int32_t e = m->head[slot]; e >= 0; e = m->next[e]) {
        uint32_t nid = m->val[e];
        if (state_eq(st, &g->nodes[nid].st)) return (int32_t)nid;
    }
    return -1;
}

static int32_t km_find_subset(const KeyMap *m, const PGraph *g, const AbsState *st,
                              const PartKey *pk, uint64_t h) {
    uint32_t slot = (uint32_t)(h & (m->nbuckets - 1u));
    int scanned = 0;
    for (int32_t e = m->head[slot]; e >= 0 && scanned < 64; e = m->next[e], scanned++) {
        uint32_t nid = m->val[e];
        if (pk_eq(st, &g->nodes[nid].st, pk) && state_subset(st, &g->nodes[nid].st)) {
            return (int32_t)nid;
        }
    }
    return -1;
}

/* ---- Auto-key refinement from a give-up or unsafe on a joined member ---- */
static Ab apply_partial_restore(Ab cur, Ab orig, uint8_t try_m) {
    uint8_t nm = (uint8_t)(cur.mask | try_m);
    uint8_t nv = (uint8_t)(((cur.val & (uint8_t)~try_m) | (orig.val & try_m)) & nm);
    Ab out;
    if (ab_reduce(nv, nm, cur.lo, cur.hi, &out)) return out;
    return ab_from_kb(nv, nm);
}

static uint32_t refine_key_from_failure(
    const NromRom *rom,
    const AbsState *orig_st,
    const AbsState *joined_st,
    Ab pad0,
    Ab pad1,
    const KeepMask *keep,
    const StepConfig *cfg,
    const StepResult *fail_res,
    PartKey *pk,
    uint16_t added_out[4]
) {
    uint32_t n_added = 0u;
    StepResult tr;
    step_result_init(&tr);

    /* Collect RAM addresses widened by the join (not fully in pk and not force-forgotten by keep). */
    uint16_t diff[RAM_SIZE];
    uint32_t n_diff = 0u;
    for (uint32_t a = 0; a < RAM_SIZE; a++) {
        uint8_t km = pk_mask_of(pk, (uint16_t)a);
        if (km == 0xFFu) continue;
        if (keep && (keep->ram.b[a] & (uint8_t)(~km)) == 0x00u) continue;
        uint8_t avail = (uint8_t)(~km);
        if (((joined_st->ram_mask.b[a] ^ orig_st->ram_mask.b[a]) & avail) != 0u ||
            ((joined_st->ram_val.b[a] ^ orig_st->ram_val.b[a]) & avail) != 0u) {
            diff[n_diff++] = (uint16_t)a;
        }
    }
    if (n_diff == 0u) {
        step_result_free(&tr);
        return 0u;
    }

    /* Helper: shrink restored bits of byte `a` on `probe_base` (which fails) to minimal needed mask. */
    /* Fast path: check giveup_src_addr first if it is among the widened addresses. */
    if (fail_res->gave_up && fail_res->giveup_src_addr < RAM_SIZE &&
        pk_mask_of(pk, fail_res->giveup_src_addr) != 0xFFu) {
        uint16_t sa = (uint16_t)(fail_res->giveup_src_addr & 0x7FFu);
        if (!ab_eq(state_ram_get(joined_st, sa), state_ram_get(orig_st, sa))) {
            AbsState probe = *joined_st;
            state_ram_set(&probe, sa, state_ram_get(orig_st, sa));
            abs_step_nmi(rom, &probe, pad0, pad1, keep, cfg, &tr, NULL);
            if (!tr.gave_up && !tr.has_unsafe) {
                uint8_t need_m = (uint8_t)(~joined_st->ram_mask.b[sa] & orig_st->ram_mask.b[sa]);
                if (need_m == 0u) need_m = 0xFFu;
                for (int b = 0; b < 8; b++) {
                    uint8_t bit = (uint8_t)(1u << b);
                    if (!(need_m & bit)) continue;
                    uint8_t try_m = (uint8_t)(need_m & ~bit);
                    AbsState p2 = *joined_st;
                    state_ram_set(&p2, sa, apply_partial_restore(state_ram_get(joined_st, sa),
                                                                 state_ram_get(orig_st, sa), try_m));
                    abs_step_nmi(rom, &p2, pad0, pad1, keep, cfg, &tr, NULL);
                    if (!tr.gave_up && !tr.has_unsafe) need_m = try_m;
                }
                if (need_m == 0u) need_m = 0xFFu;
                if (pk_add_mask(pk, sa, need_m)) added_out[n_added++] = sa;
                step_result_free(&tr);
                return n_added;
            }
        }
    }

    /* Verify that orig_st itself succeeds; if not, joining wasn't the cause. */
    abs_step_nmi(rom, orig_st, pad0, pad1, keep, cfg, &tr, NULL);
    if (tr.gave_up || tr.has_unsafe) {
        step_result_free(&tr);
        return 0u;
    }

    /* Iteratively isolate up to 4 interacting widened RAM bytes via binary search. */
    AbsState cur_bad = *joined_st;
    for (int iter = 0; iter < 4; iter++) {
        uint16_t rem[RAM_SIZE];
        uint32_t n_rem = 0u;
        for (uint32_t i = 0; i < n_diff; i++) {
            uint16_t a = diff[i];
            uint8_t avail = (uint8_t)(~pk_mask_of(pk, a));
            if (avail != 0u && (((cur_bad.ram_mask.b[a] ^ orig_st->ram_mask.b[a]) & avail) != 0u ||
                                ((cur_bad.ram_val.b[a] ^ orig_st->ram_val.b[a]) & avail) != 0u)) {
                rem[n_rem++] = a;
            }
        }
        if (n_rem == 0u) break;

        uint32_t lo = 0u, hi = n_rem;
        while (hi - lo > 1u) {
            uint32_t mid = lo + (hi - lo) / 2u;
            AbsState probe = cur_bad;
            for (uint32_t k = 0; k < mid; k++) {
                uint16_t a = rem[k];
                state_ram_set(&probe, a, state_ram_get(orig_st, a));
            }
            abs_step_nmi(rom, &probe, pad0, pad1, keep, cfg, &tr, NULL);
            if (!tr.gave_up && !tr.has_unsafe) hi = mid;
            else lo = mid;
        }
        uint16_t cul = rem[lo];
        /* Minimize the bitmask needed for `cul` against the prefix rem[0..lo-1] restored! */
        AbsState base_prefix = cur_bad;
        for (uint32_t k = 0; k < lo; k++) {
            uint16_t a = rem[k];
            state_ram_set(&base_prefix, a, state_ram_get(orig_st, a));
        }
        uint8_t need_m = (uint8_t)(~cur_bad.ram_mask.b[cul] & orig_st->ram_mask.b[cul]);
        if (need_m == 0u) need_m = 0xFFu;
        for (int b = 0; b < 8; b++) {
            uint8_t bit = (uint8_t)(1u << b);
            if (!(need_m & bit)) continue;
            uint8_t try_m = (uint8_t)(need_m & ~bit);
            AbsState p2 = base_prefix;
            state_ram_set(&p2, cul, apply_partial_restore(state_ram_get(&cur_bad, cul),
                                                          state_ram_get(orig_st, cul), try_m));
            abs_step_nmi(rom, &p2, pad0, pad1, keep, cfg, &tr, NULL);
            if (!tr.gave_up && !tr.has_unsafe) need_m = try_m;
        }
        if (need_m == 0u) need_m = 0xFFu;
        if (pk_add_mask(pk, cul, need_m)) {
            added_out[n_added++] = cul;
        }
        state_ram_set(&cur_bad, cul, apply_partial_restore(state_ram_get(&cur_bad, cul),
                                                           state_ram_get(orig_st, cul), need_m));
        /* Check if restoring the culprit(s) found so far already fixes cur_bad. */
        abs_step_nmi(rom, &cur_bad, pad0, pad1, keep, cfg, &tr, NULL);
        if (!tr.gave_up && !tr.has_unsafe) break;
    }

    step_result_free(&tr);
    return n_added;
}

/*
 * Auto-key refinement for both direct joins AND descendants of joined states.
 * When `uid` was directly joined, binary-searches widened bytes vs `orig_st[uid]`.
 * When `uid` inherited unknown bytes from an earlier joined ancestor, concretizes
 * unknown RAM bytes in `uid` (setting unknown bits to 0, always a valid concrete
 * state inside `uid`) to isolate the exact unknown byte(s) causing the failure,
 * and if those are already in `pk`, walks up `parent` to the nearest joined
 * ancestor and isolates a widened byte there.
 */
static uint32_t refine_key_any(
    const NromRom *rom,
    const PGraph *g,
    uint32_t uid,
    Ab pad0,
    Ab pad1,
    const KeepMask *keep,
    const StepConfig *cfg,
    const StepResult *fail_res,
    PartKey *pk,
    uint16_t added_out[4]
) {
    const AbsState *st = &g->nodes[uid].st;
    if (g->nodes[uid].was_joined && uid < g->orig_cap && g->orig_st) {
        uint32_t na = refine_key_from_failure(rom, &g->orig_st[uid], st, pad0, pad1,
                                              keep, cfg, fail_res, pk, added_out);
        if (na > 0u) return na;
    }

    /* Concretize all unknown RAM bytes of `st` using st->ram_lo (always in st). */
    AbsState conc = *st;
    state_set_concrete_ram(&conc, st->ram_lo.b);
    uint32_t na = refine_key_from_failure(rom, &conc, st, pad0, pad1,
                                          keep, cfg, fail_res, pk, added_out);
    if (na > 0u) return na;

    /* Fallback: walk parent chain to nearest joined ancestor and add its highest-impact widened byte. */
    uint32_t cur = uid;
    for (int hops = 0; hops < 64 && cur > 0u && cur < g->n_nodes; hops++) {
        if (g->nodes[cur].was_joined && cur < g->orig_cap && g->orig_st) {
            const AbsState *ast = &g->nodes[cur].st;
            const AbsState *ost = &g->orig_st[cur];
            for (uint32_t a = 0; a < RAM_SIZE; a++) {
                if (!pk_has(pk, (uint16_t)a) && ast->ram_mask.b[a] != ost->ram_mask.b[a]) {
                    if (pk_add(pk, (uint16_t)a)) {
                        added_out[0] = (uint16_t)a;
                        return 1u;
                    }
                }
            }
        }
        if (g->nodes[cur].parent == cur) break;
        cur = g->nodes[cur].parent;
    }
    return 0u;
}

/* ---- Parallel Phase-1 layer stepping worker ---- */
typedef struct {
    uint32_t     node_id;
    AbsState    *exits;
    uint32_t     n_exits;
    bool         gave_up;
    bool         has_unsafe;
    bool         hit_goal_mid;
    GiveUpReason giveup_reason;
    UnsafeReason unsafe_reason;
    uint16_t     fail_pc;
    uint16_t     giveup_src_addr;
    uint8_t      fail_opcode;
} LayerNodeRes;

typedef struct {
    const NromRom    *rom;
    const PGraph     *g;
    const uint32_t   *layer_ids;
    uint32_t          lo;
    uint32_t          hi;
    Ab                pad0;
    Ab                pad1;
    const KeepMask   *keep;
    StepConfig        cfg;
    LayerNodeRes     *out;
} LayerWorker;

static void *layer_worker_fn(void *arg) {
    LayerWorker *w = (LayerWorker *)arg;
    StepResult sres;
    step_result_init(&sres);
    for (uint32_t i = w->lo; i < w->hi; i++) {
        uint32_t uid = w->layer_ids[i];
        LayerNodeRes *r = &w->out[i];
        memset(r, 0, sizeof(*r));
        r->node_id = uid;
        r->giveup_src_addr = 0xFFFFu;

        const PNode *u = &w->g->nodes[uid];
        if (u->st.is_top || u->goal_at_state) continue;

        abs_step_nmi(w->rom, &u->st, w->pad0, w->pad1, NULL, &w->cfg, &sres, NULL);
        r->gave_up = sres.gave_up;
        r->has_unsafe = sres.has_unsafe;
        r->hit_goal_mid = sres.may_hit_goal_mid_step;
        r->giveup_reason = sres.giveup_reason;
        r->unsafe_reason = sres.unsafe_reason;
        r->fail_pc = sres.has_unsafe ? sres.unsafe_pc : sres.giveup_pc;
        r->fail_opcode = sres.has_unsafe ? sres.unsafe_opcode : sres.giveup_opcode;
        r->giveup_src_addr = sres.giveup_src_addr;
        if (!sres.gave_up && !sres.has_unsafe && sres.n_exits > 0u) {
            if (w->keep) {
                /* Apply keep AFTER abs_step_nmi(..., keep=NULL) so every raw exit of
                 * lift_abs_check (which always runs keep=NULL) is guaranteed a subset! */
                AbsState *tmp = (AbsState *)malloc((size_t)sres.n_exits * sizeof(AbsState));
                uint32_t out_n = 0u;
                for (uint32_t ei = 0; ei < sres.n_exits; ei++) {
                    AbsState cand = sres.exits[ei];
                    state_apply_keep(&cand, w->keep);
                    bool covered = false;
                    for (uint32_t j = 0; j < out_n; j++) {
                        if (state_subset(&cand, &tmp[j])) { covered = true; break; }
                    }
                    if (!covered) tmp[out_n++] = cand;
                }
                r->n_exits = out_n;
                r->exits = tmp;
            } else {
                r->n_exits = sres.n_exits;
                r->exits = (AbsState *)malloc((size_t)sres.n_exits * sizeof(AbsState));
                memcpy(r->exits, sres.exits, (size_t)sres.n_exits * sizeof(AbsState));
            }
        }
    }
    step_result_free(&sres);
    return NULL;
}

/* ---- Layer byte-difference analyzer (answers: which bytes differ between members) ---- */
static void analyze_layer_diffs(const PGraph *g, const uint32_t *layer_ids, uint32_t n_layer,
                                const PartKey *pk, uint32_t depth) {
    if (n_layer <= 1u) return;
    typedef struct {
        uint16_t addr;
        uint32_t distinct;
        uint32_t unk_cnt;
        uint32_t unk_bits_sum;
        uint8_t  min_v;
        uint8_t  max_v;
        uint8_t  in_key;
    } ByteStat;
    ByteStat stats[RAM_SIZE];
    uint32_t step = (n_layer > 2048u) ? (n_layer / 2048u) : 1u;
    uint32_t n_sampled = 0u;
    for (uint32_t i = 0; i < n_layer; i += step) n_sampled++;
    for (uint32_t a = 0; a < RAM_SIZE; a++) {
        uint64_t seen[4] = { 0, 0, 0, 0 };
        uint32_t unk = 0u, unk_bits = 0u;
        uint8_t min_v = 0xFFu, max_v = 0x00u;
        for (uint32_t i = 0; i < n_layer; i += step) {
            const AbsState *st = &g->nodes[layer_ids[i]].st;
            if (st->ram_mask.b[a] != 0xFFu) {
                unk++;
                unk_bits += (uint32_t)__builtin_popcount((uint8_t)(~st->ram_mask.b[a]));
            } else {
                uint8_t v = st->ram_val.b[a];
                seen[v >> 6] |= (1ull << (v & 63u));
                if (v < min_v) min_v = v;
                if (v > max_v) max_v = v;
            }
        }
        uint32_t d = (uint32_t)(__builtin_popcountll(seen[0]) + __builtin_popcountll(seen[1]) +
                                __builtin_popcountll(seen[2]) + __builtin_popcountll(seen[3]));
        if (unk > 0u) d++;
        stats[a].addr = (uint16_t)a;
        stats[a].distinct = d;
        stats[a].unk_cnt = unk;
        stats[a].unk_bits_sum = unk_bits;
        stats[a].min_v = min_v;
        stats[a].max_v = max_v;
        stats[a].in_key = pk_has(pk, (uint16_t)a) ? 1u : 0u;
    }
    /* Report distinct counts for every byte in the partition key. */
    printf("KEY_BYTE_STATS depth=%u members=%u sampled=%u (key_len=%u):\n",
           depth, n_layer, n_sampled, pk->len);
    for (uint32_t k = 0; k < pk->len; k++) {
        uint16_t a = pk->addrs[k];
        if (stats[a].distinct > 1u || stats[a].unk_cnt > 0u) {
            printf("  $%04X: distinct=%u unk_members=%u range=[$%02X..$%02X]\n",
                   a, stats[a].distinct, stats[a].unk_cnt, stats[a].min_v, stats[a].max_v);
        }
    }
    /* Report non-key bytes most frequently widened by same-key joins. */
    printf("SAME_KEY_WIDENED depth=%u members=%u (top non-key bytes widened by joins):\n",
           depth, n_layer);
    ByteStat wstats[RAM_SIZE];
    memcpy(wstats, stats, sizeof(stats));
    for (int top = 0; top < 20; top++) {
        int best = top;
        for (uint32_t j = (uint32_t)top + 1u; j < RAM_SIZE; j++) {
            if (!wstats[j].in_key && (wstats[best].in_key ||
                wstats[j].unk_cnt > wstats[best].unk_cnt ||
                (wstats[j].unk_cnt == wstats[best].unk_cnt &&
                 wstats[j].unk_bits_sum > wstats[best].unk_bits_sum))) {
                best = (int)j;
            }
        }
        ByteStat tmp = wstats[top]; wstats[top] = wstats[best]; wstats[best] = tmp;
        if (wstats[top].in_key || wstats[top].unk_cnt == 0u) break;
        printf("  $%04X: unk_members=%u/%u avg_unk_bits=%.2f distinct_exact=%u\n",
               wstats[top].addr, wstats[top].unk_cnt, n_sampled,
               (double)wstats[top].unk_bits_sum / (double)wstats[top].unk_cnt,
               wstats[top].distinct > 0u ? wstats[top].distinct - 1u : 0u);
    }
    /* Report bytes that differ between members sharing the EXACT SAME PartKey (same-key splits). */
    uint32_t sk_diff_cnt[RAM_SIZE];
    memset(sk_diff_cnt, 0, sizeof(sk_diff_cnt));
    uint32_t sk_pairs = 0u, sk_groups_gt1 = 0u, sk_max_grp = 1u;
    uint32_t sk_lim = (n_layer < 4096u) ? n_layer : 4096u;
    uint8_t *sk_seen = (uint8_t *)calloc(sk_lim, 1);
    for (uint32_t i = 0; i < sk_lim; i++) {
        if (sk_seen[i]) continue;
        const AbsState *si = &g->nodes[layer_ids[i]].st;
        uint32_t grp_sz = 1u;
        for (uint32_t j = i + 1u; j < sk_lim; j++) {
            if (sk_seen[j]) continue;
            const AbsState *sj = &g->nodes[layer_ids[j]].st;
            if (pk_eq(si, sj, pk)) {
                sk_seen[j] = 1u;
                grp_sz++;
                sk_pairs++;
                for (uint32_t a = 0; a < RAM_SIZE; a++) {
                    if (si->ram_val.b[a] != sj->ram_val.b[a] ||
                        si->ram_mask.b[a] != sj->ram_mask.b[a]) {
                        sk_diff_cnt[a]++;
                    }
                }
            }
        }
        if (grp_sz > 1u) {
            sk_groups_gt1++;
            if (grp_sz > sk_max_grp) sk_max_grp = grp_sz;
        }
    }
    free(sk_seen);
    if (sk_pairs > 0u) {
        printf("SAME_KEY_PAIR_DIFFS depth=%u members=%u groups_gt1=%u max_grp=%u pairs=%u (top differing bytes within same key):\n",
               depth, n_layer, sk_groups_gt1, sk_max_grp, sk_pairs);
        uint16_t ord[RAM_SIZE];
        for (uint32_t a = 0; a < RAM_SIZE; a++) ord[a] = (uint16_t)a;
        for (int top = 0; top < 20; top++) {
            int best = top;
            for (uint32_t j = (uint32_t)top + 1u; j < RAM_SIZE; j++) {
                if (sk_diff_cnt[ord[j]] > sk_diff_cnt[ord[best]]) best = (int)j;
            }
            uint16_t tmp = ord[top]; ord[top] = ord[best]; ord[best] = tmp;
            if (sk_diff_cnt[ord[top]] == 0u) break;
            uint16_t a = ord[top];
            printf("  $%04X: diff_pairs=%u/%u (%.1f%%) range=[$%02X..$%02X] key=%u\n",
                   a, sk_diff_cnt[a], sk_pairs,
                   100.0 * (double)sk_diff_cnt[a] / (double)sk_pairs,
                   stats[a].min_v, stats[a].max_v, stats[a].in_key);
        }
    }
    /* Sort by distinct desc (simple selection of top 25). */
    printf("LAYER_DIFFS depth=%u members=%u (top varying RAM bytes):\n", depth, n_layer);
    for (int top = 0; top < 25; top++) {
        int best = top;
        for (uint32_t j = (uint32_t)top + 1u; j < RAM_SIZE; j++) {
            if (stats[j].distinct > stats[best].distinct) best = (int)j;
        }
        ByteStat tmp = stats[top]; stats[top] = stats[best]; stats[best] = tmp;
        if (stats[top].distinct <= 1u) break;
        printf("  $%04X: distinct=%u unk_members=%u range=[$%02X..$%02X] key=%u\n",
               stats[top].addr, stats[top].distinct, stats[top].unk_cnt,
               stats[top].min_v, stats[top].max_v, stats[top].in_key);
    }
}

int cmd_part_cert(int argc, char **argv) {
    const char *rom_path = NULL;
    const char *out_path = NULL;
    const char *keep_path = NULL;
    const char *watch_path = NULL;
    const char *key_csv = NULL;
    const char *key_file = NULL;
    const char *p1_key_csv = NULL;
    const char *out_key_path = NULL;
    const char *save_p0_path = NULL;
    const char *load_p0_path = NULL;
    const char *load_p0_cert = NULL;
    const char *save_depth_path = NULL;
    uint32_t    save_depth_val = 0u;
    uint32_t clock_mode = CERT_CLOCK_AFTER_START;
    uint32_t max_retries = 64u;
    uint32_t max_p0_members = 50000u;
    uint32_t max_members = 400000u;
    uint32_t max_depth = 250u;
    uint32_t keep_from_depth = 0u;
    uint32_t max_exits_opt = 0u;
    uint64_t max_total_instrs = 0ull;
    double   max_seconds = 480.0;
    int      threads = 4;
    bool     no_p1_join = false;
    bool     p0_only = false;
    bool     verbose_branch = false;
    bool     intra_join = false;
    int      diff_layer = -1;
    GoalSpec goal;
    memset(&goal, 0, sizeof(goal));

    for (int i = 0; i < argc; i++) {
        if (strcmp(argv[i], "--rom") == 0 && i + 1 < argc) rom_path = argv[++i];
        else if (strcmp(argv[i], "--out") == 0 && i + 1 < argc) out_path = argv[++i];
        else if (strcmp(argv[i], "--keep") == 0 && i + 1 < argc) keep_path = argv[++i];
        else if (strcmp(argv[i], "--watch") == 0 && i + 1 < argc) watch_path = argv[++i];
        else if (strcmp(argv[i], "--key") == 0 && i + 1 < argc) key_csv = argv[++i];
        else if (strcmp(argv[i], "--p1-key") == 0 && i + 1 < argc) p1_key_csv = argv[++i];
        else if (strcmp(argv[i], "--key-file") == 0 && i + 1 < argc) key_file = argv[++i];
        else if (strcmp(argv[i], "--out-key") == 0 && i + 1 < argc) out_key_path = argv[++i];
        else if (strcmp(argv[i], "--save-p0") == 0 && i + 1 < argc) save_p0_path = argv[++i];
        else if (strcmp(argv[i], "--load-p0") == 0 && i + 1 < argc) load_p0_path = argv[++i];
        else if (strcmp(argv[i], "--load-p0-cert") == 0 && i + 1 < argc) load_p0_cert = argv[++i];
        else if (strcmp(argv[i], "--save-depth") == 0 && i + 2 < argc) {
            save_depth_val = (uint32_t)strtoul(argv[++i], NULL, 10);
            save_depth_path = argv[++i];
        }
        else if (strcmp(argv[i], "--clock") == 0 && i + 1 < argc) {
            i++;
            if (strcmp(argv[i], "all") == 0) clock_mode = CERT_CLOCK_ALL_STEPS;
            else clock_mode = CERT_CLOCK_AFTER_START;
        }
        else if (strcmp(argv[i], "--goal") == 0 && i + 1 < argc) {
            if (goal.n_clauses >= GOAL_MAX_CLAUSES ||
                !parse_goal_clause(argv[i + 1], &goal.clauses[goal.n_clauses])) {
                fprintf(stderr, "invalid --goal clause: %s\n", argv[i + 1]);
                return 2;
            }
            goal.n_clauses++;
            i++;
        }
        else if (strcmp(argv[i], "--max-retries") == 0 && i + 1 < argc) max_retries = (uint32_t)strtoul(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--max-p0") == 0 && i + 1 < argc) max_p0_members = (uint32_t)strtoul(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--max-members") == 0 && i + 1 < argc) max_members = (uint32_t)strtoul(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--max-depth") == 0 && i + 1 < argc) max_depth = (uint32_t)strtoul(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--keep-from-depth") == 0 && i + 1 < argc) keep_from_depth = (uint32_t)strtoul(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--max-total-instrs") == 0 && i + 1 < argc) max_total_instrs = strtoull(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--max-exits") == 0 && i + 1 < argc) max_exits_opt = (uint32_t)strtoul(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--max-seconds") == 0 && i + 1 < argc) max_seconds = atof(argv[++i]);
        else if (strcmp(argv[i], "--threads") == 0 && i + 1 < argc) threads = atoi(argv[++i]);
        else if (strcmp(argv[i], "--no-p1-join") == 0) no_p1_join = true;
        else if (strcmp(argv[i], "--p0-only") == 0) p0_only = true;
        else if (strcmp(argv[i], "--verbose-branch") == 0) verbose_branch = true;
        else if (strcmp(argv[i], "--intra-join") == 0) intra_join = true;
        else if (strcmp(argv[i], "--diff-layer") == 0 && i + 1 < argc) diff_layer = atoi(argv[++i]);
    }
    if (!rom_path || goal.n_clauses == 0u || (!out_path && !p0_only)) {
        fprintf(stderr, "usage: lift_abs part-cert --rom ROM --goal OP:ADDR:VAL --out CERT [--clock start|all] [--keep FILE] [--key HEX,...] [--key-file FILE] [--max-members N] [--max-depth D] [--max-retries R] [--threads T]\n");
        return 2;
    }
    if (threads < 1) threads = 1;
    if (threads > 4) threads = 4;
    setvbuf(stdout, NULL, _IOLBF, 0);

    double t0 = pc_wall_s();
    NromRom rom;
    char err[256];
    if (!rom_load_file(rom_path, &rom, err, sizeof(err))) {
        fprintf(stderr, "rom error: %s\n", err);
        return 1;
    }

    KeepMask keep;
    keep_mask_all(&keep);
    bool use_keep = false;
    if (keep_path) {
        if (!keep_mask_load(keep_path, &keep)) {
            fprintf(stderr, "cannot load keep mask: %s\n", keep_path);
            return 1;
        }
        use_keep = true;
    }

    WatchList watch;
    memset(&watch, 0, sizeof(watch));
    if (watch_path && !watch_list_load(watch_path, &watch)) {
        fprintf(stderr, "cannot load watch list: %s\n", watch_path);
        return 1;
    }

    PartKey pk;
    memset(&pk, 0, sizeof(pk));
    if (key_file) {
        if (!pk_load_file(key_file, &pk)) {
            fprintf(stderr, "cannot load key file: %s\n", key_file);
            return 1;
        }
    }
    if (key_csv) pk_parse_csv(key_csv, &pk);

    PartKey p1_pk;
    memset(&p1_pk, 0, sizeof(p1_pk));
    bool use_p1_pk = false;
    if (p1_key_csv) {
        pk_parse_csv(p1_key_csv, &p1_pk);
        use_p1_pk = true;
    }

    StepConfig cfg = step_config_default();
    if (max_total_instrs > 0ull) cfg.max_total_instrs = max_total_instrs;
    if (max_exits_opt > 0u) cfg.max_exits = max_exits_opt;
    cfg.intra_join = intra_join;
    if (intra_join) {
        cfg.join_key.len = (pk.len < STEP_JOIN_KEY_MAX) ? pk.len : STEP_JOIN_KEY_MAX;
        for (uint32_t ji = 0; ji < cfg.join_key.len; ji++) {
            cfg.join_key.addr[ji] = pk.addrs[ji];
            cfg.join_key.mask[ji] = pk.masks[ji];
        }
    }
    cfg.goal = &goal;

    /* Run power-on reset once. */
    StepResult sres;
    step_result_init(&sres);
    uint32_t prem_nmi = 0;
    if (!abs_run_reset(&rom, 0x00u, &cfg, &sres, NULL, &prem_nmi)) {
        fprintf(stderr, "reset failed: gave_up=%d:%s unsafe=%d:%s @ $%04X\n",
                sres.gave_up, giveup_reason_name(sres.giveup_reason),
                sres.has_unsafe, unsafe_reason_name(sres.unsafe_reason),
                sres.has_unsafe ? sres.unsafe_pc : sres.giveup_pc);
        step_result_free(&sres);
        return 1;
    }
    bool reset_hit_goal_mid = sres.may_hit_goal_mid_step;
    AbsState init_exits[64];
    uint32_t n_init_exits = 0u;
    for (uint32_t e = 0; e < sres.n_exits && n_init_exits < 64u; e++) {
        init_exits[n_init_exits] = sres.exits[e];
        if (use_keep) state_apply_keep(&init_exits[n_init_exits], &keep);
        n_init_exits++;
    }

    AbsState top_st;
    state_set_top(&top_st);

    const Ab p_nostart = ab_from_kb(0x00u, 0x08u);

    pk_print("Initial partition key", &pk);
    if (use_p1_pk) pk_print("Initial Phase-1 key", &p1_pk);

    /* Outer auto-key refinement loop. */
    PGraph g;
    memset(&g, 0, sizeof(g));
    uint32_t init_ids[64];
    uint32_t n_init_ids = 0u;
    uint32_t init_id = 1u;
    uint32_t p0_count = 0u;
    uint32_t final_depth = 0u;
    uint32_t total_giveups = 0u;
    uint32_t total_unsafes = 0u;
    bool hit_limit = false;

    for (uint32_t retry = 0; retry <= max_retries; retry++) {
        pg_free(&g);
        pg_init(&g, ORIG_CAP_DEFAULT);
        total_giveups = 0u;
        total_unsafes = 0u;
        hit_limit = false;
        final_depth = 0u;

        uint8_t top_phase = (clock_mode == CERT_CLOCK_AFTER_START) ? 1u : 0u;
        uint32_t top_id = pg_add_node(&g, &top_st, top_phase, 0u, 0u, &goal);
        g.nodes[top_id].expanded = 1u;
        n_init_ids = 0u;
        for (uint32_t e = 0; e < n_init_exits; e++) {
            init_ids[n_init_ids++] = pg_add_node(&g, &init_exits[e], 0u, 0u, 0u, &goal);
        }
        init_id = (n_init_ids > 0u) ? init_ids[0] : top_id;

        bool need_retry = false;

        /* Layer 1 IDs collected after Phase 0 (+ P1_loop) closes (or {init_id} in ALL_STEPS). */
        uint32_t *cur_layer = NULL;
        uint32_t  cur_len = 0u, cur_cap = 0u;
        uint32_t  p1_loop_start = 0u, p1_loop_end = 0u;

        uint32_t dead_l1_nodes = 0u;
        uint32_t loaded_start_d = (clock_mode == CERT_CLOCK_AFTER_START) ? 1u : 0u;
        if (clock_mode == CERT_CLOCK_AFTER_START && load_p0_path) {
            FILE *cf = fopen(load_p0_path, "rb");
            if (!cf) { fprintf(stderr, "cannot open --load-p0 %s\n", load_p0_path); return 1; }
            char cmagic[8];
            PartKey ckpt_pk;
            uint32_t hdr_u[8] = {0};
            if (fread(cmagic, 1, 8, cf) != 8 ||
                (memcmp(cmagic, "RP0CKPT1", 8) != 0 && memcmp(cmagic, "RP0CKPT2", 8) != 0) ||
                fread(&ckpt_pk, sizeof(ckpt_pk), 1, cf) != 1) {
                fprintf(stderr, "corrupt --load-p0 header\n");
                fclose(cf);
                return 1;
            }
            size_t nh = (memcmp(cmagic, "RP0CKPT2", 8) == 0) ? 8u : 7u;
            if (fread(hdr_u, sizeof(uint32_t), nh, cf) != nh) {
                fprintf(stderr, "corrupt --load-p0 counts\n");
                fclose(cf);
                return 1;
            }
            if (nh == 8u) loaded_start_d = hdr_u[7];
            if (retry == 0u) pk = ckpt_pk;
            init_id = hdr_u[0];
            p0_count = hdr_u[1];
            p1_loop_start = hdr_u[2];
            p1_loop_end = hdr_u[3];
            g.n_nodes = hdr_u[4];
            g.cap_nodes = g.n_nodes;
            g.nodes = (PNode *)realloc(g.nodes, (size_t)g.cap_nodes * sizeof(PNode));
            g.n_edges = hdr_u[5];
            g.cap_edges = g.n_edges ? g.n_edges : 1024u;
            g.edges = (PEdge *)realloc(g.edges, (size_t)g.cap_edges * sizeof(PEdge));
            cur_len = hdr_u[6];
            cur_cap = cur_len ? cur_len : 16u;
            cur_layer = (uint32_t *)malloc((size_t)cur_cap * sizeof(uint32_t));
            if (fread(g.nodes, sizeof(PNode), g.n_nodes, cf) != g.n_nodes ||
                (g.n_edges > 0u && fread(g.edges, sizeof(PEdge), g.n_edges, cf) != g.n_edges) ||
                (cur_len > 0u && fread(cur_layer, sizeof(uint32_t), cur_len, cf) != cur_len)) {
                fprintf(stderr, "corrupt --load-p0 body\n");
                fclose(cf);
                return 1;
            }
            fclose(cf);
            /* Re-evaluate goal_at_state for current --goal (allows reusing P0 across goals). */
            for (uint32_t i = 1u; i < g.n_nodes; i++) {
                g.nodes[i].goal_at_state = goal_may_hold(&g.nodes[i].st, &goal) ? 1u : 0u;
            }
            if (use_p1_pk && cur_len > 0u && loaded_start_d == 1u) {
                /* Re-join Layer 1 under p1_pk and remap incoming edges so dead demo leftovers collapse! */
                uint32_t old_n = g.n_nodes;
                uint32_t *remap = (uint32_t *)calloc(old_n, sizeof(uint32_t));
                KeyMap rmap;
                km_init(&rmap, 65536u);
                uint32_t *new_l1 = NULL;
                uint32_t new_len = 0u, new_cap = 0u;
                for (uint32_t i = 0; i < cur_len; i++) {
                    uint32_t oid = cur_layer[i];
                    AbsState st_copy = g.nodes[oid].st;
                    uint32_t oparent = g.nodes[oid].parent;
                    uint64_t kh = pk_hash(&st_copy, &p1_pk);
                    int32_t ex = km_find_key(&rmap, &g, &st_copy, &p1_pk, kh);
                    uint32_t nid;
                    if (ex < 0) {
                        nid = pg_add_node(&g, &st_copy, 1u, 1u, oparent, &goal);
                        km_put(&rmap, kh, nid);
                        if (new_len >= new_cap) {
                            new_cap = new_cap ? new_cap * 2u : 256u;
                            new_l1 = (uint32_t *)realloc(new_l1, new_cap * sizeof(uint32_t));
                        }
                        new_l1[new_len++] = nid;
                    } else {
                        nid = (uint32_t)ex;
                        if (!state_subset(&st_copy, &g.nodes[nid].st)) {
                            AbsState joined;
                            state_join(&joined, &g.nodes[nid].st, &st_copy);
                            g.nodes[nid].st = joined;
                            g.nodes[nid].was_joined = 1u;
                            g.nodes[nid].goal_at_state = goal_may_hold(&joined, &goal) ? 1u : 0u;
                        }
                    }
                    remap[oid] = nid;
                    g.nodes[oid].expanded = 0u;
                }
                for (uint32_t ei = 0; ei < g.n_edges; ei++) {
                    uint32_t to = g.edges[ei].to;
                    if (to < old_n && remap[to] != 0u) g.edges[ei].to = remap[to];
                }
                dead_l1_nodes = cur_len;
                free(remap);
                km_free(&rmap);
                free(cur_layer);
                cur_layer = new_l1;
                cur_len = new_len;
                cur_cap = new_cap;
            }
            printf("PHASE0_LOADED from=%s members=%u p1_loop=%u layer1=%u (remerged=%u) edges=%u key_len=%u time=%.3fs\n",
                   load_p0_path, p0_count, p1_loop_end - p1_loop_start - dead_l1_nodes, cur_len,
                   dead_l1_nodes, g.n_edges, use_p1_pk ? p1_pk.len : pk.len, pc_wall_s() - t0);
        } else if (clock_mode == CERT_CLOCK_AFTER_START) {
            /* ---- PHASE 0: Chaotic fixpoint on no-Start (cost 0) ---- */
            KeyMap p0_map;
            km_init(&p0_map, 131072u);

            uint32_t p0_steps = 0u;
            bool p0_failed = false;
            uint32_t batch_ids[256];
            LayerNodeRes batch_res[256];

            if (load_p0_cert && retry == 0u) {
                AbsCertHeader lhdr;
                AbsCertRecord *lrecs = NULL;
                char lerr[256];
                if (!cert_read_file(load_p0_cert, &lhdr, &lrecs, lerr, sizeof(lerr))) {
                    fprintf(stderr, "cannot load --load-p0-cert %s: %s\n", load_p0_cert, lerr);
                    km_free(&p0_map);
                    return 1;
                }
                /* Replace init_id with all phase-0 non-Top records from the verified cert. */
                g.n_nodes = 1u; /* keep only top_id = 0 */
                init_id = 1u;
                for (uint32_t ri = 0; ri < lhdr.n_members; ri++) {
                    if (lrecs[ri].state.is_top || lrecs[ri].phase != 0u) continue;
                    uint32_t nid = pg_add_node(&g, &lrecs[ri].state, 0u, 0u, 0u, &goal);
                    km_put(&p0_map, pk_hash(&g.nodes[nid].st, &pk), nid);
                    if (ri == lhdr.init_index) init_id = nid;
                }
                free(lrecs);
                printf("PHASE0_SEEDED_FROM_CERT path=%s members=%u init_id=%u time=%.3fs\n",
                       load_p0_cert, g.n_nodes - 1u, init_id, pc_wall_s() - t0);
            } else {
            uint32_t q_cap = 65536u;
            uint32_t *p0_q = (uint32_t *)malloc(q_cap * sizeof(uint32_t));
            uint32_t q_head = 0u, q_tail = 0u;
            for (uint32_t e = 0; e < n_init_ids; e++) {
                uint32_t iid = init_ids[e];
                km_put(&p0_map, pk_hash(&g.nodes[iid].st, &pk), iid);
                p0_q[q_tail++] = iid;
                g.nodes[iid].in_queue = 1u;
            }

            while (q_head != q_tail && !need_retry) {
                if (pc_wall_s() - t0 > max_seconds) { hit_limit = true; break; }
                uint32_t bcnt = 0u;
                while (q_head != q_tail && bcnt < 256u) {
                    uint32_t uid = p0_q[q_head];
                    q_head = (q_head + 1u) % q_cap;
                    g.nodes[uid].in_queue = 0u;
                    batch_ids[bcnt++] = uid;
                }
                int use_t = (bcnt >= 8u) ? threads : 1;
                LayerWorker pw[4];
                pthread_t ptids[4];
                for (int t = 0; t < use_t; t++) {
                    pw[t].rom = &rom;
                    pw[t].g = &g;
                    pw[t].layer_ids = batch_ids;
                    pw[t].lo = (bcnt * (uint32_t)t) / (uint32_t)use_t;
                    pw[t].hi = (bcnt * (uint32_t)(t + 1)) / (uint32_t)use_t;
                    pw[t].pad0 = p_nostart;
                    pw[t].pad1 = p_nostart;
                    pw[t].keep = use_keep ? &keep : NULL;
                    pw[t].cfg = cfg;
                    pw[t].out = batch_res;
                    if (use_t == 1) layer_worker_fn(&pw[0]);
                    else pthread_create(&ptids[t], NULL, layer_worker_fn, &pw[t]);
                }
                if (use_t > 1) {
                    for (int t = 0; t < use_t; t++) pthread_join(ptids[t], NULL);
                }

                for (uint32_t bi = 0; bi < bcnt; bi++) {
                    LayerNodeRes *r = &batch_res[bi];
                    uint32_t uid = r->node_id;
                    p0_steps++;
                    if ((p0_steps % 25000u) == 0u) {
                        uint32_t qlen = (q_tail >= q_head) ? (q_tail - q_head) : (q_cap - q_head + q_tail);
                        printf("  P0 progress: steps=%u members=%u queue=%u time=%.1fs\n",
                               p0_steps, g.n_nodes - 1u, qlen, pc_wall_s() - t0);
                    }
                    if (need_retry || hit_limit || p0_failed) {
                        free(r->exits);
                        continue;
                    }
                    if (r->has_unsafe || r->gave_up) {
                        if (r->has_unsafe) total_unsafes++; else total_giveups++;
                        if (retry < max_retries) {
                            StepResult fake;
                            step_result_clear(&fake);
                            fake.gave_up = r->gave_up;
                            fake.has_unsafe = r->has_unsafe;
                            fake.giveup_reason = r->giveup_reason;
                            fake.unsafe_reason = r->unsafe_reason;
                            fake.giveup_pc = r->fail_pc;
                            fake.giveup_opcode = r->fail_opcode;
                            fake.giveup_src_addr = r->giveup_src_addr;
                            uint16_t added[4];
                            uint32_t na = refine_key_any(
                                &rom, &g, uid, p_nostart, p_nostart,
                                use_keep ? &keep : NULL, &cfg, &fake, &pk, added);
                            if (na > 0u) {
                                printf("AUTO_KEY retry=%u (phase 0 no-Start, uid=%u, %s @ $%04X op=$%02X): added",
                                       retry + 1u, uid,
                                       r->has_unsafe ? unsafe_reason_name(r->unsafe_reason)
                                                     : giveup_reason_name(r->giveup_reason),
                                       r->fail_pc, r->fail_opcode);
                                for (uint32_t k = 0; k < na; k++) {
                                    uint8_t km = pk_mask_of(&pk, added[k]);
                                    if (km == 0xFFu) printf(" $%04X", added[k]);
                                    else printf(" $%04X:%02X", added[k], km);
                                }
                                printf(" (key_len=%u, %.2fs)\n", pk.len, pc_wall_s() - t0);
                                need_retry = true;
                                free(r->exits);
                                continue;
                            }
                        }
                        fprintf(stderr, "PHASE0 FAILED (unrecoverable) uid=%u %s @ $%04X op=$%02X\n",
                                uid,
                                r->has_unsafe ? unsafe_reason_name(r->unsafe_reason)
                                              : giveup_reason_name(r->giveup_reason),
                                r->fail_pc, r->fail_opcode);
                        g.nodes[uid].failed = 1u;
                        p0_failed = true;
                        free(r->exits);
                        continue;
                    }
                    if (r->hit_goal_mid) g.nodes[uid].hit_goal_mid_c0 = 1u;

                    for (uint32_t e = 0; e < r->n_exits; e++) {
                        const AbsState *ex = &r->exits[e];
                        uint64_t kh = pk_hash(ex, &pk);
                        int32_t existing = km_find_key(&p0_map, &g, ex, &pk, kh);
                        if (existing < 0) {
                            if (g.n_nodes >= max_p0_members) {
                                hit_limit = true;
                                break;
                            }
                            uint32_t nid = pg_add_node(&g, ex, 0u, (uint16_t)(g.nodes[uid].depth + 1u), uid, &goal);
                            km_put(&p0_map, kh, nid);
                            if (((q_tail + 1u) % q_cap) == q_head) {
                                uint32_t ncap = q_cap * 2u;
                                uint32_t *nq = (uint32_t *)malloc(ncap * sizeof(uint32_t));
                                uint32_t cnt = 0u;
                                for (uint32_t qi = q_head; qi != q_tail; qi = (qi + 1u) % q_cap) nq[cnt++] = p0_q[qi];
                                free(p0_q);
                                p0_q = nq; q_head = 0u; q_tail = cnt; q_cap = ncap;
                            }
                            p0_q[q_tail] = nid;
                            q_tail = (q_tail + 1u) % q_cap;
                            g.nodes[nid].in_queue = 1u;
                        } else {
                            uint32_t vid = (uint32_t)existing;
                            if (!state_subset(ex, &g.nodes[vid].st)) {
                                AbsState joined;
                                state_join(&joined, &g.nodes[vid].st, ex);
                                g.nodes[vid].st = joined;
                                g.nodes[vid].was_joined = 1u;
                                g.nodes[vid].goal_at_state = goal_may_hold(&joined, &goal) ? 1u : 0u;
                                if (!g.nodes[vid].in_queue) {
                                    if (((q_tail + 1u) % q_cap) == q_head) {
                                        uint32_t ncap = q_cap * 2u;
                                        uint32_t *nq = (uint32_t *)malloc(ncap * sizeof(uint32_t));
                                        uint32_t cnt = 0u;
                                        for (uint32_t qi = q_head; qi != q_tail; qi = (qi + 1u) % q_cap) nq[cnt++] = p0_q[qi];
                                        free(p0_q);
                                        p0_q = nq; q_head = 0u; q_tail = cnt; q_cap = ncap;
                                    }
                                    p0_q[q_tail] = vid;
                                    q_tail = (q_tail + 1u) % q_cap;
                                    g.nodes[vid].in_queue = 1u;
                                }
                            }
                        }
                    }
                    free(r->exits);
                }
                if (hit_limit || p0_failed) break;
            }
            free(p0_q);
            } /* end else (!load_p0_cert) */

            if (need_retry) {
                km_free(&p0_map);
                continue;
            }
            if (hit_limit || p0_failed) {
                printf("PHASE0_STOPPED members=%u steps=%u failed=%d limit=%d (%.2fs)\n",
                       g.n_nodes - 1u, p0_steps, p0_failed ? 1 : 0, hit_limit ? 1 : 0, pc_wall_s() - t0);
                uint32_t p0_n = g.n_nodes - 1u;
                uint32_t *ids = (uint32_t *)malloc(p0_n * sizeof(uint32_t));
                uint32_t max_d = 0;
                for (uint32_t ii = 0; ii < p0_n; ii++) {
                    uint32_t id = ii + 1u;
                    ids[ii] = id;
                    if (g.nodes[id].depth > max_d) max_d = g.nodes[id].depth;
                }
                printf("  Phase0 breakdown: members=%u max_depth=%u\n", p0_n, max_d);
                if (watch.len > 0u) {
                    uint32_t shown = 0u;
                    for (uint32_t ii = 0; ii < p0_n && shown < 12u; ii++) {
                        uint32_t id = ii + 1u;
                        printf("    uid=%u d=%u", id, g.nodes[id].depth);
                        watch_list_print_abs(&watch, &g.nodes[id].st);
                        printf("\n");
                        shown++;
                    }
                }
                analyze_layer_diffs(&g, ids, p0_n, &pk, 0u);
                free(ids);
                km_free(&p0_map);
                break;
            }

            p0_count = g.n_nodes - 1u; /* excluding Top */
            printf("  P0 fixpoint closed: p0_count=%u steps=%u time=%.1fs; running Cube 0/1 pass...\n",
                   p0_count, p0_steps, pc_wall_s() - t0);
            /* Final pass over all Phase-0 nodes (parallelized in batches of 256):
             *   - cube 0 (no-Start): record final Phase-0 edges.
             *   - cube 1 & 2 (P1/P2 Start):
             *       * exits whose PartKey is still in p0_map (Start ignored by program)
             *         go into p1_loop (phase-1 chaotic fixpoint under (Top, Top)),
             *       * exits whose PartKey leaves p0_map go into Layer 1! */
            KeyMap p1_loop_map;
            km_init(&p1_loop_map, 65536u);
            KeyMap l1_map;
            km_init(&l1_map, 65536u);

            uint32_t lq_cap = 65536u;
            uint32_t *p1_q = (uint32_t *)malloc(lq_cap * sizeof(uint32_t));
            uint32_t lq_head = 0u, lq_tail = 0u;
            p1_loop_start = g.n_nodes;

            Ab cube_p0[2] = { p_nostart, ab_top() };
            Ab cube_p1[2] = { p_nostart, ab_top() };
            for (uint32_t base = 1u; base <= p0_count && !need_retry; base += 256u) {
                uint32_t bcnt = p0_count - base + 1u;
                if (bcnt > 256u) bcnt = 256u;
                for (uint32_t bi = 0; bi < bcnt; bi++) {
                    batch_ids[bi] = base + bi;
                    g.nodes[base + bi].expanded = 1u;
                }
                for (int ci = 0; ci < 2 && !need_retry; ci++) {
                    int use_t = (bcnt >= 8u) ? threads : 1;
                    LayerWorker pw[4];
                    pthread_t ptids[4];
                    for (int t = 0; t < use_t; t++) {
                        pw[t].rom = &rom;
                        pw[t].g = &g;
                        pw[t].layer_ids = batch_ids;
                        pw[t].lo = (bcnt * (uint32_t)t) / (uint32_t)use_t;
                        pw[t].hi = (bcnt * (uint32_t)(t + 1)) / (uint32_t)use_t;
                        pw[t].pad0 = cube_p0[ci];
                        pw[t].pad1 = cube_p1[ci];
                        pw[t].keep = use_keep ? &keep : NULL;
                        pw[t].cfg = cfg;
                        pw[t].out = batch_res;
                        if (use_t == 1) layer_worker_fn(&pw[0]);
                        else pthread_create(&ptids[t], NULL, layer_worker_fn, &pw[t]);
                    }
                    if (use_t > 1) {
                        for (int t = 0; t < use_t; t++) pthread_join(ptids[t], NULL);
                    }
                    for (uint32_t bi = 0; bi < bcnt; bi++) {
                        LayerNodeRes *r = &batch_res[bi];
                        uint32_t uid = r->node_id;
                        if (need_retry || g.nodes[uid].failed) {
                            free(r->exits);
                            continue;
                        }
                        if (r->has_unsafe || r->gave_up) {
                            if (r->has_unsafe) total_unsafes++; else total_giveups++;
                            if (ci > 0 && retry < max_retries) {
                                StepResult fake;
                                step_result_clear(&fake);
                                fake.gave_up = r->gave_up;
                                fake.has_unsafe = r->has_unsafe;
                                fake.giveup_reason = r->giveup_reason;
                                fake.unsafe_reason = r->unsafe_reason;
                                fake.giveup_pc = r->fail_pc;
                                fake.giveup_opcode = r->fail_opcode;
                                fake.giveup_src_addr = r->giveup_src_addr;
                                uint16_t added[4];
                                uint32_t na = refine_key_any(
                                    &rom, &g, uid, cube_p0[ci], cube_p1[ci],
                                    use_keep ? &keep : NULL, &cfg, &fake, &pk, added);
                                if (na > 0u) {
                                    printf("AUTO_KEY retry=%u (phase 0 Start cube %d, uid=%u, %s @ $%04X op=$%02X): added",
                                           retry + 1u, ci, uid,
                                           r->has_unsafe ? unsafe_reason_name(r->unsafe_reason)
                                                         : giveup_reason_name(r->giveup_reason),
                                           r->fail_pc, r->fail_opcode);
                                    for (uint32_t k = 0; k < na; k++) {
                                        uint8_t km = pk_mask_of(&pk, added[k]);
                                        if (km == 0xFFu) printf(" $%04X", added[k]);
                                        else printf(" $%04X:%02X", added[k], km);
                                    }
                                    printf(" (key_len=%u, %.2fs)\n", pk.len, pc_wall_s() - t0);
                                    need_retry = true;
                                    free(r->exits);
                                    continue;
                                }
                            }
                            g.nodes[uid].failed = 1u;
                            free(r->exits);
                            continue;
                        }
                        if (ci == 0) {
                            if (r->hit_goal_mid) g.nodes[uid].hit_goal_mid_c0 = 1u;
                            for (uint32_t e = 0; e < r->n_exits; e++) {
                                uint64_t kh = pk_hash(&r->exits[e], &pk);
                                int32_t vid = km_find_key(&p0_map, &g, &r->exits[e], &pk, kh);
                                if (vid < 0 || !state_subset(&r->exits[e], &g.nodes[vid].st)) {
                                    fprintf(stderr, "INTERNAL: phase 0 not closed at uid=%u!\n", uid);
                                    g.nodes[uid].failed = 1u;
                                } else {
                                    pg_add_edge(&g, uid, (uint32_t)vid, 0u);
                                }
                            }
                        } else {
                            if (r->hit_goal_mid) g.nodes[uid].hit_goal_mid_c1 = 1u;
                            for (uint32_t e = 0; e < r->n_exits; e++) {
                                const AbsState *ex = &r->exits[e];
                                if (goal_may_hold(ex, &goal)) {
                                    pg_add_edge(&g, uid, top_id, 1u);
                                    continue;
                                }
                                uint64_t pkh = pk_hash(ex, &pk);
                                int32_t p0_match = km_find_key(&p0_map, &g, ex, &pk, pkh);
                                if (p0_match >= 0 && state_subset(ex, &g.nodes[p0_match].st)) {
                                    /* Covered directly by existing phase-0 member (Finding 3 2-cube proof!). */
                                    pg_add_edge(&g, uid, (uint32_t)p0_match, 1u);
                                } else if (p0_match >= 0) {
                                    int32_t ex_l = km_find_key(&p1_loop_map, &g, ex, &pk, pkh);
                                    uint32_t vid;
                                    if (ex_l < 0) {
                                        vid = pg_add_node(&g, ex, 1u, 1u, uid, &goal);
                                        km_put(&p1_loop_map, pkh, vid);
                                        if (((lq_tail + 1u) % lq_cap) == lq_head) {
                                            uint32_t ncap = lq_cap * 2u;
                                            uint32_t *nq = (uint32_t *)malloc(ncap * sizeof(uint32_t));
                                            uint32_t cnt = 0u;
                                            for (uint32_t qi = lq_head; qi != lq_tail; qi = (qi + 1u) % lq_cap) nq[cnt++] = p1_q[qi];
                                            free(p1_q);
                                            p1_q = nq; lq_head = 0u; lq_tail = cnt; lq_cap = ncap;
                                        }
                                        p1_q[lq_tail] = vid;
                                        lq_tail = (lq_tail + 1u) % lq_cap;
                                        g.nodes[vid].in_queue = 1u;
                                    } else {
                                        vid = (uint32_t)ex_l;
                                        if (!state_subset(ex, &g.nodes[vid].st)) {
                                            AbsState joined;
                                            state_join(&joined, &g.nodes[vid].st, ex);
                                            g.nodes[vid].st = joined;
                                            g.nodes[vid].was_joined = 1u;
                                            g.nodes[vid].goal_at_state = goal_may_hold(&joined, &goal) ? 1u : 0u;
                                            if (!g.nodes[vid].in_queue) {
                                                if (((lq_tail + 1u) % lq_cap) == lq_head) {
                                                    uint32_t ncap = lq_cap * 2u;
                                                    uint32_t *nq = (uint32_t *)malloc(ncap * sizeof(uint32_t));
                                                    uint32_t cnt = 0u;
                                                    for (uint32_t qi = lq_head; qi != lq_tail; qi = (qi + 1u) % lq_cap) nq[cnt++] = p1_q[qi];
                                                    free(p1_q);
                                                    p1_q = nq; lq_head = 0u; lq_tail = cnt; lq_cap = ncap;
                                                }
                                                p1_q[lq_tail] = vid;
                                                lq_tail = (lq_tail + 1u) % lq_cap;
                                                g.nodes[vid].in_queue = 1u;
                                            }
                                        }
                                    }
                                    pg_add_edge(&g, uid, vid, 1u);
                                } else {
                                    const PartKey *l1_pk = use_p1_pk ? &p1_pk : &pk;
                                    uint64_t kh = no_p1_join ? state_hash(ex) : pk_hash(ex, l1_pk);
                                    int32_t existing = no_p1_join ? km_find_exact(&l1_map, &g, ex, kh)
                                                                  : km_find_key(&l1_map, &g, ex, l1_pk, kh);
                                    uint32_t vid;
                                    if (existing < 0) {
                                        vid = pg_add_node(&g, ex, 1u, 1u, uid, &goal);
                                        km_put(&l1_map, kh, vid);
                                        if (cur_len >= cur_cap) {
                                            cur_cap = cur_cap ? cur_cap * 2u : 256u;
                                            cur_layer = (uint32_t *)realloc(cur_layer, cur_cap * sizeof(uint32_t));
                                        }
                                        cur_layer[cur_len++] = vid;
                                    } else {
                                        vid = (uint32_t)existing;
                                        if (!no_p1_join && !state_subset(ex, &g.nodes[vid].st)) {
                                            AbsState joined;
                                            state_join(&joined, &g.nodes[vid].st, ex);
                                            g.nodes[vid].st = joined;
                                            g.nodes[vid].was_joined = 1u;
                                            g.nodes[vid].goal_at_state = goal_may_hold(&joined, &goal) ? 1u : 0u;
                                        }
                                    }
                                    pg_add_edge(&g, uid, vid, 1u);
                                }
                            }
                        }
                        free(r->exits);
                    }
                }
            }

            /* Close p1_loop chaotic fixpoint under (Top, Top) for all pre-Start-key exits! */
            uint32_t p1l_steps = 0u;
            bool p1l_failed = false;
            while (lq_head != lq_tail && !need_retry && !p1l_failed && !hit_limit) {
                if (pc_wall_s() - t0 > max_seconds) { hit_limit = true; break; }
                uint32_t bcnt = 0u;
                while (lq_head != lq_tail && bcnt < 256u) {
                    uint32_t uid = p1_q[lq_head];
                    lq_head = (lq_head + 1u) % lq_cap;
                    g.nodes[uid].in_queue = 0u;
                    batch_ids[bcnt++] = uid;
                }
                int use_t = (bcnt >= 8u) ? threads : 1;
                LayerWorker pw[4];
                pthread_t ptids[4];
                for (int t = 0; t < use_t; t++) {
                    pw[t].rom = &rom;
                    pw[t].g = &g;
                    pw[t].layer_ids = batch_ids;
                    pw[t].lo = (bcnt * (uint32_t)t) / (uint32_t)use_t;
                    pw[t].hi = (bcnt * (uint32_t)(t + 1)) / (uint32_t)use_t;
                    pw[t].pad0 = ab_top();
                    pw[t].pad1 = ab_top();
                    pw[t].keep = use_keep ? &keep : NULL;
                    pw[t].cfg = cfg;
                    pw[t].out = batch_res;
                    if (use_t == 1) layer_worker_fn(&pw[0]);
                    else pthread_create(&ptids[t], NULL, layer_worker_fn, &pw[t]);
                }
                if (use_t > 1) {
                    for (int t = 0; t < use_t; t++) pthread_join(ptids[t], NULL);
                }
                for (uint32_t bi = 0; bi < bcnt; bi++) {
                    LayerNodeRes *r = &batch_res[bi];
                    uint32_t uid = r->node_id;
                    p1l_steps++;
                    if (need_retry || hit_limit || p1l_failed) {
                        free(r->exits);
                        continue;
                    }
                    if (r->has_unsafe || r->gave_up) {
                        if (r->has_unsafe) total_unsafes++; else total_giveups++;
                        if (retry < max_retries) {
                            StepResult fake;
                            step_result_clear(&fake);
                            fake.gave_up = r->gave_up;
                            fake.has_unsafe = r->has_unsafe;
                            fake.giveup_reason = r->giveup_reason;
                            fake.unsafe_reason = r->unsafe_reason;
                            fake.giveup_pc = r->fail_pc;
                            fake.giveup_opcode = r->fail_opcode;
                            fake.giveup_src_addr = r->giveup_src_addr;
                            uint16_t added[4];
                            uint32_t na = refine_key_any(
                                &rom, &g, uid, ab_top(), ab_top(),
                                use_keep ? &keep : NULL, &cfg, &fake, &pk, added);
                            if (na > 0u) {
                                printf("AUTO_KEY retry=%u (p1_loop, uid=%u, %s @ $%04X op=$%02X): added",
                                       retry + 1u, uid,
                                       r->has_unsafe ? unsafe_reason_name(r->unsafe_reason)
                                                     : giveup_reason_name(r->giveup_reason),
                                       r->fail_pc, r->fail_opcode);
                                for (uint32_t k = 0; k < na; k++) {
                                    uint8_t km = pk_mask_of(&pk, added[k]);
                                    if (km == 0xFFu) printf(" $%04X", added[k]);
                                    else printf(" $%04X:%02X", added[k], km);
                                }
                                printf(" (key_len=%u, %.2fs)\n", pk.len, pc_wall_s() - t0);
                                need_retry = true;
                                free(r->exits);
                                continue;
                            }
                        }
                        g.nodes[uid].failed = 1u;
                        p1l_failed = true;
                        free(r->exits);
                        continue;
                    }
                    for (uint32_t e = 0; e < r->n_exits; e++) {
                        const AbsState *ex = &r->exits[e];
                        if (goal_may_hold(ex, &goal)) continue;
                        uint64_t pkh = pk_hash(ex, &pk);
                        if (km_find_key(&p0_map, &g, ex, &pk, pkh) >= 0) {
                            int32_t ex_l = km_find_key(&p1_loop_map, &g, ex, &pk, pkh);
                            if (ex_l < 0) {
                                if (g.n_nodes >= max_members) { hit_limit = true; break; }
                                uint32_t vid = pg_add_node(&g, ex, 1u, 1u, uid, &goal);
                                km_put(&p1_loop_map, pkh, vid);
                                if (((lq_tail + 1u) % lq_cap) == lq_head) {
                                    uint32_t ncap = lq_cap * 2u;
                                    uint32_t *nq = (uint32_t *)malloc(ncap * sizeof(uint32_t));
                                    uint32_t cnt = 0u;
                                    for (uint32_t qi = lq_head; qi != lq_tail; qi = (qi + 1u) % lq_cap) nq[cnt++] = p1_q[qi];
                                    free(p1_q);
                                    p1_q = nq; lq_head = 0u; lq_tail = cnt; lq_cap = ncap;
                                }
                                p1_q[lq_tail] = vid;
                                lq_tail = (lq_tail + 1u) % lq_cap;
                                g.nodes[vid].in_queue = 1u;
                            } else {
                                uint32_t vid = (uint32_t)ex_l;
                                if (!state_subset(ex, &g.nodes[vid].st)) {
                                    AbsState joined;
                                    state_join(&joined, &g.nodes[vid].st, ex);
                                    g.nodes[vid].st = joined;
                                    g.nodes[vid].was_joined = 1u;
                                    g.nodes[vid].goal_at_state = goal_may_hold(&joined, &goal) ? 1u : 0u;
                                    if (!g.nodes[vid].in_queue) {
                                        if (((lq_tail + 1u) % lq_cap) == lq_head) {
                                            uint32_t ncap = lq_cap * 2u;
                                            uint32_t *nq = (uint32_t *)malloc(ncap * sizeof(uint32_t));
                                            uint32_t cnt = 0u;
                                            for (uint32_t qi = lq_head; qi != lq_tail; qi = (qi + 1u) % lq_cap) nq[cnt++] = p1_q[qi];
                                            free(p1_q);
                                            p1_q = nq; lq_head = 0u; lq_tail = cnt; lq_cap = ncap;
                                        }
                                        p1_q[lq_tail] = vid;
                                        lq_tail = (lq_tail + 1u) % lq_cap;
                                        g.nodes[vid].in_queue = 1u;
                                    }
                                }
                            }
                        }
                    }
                    free(r->exits);
                }
            }
            free(p1_q);
            p1_loop_end = g.n_nodes;

            /* Record final edges from all p1_loop nodes (either within p1_loop or into Layer 1)! */
            if (!need_retry && !p1l_failed && !hit_limit && p1_loop_end > p1_loop_start) {
                uint32_t *p1l_ids = (uint32_t *)malloc((p1_loop_end - p1_loop_start) * sizeof(uint32_t));
                uint32_t n_p1l = 0u;
                for (uint32_t id = p1_loop_start; id < p1_loop_end; id++) {
                    if (g.nodes[id].phase == 1u && g.nodes[id].depth == 1u &&
                        km_find_key(&p0_map, &g, &g.nodes[id].st, &pk, pk_hash(&g.nodes[id].st, &pk)) >= 0) {
                        p1l_ids[n_p1l++] = id;
                    }
                }
                for (uint32_t base = 0u; base < n_p1l; base += 256u) {
                    uint32_t bcnt = n_p1l - base;
                    if (bcnt > 256u) bcnt = 256u;
                    for (uint32_t bi = 0; bi < bcnt; bi++) {
                        batch_ids[bi] = p1l_ids[base + bi];
                        g.nodes[batch_ids[bi]].expanded = 1u;
                    }
                    int use_t = (bcnt >= 8u) ? threads : 1;
                    LayerWorker pw[4];
                    pthread_t ptids[4];
                    for (int t = 0; t < use_t; t++) {
                        pw[t].rom = &rom;
                        pw[t].g = &g;
                        pw[t].layer_ids = batch_ids;
                        pw[t].lo = (bcnt * (uint32_t)t) / (uint32_t)use_t;
                        pw[t].hi = (bcnt * (uint32_t)(t + 1)) / (uint32_t)use_t;
                        pw[t].pad0 = ab_top();
                        pw[t].pad1 = ab_top();
                        pw[t].keep = use_keep ? &keep : NULL;
                        pw[t].cfg = cfg;
                        pw[t].out = batch_res;
                        if (use_t == 1) layer_worker_fn(&pw[0]);
                        else pthread_create(&ptids[t], NULL, layer_worker_fn, &pw[t]);
                    }
                    if (use_t > 1) {
                        for (int t = 0; t < use_t; t++) pthread_join(ptids[t], NULL);
                    }
                    for (uint32_t bi = 0; bi < bcnt; bi++) {
                        LayerNodeRes *r = &batch_res[bi];
                        uint32_t uid = r->node_id;
                        if (r->has_unsafe || r->gave_up) {
                            g.nodes[uid].failed = 1u;
                            free(r->exits);
                            continue;
                        }
                        if (r->hit_goal_mid) g.nodes[uid].hit_goal_mid_c1 = 1u;
                        for (uint32_t e = 0; e < r->n_exits; e++) {
                            const AbsState *ex = &r->exits[e];
                            if (goal_may_hold(ex, &goal)) {
                                pg_add_edge(&g, uid, top_id, 1u);
                                continue;
                            }
                            uint64_t pkh = pk_hash(ex, &pk);
                            int32_t ex_l = km_find_key(&p1_loop_map, &g, ex, &pk, pkh);
                            if (ex_l >= 0 && state_subset(ex, &g.nodes[ex_l].st)) {
                                pg_add_edge(&g, uid, (uint32_t)ex_l, 1u);
                                continue;
                            }
                            const PartKey *l1_pk = use_p1_pk ? &p1_pk : &pk;
                            uint64_t kh = no_p1_join ? state_hash(ex) : pk_hash(ex, l1_pk);
                            int32_t existing = no_p1_join ? km_find_exact(&l1_map, &g, ex, kh)
                                                          : km_find_key(&l1_map, &g, ex, l1_pk, kh);
                            uint32_t vid;
                            if (existing < 0) {
                                vid = pg_add_node(&g, ex, 1u, 1u, uid, &goal);
                                km_put(&l1_map, kh, vid);
                                if (cur_len >= cur_cap) {
                                    cur_cap = cur_cap ? cur_cap * 2u : 256u;
                                    cur_layer = (uint32_t *)realloc(cur_layer, cur_cap * sizeof(uint32_t));
                                }
                                cur_layer[cur_len++] = vid;
                            } else {
                                vid = (uint32_t)existing;
                                if (!no_p1_join && !state_subset(ex, &g.nodes[vid].st)) {
                                    AbsState joined;
                                    state_join(&joined, &g.nodes[vid].st, ex);
                                    g.nodes[vid].st = joined;
                                    g.nodes[vid].was_joined = 1u;
                                    g.nodes[vid].goal_at_state = goal_may_hold(&joined, &goal) ? 1u : 0u;
                                }
                            }
                            pg_add_edge(&g, uid, vid, 1u);
                        }
                        free(r->exits);
                    }
                }
                free(p1l_ids);
            }

            km_free(&p0_map);
            km_free(&p1_loop_map);
            km_free(&l1_map);
            if (need_retry) {
                free(cur_layer);
                continue;
            }
            printf("PHASE0_CLOSED members=%u p0_steps=%u p1_loop=%u p1l_steps=%u key_len=%u layer1=%u time=%.3fs\n",
                   p0_count, p0_steps, p1_loop_end - p1_loop_start, p1l_steps, pk.len, cur_len, pc_wall_s() - t0);
            if (save_p0_path && !hit_limit && !p1l_failed) {
                FILE *cf = fopen(save_p0_path, "wb");
                if (cf) {
                    uint32_t hdr_u[7] = {
                        init_id, p0_count, p1_loop_start, p1_loop_end,
                        g.n_nodes, g.n_edges, cur_len
                    };
                    fwrite("RP0CKPT1", 1, 8, cf);
                    fwrite(&pk, sizeof(pk), 1, cf);
                    fwrite(hdr_u, sizeof(uint32_t), 7, cf);
                    fwrite(g.nodes, sizeof(PNode), g.n_nodes, cf);
                    if (g.n_edges > 0u) fwrite(g.edges, sizeof(PEdge), g.n_edges, cf);
                    if (cur_len > 0u) fwrite(cur_layer, sizeof(uint32_t), cur_len, cf);
                    fclose(cf);
                    printf("Saved Phase-0+P1_loop checkpoint to %s\n", save_p0_path);
                }
            }
            if (p0_only || hit_limit || p1l_failed) {
                free(cur_layer);
                break;
            }
        } else {
            /* ALL_STEPS mode: Layer 0 = all post-reset exits. */
            cur_cap = n_init_ids ? n_init_ids : 1u;
            cur_layer = (uint32_t *)malloc((size_t)cur_cap * sizeof(uint32_t));
            for (uint32_t e = 0; e < n_init_ids; e++) {
                cur_layer[cur_len++] = init_ids[e];
            }
        }

        /* ---- PHASE 1: Layered expansion (started, cost 1) ---- */
        PartKey *phase1_pk = use_p1_pk ? &p1_pk : &pk;
        KeyMap prev_p1;
        km_init(&prev_p1, 131072u);
        for (uint32_t id = p1_loop_start; id < p1_loop_end; id++) {
            if (g.nodes[id].phase == 1u && g.nodes[id].expanded) {
                km_put(&prev_p1, pk_hash(&g.nodes[id].st, phase1_pk), id);
            }
        }
        KeyMap next_map;
        km_init(&next_map, 131072u);

        uint32_t start_d = loaded_start_d;
        uint8_t  p1_phase = (clock_mode == CERT_CLOCK_AFTER_START) ? 1u : 0u;

        for (uint32_t d = start_d; d <= max_depth && cur_len > 0u && !need_retry; d++) {
            if (save_depth_path && d == save_depth_val && retry == 0u) {
                FILE *cf = fopen(save_depth_path, "wb");
                if (cf) {
                    uint32_t hdr_u[8] = {
                        init_id, p0_count, p1_loop_start, p1_loop_end,
                        g.n_nodes, g.n_edges, cur_len, d
                    };
                    fwrite("RP0CKPT2", 1, 8, cf);
                    fwrite(&pk, sizeof(pk), 1, cf);
                    fwrite(hdr_u, sizeof(uint32_t), 8, cf);
                    fwrite(g.nodes, sizeof(PNode), g.n_nodes, cf);
                    if (g.n_edges > 0u) fwrite(g.edges, sizeof(PEdge), g.n_edges, cf);
                    if (cur_len > 0u) fwrite(cur_layer, sizeof(uint32_t), cur_len, cf);
                    fclose(cf);
                    printf("Saved depth-%u checkpoint to %s (nodes=%u cur_len=%u)\n",
                           d, save_depth_path, g.n_nodes, cur_len);
                }
            }
            if (pc_wall_s() - t0 > max_seconds) {
                hit_limit = true;
                break;
            }
            if (g.n_nodes - dead_l1_nodes >= max_members) {
                hit_limit = true;
                break;
            }
            if (diff_layer >= 0 && (uint32_t)diff_layer == d) {
                analyze_layer_diffs(&g, cur_layer, cur_len, phase1_pk, d);
            }
            /* Index current layer in prev_p1 so future layers (wait loops) can reuse it. */
            for (uint32_t i = 0; i < cur_len; i++) {
                uint32_t uid = cur_layer[i];
                uint64_t kh = pk_hash(&g.nodes[uid].st, phase1_pk);
                km_put(&prev_p1, kh, uid);
            }

            /* Step all members of cur_layer in parallel across up to 4 threads. */
            LayerNodeRes *lres = (LayerNodeRes *)calloc(cur_len, sizeof(LayerNodeRes));
            int use_t = (cur_len >= 16u) ? threads : 1;
            LayerWorker workers[4];
            pthread_t tids[4];
            for (int t = 0; t < use_t; t++) {
                workers[t].rom = &rom;
                workers[t].g = &g;
                workers[t].layer_ids = cur_layer;
                workers[t].lo = (cur_len * (uint32_t)t) / (uint32_t)use_t;
                workers[t].hi = (cur_len * (uint32_t)(t + 1)) / (uint32_t)use_t;
                workers[t].pad0 = ab_top();
                workers[t].pad1 = ab_top();
                workers[t].keep = (use_keep && d >= keep_from_depth) ? &keep : NULL;
                workers[t].cfg = cfg;
                workers[t].out = lres;
                if (use_t == 1) layer_worker_fn(&workers[0]);
                else pthread_create(&tids[t], NULL, layer_worker_fn, &workers[t]);
            }
            if (use_t > 1) {
                for (int t = 0; t < use_t; t++) pthread_join(tids[t], NULL);
            }

            /* Merge results into Layer d + 1. */
            km_clear(&next_map);
            uint32_t *next_layer = NULL;
            uint32_t  next_len = 0u, next_cap = 0u;
            uint32_t  layer_reused = 0u, layer_giveups = 0u, layer_unsafes = 0u;
            uint32_t  layer_raw_exits = 0u;
            uint32_t  max_branch_one = 0u;

            for (uint32_t i = 0; i < cur_len; i++) {
                LayerNodeRes *r = &lres[i];
                uint32_t uid = r->node_id;
                g.nodes[uid].expanded = 1u;

                    if (r->has_unsafe || r->gave_up) {
                        if (r->has_unsafe) { layer_unsafes++; total_unsafes++; }
                        else { layer_giveups++; total_giveups++; }
                        bool refined = false;
                        if (!need_retry && retry < max_retries) {
                            StepResult fake;
                            step_result_clear(&fake);
                            fake.gave_up = r->gave_up;
                            fake.has_unsafe = r->has_unsafe;
                            fake.giveup_reason = r->giveup_reason;
                            fake.unsafe_reason = r->unsafe_reason;
                            fake.giveup_pc = r->fail_pc;
                            fake.giveup_opcode = r->fail_opcode;
                            fake.giveup_src_addr = r->giveup_src_addr;
                            uint16_t added[4];
                            uint32_t na = refine_key_any(
                                &rom, &g, uid, ab_top(), ab_top(),
                                use_keep ? &keep : NULL, &cfg, &fake, phase1_pk, added);
                            if (na > 0u) {
                                printf("AUTO_KEY retry=%u (phase 1 depth=%u uid=%u, %s @ $%04X op=$%02X): added",
                                       retry + 1u, d, uid,
                                       r->has_unsafe ? unsafe_reason_name(r->unsafe_reason)
                                                     : giveup_reason_name(r->giveup_reason),
                                       r->fail_pc, r->fail_opcode);
                                for (uint32_t k = 0; k < na; k++) {
                                    uint8_t km = pk_mask_of(phase1_pk, added[k]);
                                    if (km == 0xFFu) printf(" $%04X", added[k]);
                                    else printf(" $%04X:%02X", added[k], km);
                                }
                                printf(" (key_len=%u, %.2fs)\n", phase1_pk->len, pc_wall_s() - t0);
                                need_retry = true;
                                refined = true;
                            }
                        }
                        if (!refined && layer_giveups + layer_unsafes <= 4u) {
                            printf("PHASE1_FAIL d=%u uid=%u %s @ $%04X op=$%02X src=$%04X\n",
                                   d, uid,
                                   r->has_unsafe ? unsafe_reason_name(r->unsafe_reason)
                                                 : giveup_reason_name(r->giveup_reason),
                                   r->fail_pc, r->fail_opcode, r->giveup_src_addr);
                            if (layer_giveups + layer_unsafes == 1u) {
                                StepConfig dcfg = cfg;
                                dcfg.track_forks = true;
                                dcfg.max_total_instrs = 500000ull;
                                StepDiag fdiag;
                                step_diag_init(&fdiag);
                                StepResult dres;
                                step_result_init(&dres);
                                abs_step_nmi(&rom, &g.nodes[uid].st, ab_top(), ab_top(),
                                             (use_keep && d >= keep_from_depth) ? &keep : NULL,
                                             &dcfg, &dres, &fdiag);
                                printf("  FAIL_FORKS uid=%u (top fork PCs in 500k instrs, total_forks=%llu):\n",
                                       uid, (unsigned long long)fdiag.total_forks);
                                for (uint32_t fi = 0; fi < fdiag.n_forks && fi < 12u; fi++) {
                                    uint32_t best = fi;
                                    for (uint32_t fj = fi + 1u; fj < fdiag.n_forks; fj++) {
                                        if (fdiag.forks[fj].count > fdiag.forks[best].count) best = fj;
                                    }
                                    DiagEntry tmp = fdiag.forks[fi];
                                    fdiag.forks[fi] = fdiag.forks[best];
                                    fdiag.forks[best] = tmp;
                                    printf("    $%04X op=$%02X count=%llu spawned=%llu val=%02X/%02X src=$%04X\n",
                                           fdiag.forks[fi].pc, fdiag.forks[fi].opcode,
                                           (unsigned long long)fdiag.forks[fi].count,
                                           (unsigned long long)fdiag.forks[fi].spawned,
                                           fdiag.forks[fi].sample_val, fdiag.forks[fi].sample_mask,
                                           fdiag.forks[fi].sample_addr);
                                }
                                step_result_free(&dres);
                            }
                        }
                        g.nodes[uid].failed = 1u;
                        free(r->exits);
                        continue;
                    }
                if (r->hit_goal_mid) g.nodes[uid].hit_goal_mid_c1 = 1u;
                layer_raw_exits += r->n_exits;
                if (r->n_exits > max_branch_one) max_branch_one = r->n_exits;

                for (uint32_t e = 0; e < r->n_exits; e++) {
                    const AbsState *ex = &r->exits[e];
                    if (goal_may_hold(ex, &goal)) {
                        pg_add_edge(&g, uid, top_id, 1u);
                        continue;
                    }
                    /* Check subsumption against earlier Phase-1 layers (closes wait loops). */
                    uint64_t pkh = pk_hash(ex, phase1_pk);
                    int32_t prev_id = km_find_subset(&prev_p1, &g, ex, phase1_pk, pkh);
                    if (prev_id >= 0) {
                        pg_add_edge(&g, uid, (uint32_t)prev_id, 1u);
                        layer_reused++;
                        continue;
                    }
                    uint64_t kh = no_p1_join ? state_hash(ex) : pkh;
                    int32_t existing = no_p1_join ? km_find_exact(&next_map, &g, ex, kh)
                                                  : km_find_key(&next_map, &g, ex, phase1_pk, kh);
                    uint32_t vid;
                    if (existing < 0) {
                        if (g.n_nodes - dead_l1_nodes >= max_members) {
                            hit_limit = true;
                            pg_add_edge(&g, uid, top_id, 1u);
                            continue;
                        }
                        vid = pg_add_node(&g, ex, p1_phase, (uint16_t)(d + 1u), uid, &goal);
                        km_put(&next_map, kh, vid);
                        if (next_len >= next_cap) {
                            next_cap = next_cap ? next_cap * 2u : 256u;
                            next_layer = (uint32_t *)realloc(next_layer, next_cap * sizeof(uint32_t));
                        }
                        next_layer[next_len++] = vid;
                    } else {
                        vid = (uint32_t)existing;
                        if (!no_p1_join && !state_subset(ex, &g.nodes[vid].st)) {
                            AbsState joined;
                            state_join(&joined, &g.nodes[vid].st, ex);
                            g.nodes[vid].st = joined;
                            g.nodes[vid].was_joined = 1u;
                            g.nodes[vid].goal_at_state = goal_may_hold(&joined, &goal) ? 1u : 0u;
                        }
                    }
                    pg_add_edge(&g, uid, vid, 1u);
                }
                free(r->exits);
            }
            free(lres);

            if (!need_retry) {
                if (verbose_branch || (d <= 15u) || (d % 10u == 0u) || next_len > cur_len * 2u ||
                    layer_giveups > 0u || layer_unsafes > 0u || hit_limit) {
                    printf("LAYER d=%u in=%u raw_exits=%u max_br=%u out=%u reused=%u total=%u gu=%u un=%u time=%.2fs\n",
                           d, cur_len, layer_raw_exits, max_branch_one, next_len, layer_reused,
                           g.n_nodes, layer_giveups, layer_unsafes, pc_wall_s() - t0);
                }
                final_depth = d;
            }
            free(cur_layer);
            cur_layer = next_layer;
            cur_len = next_len;
            cur_cap = next_cap;

            if (hit_limit) {
                /* Analyze the last completed layer before stopping if requested with diff_layer == -2. */
                if (diff_layer == -2 && cur_len > 1u) {
                    analyze_layer_diffs(&g, cur_layer, cur_len, phase1_pk, d + 1u);
                }
                break;
            }
            if (layer_giveups > 0u || layer_unsafes > 0u) {
                /* Cannot improve B past a failed layer; stop expanding further. */
                break;
            }
        }
        if (!need_retry && diff_layer == -2 && cur_len > 1u && !hit_limit) {
            analyze_layer_diffs(&g, cur_layer, cur_len, phase1_pk, final_depth + 1u);
        }
        free(cur_layer);
        km_free(&prev_p1);
        km_free(&next_map);

        if (!need_retry) break;
    }

    pk_print("Final partition key", &pk);
    if (use_p1_pk) pk_print("Final Phase-1 key", &p1_pk);
    if (out_key_path) {
        if (pk_save(out_key_path, use_p1_pk ? &p1_pk : &pk)) printf("Saved partition key to %s\n", out_key_path);
    }

    if (p0_only) {
        pg_free(&g);
        step_result_free(&sres);
        return 0;
    }

    /* ---- Backward Bellman-Ford relaxation for exact maximum valid h(m) ---- */
    const uint32_t INF_H = 1000000u;
    for (uint32_t i = 0; i < g.n_nodes; i++) {
        PNode *nd = &g.nodes[i];
        if (nd->st.is_top || nd->goal_at_state || !nd->expanded || nd->failed) {
            nd->h = 0u;
        } else {
            nd->h = INF_H;
            if (nd->hit_goal_mid_c0) nd->h = 0u;
            else if (nd->hit_goal_mid_c1 && nd->h > 1u) nd->h = 1u;
        }
    }
    bool changed = true;
    uint32_t iters = 0;
    while (changed && iters < g.n_nodes + 32u) {
        changed = false;
        iters++;
        /* Reverse pass propagates Phase 1 layers in O(1) passes! */
        for (uint32_t ei = g.n_edges; ei > 0u; ei--) {
            const PEdge *e = &g.edges[ei - 1u];
            uint32_t hv = g.nodes[e->to].h;
            uint32_t cand = (hv >= INF_H) ? INF_H : (hv + (uint32_t)e->cost);
            if (cand < g.nodes[e->from].h) {
                g.nodes[e->from].h = cand;
                changed = true;
            }
        }
    }

    uint32_t bound_T = INF_H;
    for (uint32_t e = 0; e < n_init_ids; e++) {
        if (g.nodes[init_ids[e]].h < bound_T) bound_T = g.nodes[init_ids[e]].h;
    }
    if (reset_hit_goal_mid) bound_T = 0u;
    bool unreachable = (bound_T >= INF_H);
    if (unreachable) {
        for (uint32_t i = 0; i < g.n_nodes; i++) {
            if (g.nodes[i].h >= INF_H) g.nodes[i].h = 100000u;
        }
        bound_T = 100000u;
    }

    /* Compact: emit Top (index 0) plus all members with h > 0 (since Top covers h == 0!). */
    uint32_t n_out = 1u;
    uint32_t out_init_idx = 0u;
    uint32_t out_p0 = 0u, out_p1 = 0u;
    for (uint32_t i = 1u; i < g.n_nodes; i++) {
        if (g.nodes[i].h > 0u) {
            n_out++;
            if (g.nodes[i].phase == 0u) out_p0++; else out_p1++;
        }
    }
    AbsCertRecord *recs = (AbsCertRecord *)calloc(n_out, sizeof(AbsCertRecord));
    if (!recs) {
        fprintf(stderr, "OOM allocating %u output records\n", n_out);
        pg_free(&g);
        step_result_free(&sres);
        return 1;
    }
    recs[0].state = top_st;
    recs[0].h = 0u;
    recs[0].phase = (clock_mode == CERT_CLOCK_AFTER_START) ? 1u : 0u;
    uint32_t wi = 1u;
    for (uint32_t i = 1u; i < g.n_nodes; i++) {
        if (g.nodes[i].h > 0u) {
            recs[wi].state = g.nodes[i].st;
            state_zero_pad(&recs[wi].state);
            recs[wi].h = g.nodes[i].h;
            recs[wi].phase = g.nodes[i].phase;
            if (i == init_id) out_init_idx = wi;
            wi++;
        }
    }

    AbsCertHeader hdr;
    memset(&hdr, 0, sizeof(hdr));
    memcpy(hdr.magic, ABS_CERT_MAGIC, ABS_CERT_MAGIC_LEN);
    hdr.version = ABS_CERT_VERSION;
    hdr.bound_T = bound_T;
    hdr.n_members = n_out;
    hdr.init_index = out_init_idx;
    hdr.clock_mode = clock_mode;
    hdr.ram_fill = 0x00u;
    memcpy(hdr.rom_sha1, rom.sha1, 20);
    memcpy(hdr.prg_sha1, rom.prg_sha1, 20);
    hdr.read_limit = cfg.read_limit;
    hdr.write_limit = cfg.write_limit;
    hdr.jump_limit = cfg.jump_limit;
    hdr.max_paths = cfg.max_paths;
    hdr.max_instrs = cfg.max_instrs;
    hdr.max_exits = cfg.max_exits;
    hdr.max_total_instrs = cfg.max_total_instrs;
    hdr.goal = goal;
    hdr.intra_join = cfg.intra_join ? 1u : 0u;
    hdr.join_key = cfg.join_key;
    hdr.keep = keep;

    if (!cert_write_file(out_path, &hdr, recs, err, sizeof(err))) {
        fprintf(stderr, "write error: %s\n", err);
        free(recs);
        pg_free(&g);
        step_result_free(&sres);
        return 1;
    }

    printf("PART_CERT_DONE bound=%u unreachable=%d members=%u (p0=%u p1=%u total_explored=%u) depth=%u key_len=%u bf_iters=%u gu=%u un=%u hit_limit=%d time=%.3fs out=%s\n",
           bound_T, unreachable ? 1 : 0, n_out, out_p0, out_p1, g.n_nodes,
           final_depth, pk.len, iters, total_giveups, total_unsafes, hit_limit ? 1 : 0,
           pc_wall_s() - t0, out_path);

    free(recs);
    pg_free(&g);
    step_result_free(&sres);
    return 0;
}
