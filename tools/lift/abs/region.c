/*
 * Scoped region fixpoint closure with key partitioning, per-byte interval/Top
 * widening, named exit conditions, and automatic key refinement.
 *
 * Completely separate from cert_check.c: the standalone checker never compiles
 * or links this file.
 */

#include "cert_gen.h"
#include "lift.h"

#include <ctype.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/time.h>

static double rg_wall_s(void) {
    struct timeval tv;
    gettimeofday(&tv, NULL);
    return (double)tv.tv_sec + (double)tv.tv_usec * 1e-6;
}

/* ---- Partition key (address + bitmask) ---- */
#define RG_MAX_KEY 256u

typedef struct {
    uint16_t addr[RG_MAX_KEY];
    uint8_t  mask[RG_MAX_KEY];
    uint32_t len;
} RgKey;

static uint8_t rgk_mask(const RgKey *k, uint16_t a) {
    for (uint32_t i = 0; i < k->len; i++) {
        if (k->addr[i] == a) return k->mask[i];
    }
    return 0u;
}

static bool rgk_add_mask(RgKey *k, uint16_t a, uint8_t m) {
    if (a >= RAM_SIZE || m == 0u) return false;
    for (uint32_t i = 0; i < k->len; i++) {
        if (k->addr[i] == a) {
            if ((k->mask[i] & m) == m) return false;
            k->mask[i] |= m;
            return true;
        }
    }
    if (k->len >= RG_MAX_KEY) return false;
    k->addr[k->len] = a;
    k->mask[k->len] = m;
    k->len++;
    return true;
}

static bool rgk_parse_token(const char *tok, uint16_t *out_a, uint8_t *out_m) {
    while (*tok == ' ' || *tok == '\t') tok++;
    if (*tok == '$') tok++;
    char *end = NULL;
    unsigned long a = strtoul(tok, &end, 16);
    if (!end || end == tok || a >= RAM_SIZE) return false;
    uint8_t m = 0xFFu;
    if (*end == ':') {
        char *end2 = NULL;
        unsigned long mv = strtoul(end + 1, &end2, 16);
        if (!end2 || end2 == end + 1 || mv == 0ul || mv > 0xFFul) return false;
        m = (uint8_t)mv;
    }
    *out_a = (uint16_t)a;
    *out_m = m;
    return true;
}

static void rgk_parse_csv(const char *csv, RgKey *k) {
    if (!csv || !*csv) return;
    char *dup = strdup(csv);
    for (char *t = strtok(dup, ", "); t; t = strtok(NULL, ", ")) {
        uint16_t a; uint8_t m;
        if (rgk_parse_token(t, &a, &m)) rgk_add_mask(k, a, m);
    }
    free(dup);
}

static bool rgk_load_file(const char *path, RgKey *k) {
    FILE *f = fopen(path, "r");
    if (!f) return false;
    char line[256];
    while (fgets(line, sizeof(line), f)) {
        char *p = line;
        while (*p == ' ' || *p == '\t') p++;
        if (*p == '\0' || *p == '\n' || *p == '\r' || *p == '#') continue;
        uint16_t a; uint8_t m;
        if (rgk_parse_token(p, &a, &m)) rgk_add_mask(k, a, m);
    }
    fclose(f);
    return true;
}

static bool rgk_save_file(const char *path, const RgKey *k) {
    FILE *f = fopen(path, "w");
    if (!f) return false;
    for (uint32_t i = 0; i < k->len; i++) {
        if (k->mask[i] == 0xFFu) fprintf(f, "%04X\n", k->addr[i]);
        else fprintf(f, "%04X:%02X\n", k->addr[i], k->mask[i]);
    }
    fclose(f);
    return true;
}

static void rgk_print(const char *tag, const RgKey *k) {
    printf("%s (%u bytes):", tag, k->len);
    for (uint32_t i = 0; i < k->len; i++) {
        if (k->mask[i] == 0xFFu) printf(" $%04X", k->addr[i]);
        else printf(" $%04X:%02X", k->addr[i], k->mask[i]);
    }
    printf("\n");
}

/* Hash and equality of a state projected onto partition key `k`.
 * Exact full-byte keys get one bucket per concrete value (0..255); all non-exact
 * intervals/masks for a full-byte key collapse to one shared bucket so the key
 * space stays strictly finite. */
static inline uint32_t rgk_slot_val(const AbsState *st, uint16_t a, uint8_t km) {
    uint8_t m = (uint8_t)(st->ram_mask.b[a] & km);
    uint8_t v = (uint8_t)(st->ram_val.b[a] & m);
    if (km == 0xFFu) {
        return (m == 0xFFu) ? (uint32_t)v : 0x100u;
    }
    return ((uint32_t)v << 8) | (uint32_t)m;
}

static uint64_t rgk_hash(const AbsState *st, const RgKey *k) {
    uint64_t h = 14695981039346656037ull ^ (uint64_t)st->pc;
    h *= 1099511628211ull;
    for (uint32_t i = 0; i < k->len; i++) {
        h ^= (uint64_t)rgk_slot_val(st, k->addr[i], k->mask[i]);
        h *= 1099511628211ull;
    }
    return h;
}

static bool rgk_same(const AbsState *a, const AbsState *b, const RgKey *k) {
    if (a->pc != b->pc) return false;
    for (uint32_t i = 0; i < k->len; i++) {
        if (rgk_slot_val(a, k->addr[i], k->mask[i]) != rgk_slot_val(b, k->addr[i], k->mask[i])) {
            return false;
        }
    }
    return true;
}

/* ---- Local step-pad loader ---- */
typedef struct {
    uint8_t pad0;
    uint8_t pad1;
} RgPadFrame;

static bool rg_parse_pad8(const char *s, uint8_t *out) {
    static const char C[8] = { 'R','L','D','U','T','S','B','A' };
    static const uint8_t B[8] = { 0x80u,0x40u,0x20u,0x10u,0x08u,0x04u,0x02u,0x01u };
    uint8_t v = 0;
    for (int i = 0; i < 8; i++) {
        if (s[i] == C[i]) v |= B[i];
        else if (s[i] != '.') return false;
    }
    *out = v;
    return true;
}

static bool rg_load_pad(const char *path, RgPadFrame **out_frames, size_t *out_len) {
    *out_frames = NULL;
    *out_len = 0;
    FILE *f = fopen(path, "r");
    if (!f) return false;
    size_t cap = 1024, len = 0;
    RgPadFrame *arr = (RgPadFrame *)malloc(cap * sizeof(RgPadFrame));
    char line[256];
    while (fgets(line, sizeof(line), f)) {
        if (line[0] == '#') continue;
        size_t n = strlen(line);
        while (n > 0 && (line[n - 1] == '\n' || line[n - 1] == '\r')) line[--n] = '\0';
        if (n < 8) continue;
        RgPadFrame fr = { 0, 0 };
        if (!rg_parse_pad8(line, &fr.pad0)) { free(arr); fclose(f); return false; }
        if (n >= 17 && line[8] == '|') {
            if (!rg_parse_pad8(line + 9, &fr.pad1)) { free(arr); fclose(f); return false; }
        }
        if (len >= cap) {
            cap *= 2u;
            arr = (RgPadFrame *)realloc(arr, cap * sizeof(RgPadFrame));
        }
        arr[len++] = fr;
    }
    fclose(f);
    *out_frames = arr;
    *out_len = len;
    return true;
}

/* ---- Named region exit specs ---- */
typedef struct {
    GoalSpec specs[CERT_MAX_REGION_EXITS];
    char     names[CERT_MAX_REGION_EXITS][64];
    uint64_t hit_counts[CERT_MAX_REGION_EXITS];
    uint32_t count;
} RgExits;

static bool rg_add_exit_csv(RgExits *ex, const char *name, const char *csv) {
    if (ex->count >= CERT_MAX_REGION_EXITS) return false;
    GoalSpec gs;
    memset(&gs, 0, sizeof(gs));
    char *dup = strdup(csv);
    for (char *t = strtok(dup, ", "); t; t = strtok(NULL, ", ")) {
        if (gs.n_clauses >= GOAL_MAX_CLAUSES || !parse_goal_clause(t, &gs.clauses[gs.n_clauses])) {
            free(dup);
            return false;
        }
        gs.n_clauses++;
    }
    free(dup);
    if (gs.n_clauses == 0u) return false;
    uint32_t idx = ex->count++;
    ex->specs[idx] = gs;
    snprintf(ex->names[idx], sizeof(ex->names[idx]), "%s", name ? name : "exit");
    ex->hit_counts[idx] = 0u;
    return true;
}

static bool rg_load_exit_file(const char *path, RgExits *ex) {
    FILE *f = fopen(path, "r");
    if (!f) return false;
    char line[512];
    while (fgets(line, sizeof(line), f)) {
        char *p = line;
        while (*p == ' ' || *p == '\t') p++;
        if (*p == '\0' || *p == '\n' || *p == '\r' || *p == '#') continue;
        char *name = strtok(p, " \t\r\n");
        char *rest = strtok(NULL, "\r\n");
        if (!name || !rest) continue;
        while (*rest == ' ' || *rest == '\t') rest++;
        if (!rg_add_exit_csv(ex, name, rest)) { fclose(f); return false; }
    }
    fclose(f);
    return true;
}

static int rg_match_definite_exit(const RgExits *ex, const AbsState *st) {
    for (uint32_t k = 0; k < ex->count; k++) {
        if (goal_must_hold(st, &ex->specs[k])) return (int)k;
    }
    return -1;
}

/* ---- Widening operator for a single RAM byte ---- */
static uint8_t next_upper_threshold(uint8_t v) {
    static const uint8_t T[8] = { 1u, 3u, 7u, 15u, 31u, 63u, 127u, 255u };
    for (int i = 0; i < 8; i++) {
        if (T[i] >= v) return T[i];
    }
    return 255u;
}

static Ab widen_byte(Ab cur, Ab next_val, uint8_t join_cnt, uint32_t widen_k, uint32_t widen_top_k) {
    Ab j = ab_join(cur, next_val);
    if (ab_eq(j, cur)) return cur;
    if (widen_top_k > 0u && (uint32_t)join_cnt >= widen_top_k) {
        return ab_top();
    }
    if (widen_k > 0u && (uint32_t)join_cnt >= widen_k) {
        uint8_t lo = j.lo;
        uint8_t hi = j.hi;
        if (lo < cur.lo && hi <= cur.hi) {
            /* Growing downward (e.g. countdown timer): widen lo to 0, keep hi exact! */
            lo = 0u;
        } else if (hi > cur.hi && lo >= cur.lo) {
            /* Growing upward (e.g. counter): jump hi to next power-of-two threshold. */
            hi = next_upper_threshold(hi);
        } else {
            /* Growing both ways: widen to [0, next_threshold(hi)] or Top. */
            lo = 0u;
            hi = next_upper_threshold(hi);
        }
        return ab_from_interval(lo, hi);
    }
    return j;
}

/* ---- Fixpoint member table + hash index on RgKey ---- */
typedef struct {
    AbsState st;
    AbsState orig_st;       /* pre-widening state for auto-key refinement */
    uint8_t  byte_joins[RAM_SIZE];
    uint8_t  was_joined;
    uint8_t  dirty;
    uint8_t  in_queue;
    uint8_t  _pad;
    uint32_t parent;
    uint32_t depth;
} RgNode;

typedef struct {
    RgNode  *nodes;
    uint32_t n_nodes;
    uint32_t cap_nodes;
    int32_t *buckets;
    int32_t *next;
    uint32_t nbuckets;
    uint32_t cap_next;
} RgTable;

static void rgt_init(RgTable *t, uint32_t init_buckets) {
    memset(t, 0, sizeof(*t));
    uint32_t nb = 1024u;
    while (nb < init_buckets) nb <<= 1;
    t->nbuckets = nb;
    t->buckets = (int32_t *)malloc(nb * sizeof(int32_t));
    memset(t->buckets, 0xFF, nb * sizeof(int32_t));
}

static void rgt_free(RgTable *t) {
    free(t->nodes);
    free(t->buckets);
    free(t->next);
    memset(t, 0, sizeof(*t));
}

static void rgt_rehash(RgTable *t, const RgKey *k) {
    uint32_t nnb = t->nbuckets * 2u;
    free(t->buckets);
    t->buckets = (int32_t *)malloc(nnb * sizeof(int32_t));
    memset(t->buckets, 0xFF, nnb * sizeof(int32_t));
    t->nbuckets = nnb;
    uint32_t mask = nnb - 1u;
    for (uint32_t i = 0; i < t->n_nodes; i++) {
        uint32_t slot = (uint32_t)(rgk_hash(&t->nodes[i].st, k) & mask);
        t->next[i] = t->buckets[slot];
        t->buckets[slot] = (int32_t)i;
    }
}

static int32_t rgt_find(const RgTable *t, const AbsState *st, const RgKey *k, uint64_t kh) {
    uint32_t slot = (uint32_t)(kh & (t->nbuckets - 1u));
    for (int32_t i = t->buckets[slot]; i >= 0; i = t->next[i]) {
        if (rgk_same(&t->nodes[i].st, st, k)) return i;
    }
    return -1;
}

static uint32_t rgt_add(RgTable *t, const AbsState *st, const RgKey *k, uint64_t kh,
                        uint32_t parent, uint32_t depth) {
    if (t->n_nodes >= t->cap_nodes) {
        uint32_t ncap = t->cap_nodes ? t->cap_nodes * 2u : 1024u;
        t->nodes = (RgNode *)realloc(t->nodes, (size_t)ncap * sizeof(RgNode));
        t->cap_nodes = ncap;
    }
    if (t->n_nodes >= t->cap_next) {
        uint32_t ncap = t->cap_next ? t->cap_next * 2u : 1024u;
        t->next = (int32_t *)realloc(t->next, (size_t)ncap * sizeof(int32_t));
        t->cap_next = ncap;
    }
    uint32_t id = t->n_nodes++;
    RgNode *nd = &t->nodes[id];
    memset(nd, 0, sizeof(*nd));
    nd->st = *st;
    nd->orig_st = *st;
    nd->dirty = 1u;
    nd->parent = parent;
    nd->depth = depth;

    if (t->n_nodes * 2u > t->nbuckets) {
        rgt_rehash(t, k);
    } else {
        uint32_t slot = (uint32_t)(kh & (t->nbuckets - 1u));
        t->next[id] = t->buckets[slot];
        t->buckets[slot] = (int32_t)id;
    }
    return id;
}

/* ---- Parallel batch worker for stepping dirty members ---- */
typedef struct {
    uint32_t     node_id;
    AbsState    *exits;
    uint32_t     n_exits;
    uint8_t      gave_up;
    uint8_t      has_unsafe;
    GiveUpReason giveup_reason;
    UnsafeReason unsafe_reason;
    uint16_t     fail_pc;
    uint8_t      fail_opcode;
    uint16_t     giveup_src_addr;
    uint8_t      fail_val;
    uint8_t      fail_mask;
    uint32_t     fail_cnt;
} RgStepOut;

typedef struct {
    const NromRom   *rom;
    const RgTable   *t;
    const uint32_t  *ids;
    uint32_t         lo;
    uint32_t         hi;
    const KeepMask  *keep;
    StepConfig       cfg;
    RgStepOut       *out;
} RgWorker;

static void *rg_worker_fn(void *arg) {
    RgWorker *w = (RgWorker *)arg;
    StepResult sres;
    step_result_init(&sres);
    for (uint32_t i = w->lo; i < w->hi; i++) {
        uint32_t uid = w->ids[i];
        RgStepOut *o = &w->out[i];
        memset(o, 0, sizeof(*o));
        o->node_id = uid;
        o->giveup_src_addr = 0xFFFFu;

        /* Always step with keep = NULL so lift_abs_check sees strict subset coverage! */
        abs_step_nmi(w->rom, &w->t->nodes[uid].st, ab_top(), ab_top(), NULL, &w->cfg, &sres, NULL);
        o->gave_up = sres.gave_up ? 1u : 0u;
        o->has_unsafe = sres.has_unsafe ? 1u : 0u;
        o->giveup_reason = sres.giveup_reason;
        o->unsafe_reason = sres.unsafe_reason;
        o->fail_pc = sres.has_unsafe ? sres.unsafe_pc : sres.giveup_pc;
        o->fail_opcode = sres.has_unsafe ? sres.unsafe_opcode : sres.giveup_opcode;
        o->giveup_src_addr = sres.giveup_src_addr;
        o->fail_val = sres.has_unsafe ? sres.unsafe_val : sres.giveup_val;
        o->fail_mask = sres.has_unsafe ? sres.unsafe_mask : sres.giveup_mask;
        o->fail_cnt = sres.giveup_count;
        if (!sres.gave_up && !sres.has_unsafe && sres.n_exits > 0u) {
            o->exits = (AbsState *)malloc((size_t)sres.n_exits * sizeof(AbsState));
            for (uint32_t e = 0; e < sres.n_exits; e++) {
                o->exits[e] = sres.exits[e];
                if (w->keep) state_apply_keep(&o->exits[e], w->keep);
            }
            o->n_exits = sres.n_exits;
        }
    }
    step_result_free(&sres);
    return NULL;
}

/* ---- Auto-key refinement from a failed joined/widened member ---- */
static Ab rg_partial_restore(Ab cur, Ab orig, uint8_t try_m) {
    uint8_t nm = (uint8_t)(cur.mask | try_m);
    uint8_t nv = (uint8_t)(((cur.val & (uint8_t)~try_m) | (orig.val & try_m)) & nm);
    Ab out;
    if (ab_reduce(nv, nm, cur.lo, cur.hi, &out)) return out;
    return ab_from_kb(nv, nm);
}

static uint32_t rg_refine_pair(
    const NromRom *rom, const AbsState *orig_st, const AbsState *bad_st,
    const StepConfig *cfg, uint16_t src_hint, RgKey *pk, uint16_t added_out[4]
) {
    uint32_t n_added = 0u;
    StepResult tr;
    step_result_init(&tr);

    /* Fast path: test src_hint first. */
    if (src_hint < RAM_SIZE && rgk_mask(pk, src_hint) != 0xFFu &&
        !ab_eq(state_ram_get(bad_st, src_hint), state_ram_get(orig_st, src_hint))) {
        AbsState probe = *bad_st;
        state_ram_set(&probe, src_hint, state_ram_get(orig_st, src_hint));
        abs_step_nmi(rom, &probe, ab_top(), ab_top(), NULL, cfg, &tr, NULL);
        if (!tr.gave_up && !tr.has_unsafe) {
            uint8_t need_m = 0xFFu;
            /* Minimize mask if restoring pure known-bits suffices. */
            uint8_t cand_m = (uint8_t)(~bad_st->ram_mask.b[src_hint] & orig_st->ram_mask.b[src_hint]);
            if (cand_m != 0u) {
                AbsState p0 = *bad_st;
                state_ram_set(&p0, src_hint, rg_partial_restore(state_ram_get(bad_st, src_hint),
                                                                state_ram_get(orig_st, src_hint), cand_m));
                abs_step_nmi(rom, &p0, ab_top(), ab_top(), NULL, cfg, &tr, NULL);
                if (!tr.gave_up && !tr.has_unsafe) {
                    need_m = cand_m;
                    for (int b = 0; b < 8; b++) {
                        uint8_t bit = (uint8_t)(1u << b);
                        if (!(need_m & bit)) continue;
                        uint8_t try_m = (uint8_t)(need_m & ~bit);
                        AbsState p2 = *bad_st;
                        state_ram_set(&p2, src_hint, rg_partial_restore(state_ram_get(bad_st, src_hint),
                                                                        state_ram_get(orig_st, src_hint), try_m));
                        abs_step_nmi(rom, &p2, ab_top(), ab_top(), NULL, cfg, &tr, NULL);
                        if (!tr.gave_up && !tr.has_unsafe) need_m = try_m;
                    }
                    if (need_m == 0u) need_m = 0xFFu;
                }
            }
            if (rgk_add_mask(pk, src_hint, need_m)) added_out[n_added++] = src_hint;
            step_result_free(&tr);
            return n_added;
        }
    }

    /* Check that orig_st itself succeeds. */
    abs_step_nmi(rom, orig_st, ab_top(), ab_top(), NULL, cfg, &tr, NULL);
    if (tr.gave_up || tr.has_unsafe) {
        step_result_free(&tr);
        return 0u;
    }

    AbsState cur_bad = *bad_st;
    for (int iter = 0; iter < 4; iter++) {
        uint16_t rem[RAM_SIZE];
        uint32_t n_rem = 0u;
        for (uint32_t a = 0; a < RAM_SIZE; a++) {
            if (rgk_mask(pk, (uint16_t)a) == 0xFFu) continue;
            if (!ab_eq(state_ram_get(&cur_bad, (uint16_t)a), state_ram_get(orig_st, (uint16_t)a))) {
                rem[n_rem++] = (uint16_t)a;
            }
        }
        if (n_rem == 0u) break;

        uint32_t lo = 0u, hi = n_rem;
        while (hi - lo > 1u) {
            uint32_t mid = lo + (hi - lo) / 2u;
            AbsState probe = cur_bad;
            for (uint32_t k = 0; k < mid; k++) {
                state_ram_set(&probe, rem[k], state_ram_get(orig_st, rem[k]));
            }
            abs_step_nmi(rom, &probe, ab_top(), ab_top(), NULL, cfg, &tr, NULL);
            if (!tr.gave_up && !tr.has_unsafe) hi = mid;
            else lo = mid;
        }
        uint16_t cul = rem[lo];
        if (rgk_add_mask(pk, cul, 0xFFu)) {
            added_out[n_added++] = cul;
        }
        state_ram_set(&cur_bad, cul, state_ram_get(orig_st, cul));
        abs_step_nmi(rom, &cur_bad, ab_top(), ab_top(), NULL, cfg, &tr, NULL);
        if (!tr.gave_up && !tr.has_unsafe) break;
    }

    step_result_free(&tr);
    return n_added;
}

static uint32_t rg_refine_any(
    const NromRom *rom, const RgTable *t, uint32_t uid,
    const StepConfig *cfg, uint16_t src_hint, RgKey *pk, uint16_t added_out[4]
) {
    const RgNode *nd = &t->nodes[uid];
    if (nd->was_joined) {
        uint32_t na = rg_refine_pair(rom, &nd->orig_st, &nd->st, cfg, src_hint, pk, added_out);
        if (na > 0u) return na;
    }
    /* Concretize all unknown RAM bytes to ram_lo (always valid concrete values inside st). */
    AbsState conc = nd->st;
    state_set_concrete_ram(&conc, nd->st.ram_lo.b);
    return rg_refine_pair(rom, &conc, &nd->st, cfg, src_hint, pk, added_out);
}

/* ---- Print growth diagnostics: top widened bytes and key-byte cardinalities ---- */
static void print_region_summary(const RgTable *t, const RgKey *pk, const RgExits *ex,
                                 const uint32_t byte_widen_tot[RAM_SIZE],
                                 const uint32_t byte_top_tot[RAM_SIZE]) {
    uint32_t n = t->n_nodes;
    if (n == 0u) return;

    uint32_t n_nonconst = 0u, n_top_union = 0u, n_interval_union = 0u;
    AbsState uni = t->nodes[0].st;
    for (uint32_t i = 1; i < n; i++) {
        AbsState tmp;
        state_join(&tmp, &uni, &t->nodes[i].st);
        uni = tmp;
    }
    for (uint32_t a = 0; a < RAM_SIZE; a++) {
        Ab b = state_ram_get(&uni, (uint16_t)a);
        if (!ab_is_known(b)) {
            n_nonconst++;
            if (b.mask == 0u && b.lo == 0u && b.hi == 0xFFu) n_top_union++;
            else n_interval_union++;
        }
    }
    printf("REGION_UNION_STATS members=%u nonconst_ram=%u (top=%u bounded_unk=%u const=%u)\n",
           n, n_nonconst, n_top_union, n_interval_union, RAM_SIZE - n_nonconst);

    printf("REGION_EXIT_COUNTS:");
    for (uint32_t k = 0; k < ex->count; k++) {
        printf(" %s=%llu", ex->names[k], (unsigned long long)ex->hit_counts[k]);
    }
    printf("\n");

    /* Top widened bytes across fixpoint */
    typedef struct { uint16_t a; uint32_t w; uint32_t top; } BStat;
    BStat bs[RAM_SIZE];
    uint32_t nb = 0u;
    for (uint32_t a = 0; a < RAM_SIZE; a++) {
        if (byte_widen_tot[a] > 0u) {
            bs[nb].a = (uint16_t)a;
            bs[nb].w = byte_widen_tot[a];
            bs[nb].top = byte_top_tot[a];
            nb++;
        }
    }
    for (uint32_t i = 0; i < nb; i++) {
        for (uint32_t j = i + 1; j < nb && i < 24u; j++) {
            if (bs[j].w > bs[i].w) { BStat tmp = bs[i]; bs[i] = bs[j]; bs[j] = tmp; }
        }
    }
    printf("TOP_WIDENED_BYTES (of %u total):", nb);
    for (uint32_t i = 0; i < nb && i < 20u; i++) {
        Ab ub = state_ram_get(&uni, bs[i].a);
        printf(" $%04X(w=%u,top=%u,[%02X..%02X])", bs[i].a, bs[i].w, bs[i].top, ub.lo, ub.hi);
    }
    printf("\n");

    /* Key-byte distinct-value counts */
    printf("KEY_CARDINALITY:");
    for (uint32_t ki = 0; ki < pk->len; ki++) {
        uint16_t a = pk->addr[ki];
        uint8_t seen[256];
        memset(seen, 0, sizeof(seen));
        uint32_t unk_m = 0u, dist = 0u;
        for (uint32_t i = 0; i < n; i++) {
            uint8_t km = pk->mask[ki];
            if ((t->nodes[i].st.ram_mask.b[a] & km) == km) {
                uint8_t v = (uint8_t)(t->nodes[i].st.ram_val.b[a] & km);
                if (!seen[v]) { seen[v] = 1u; dist++; }
            } else {
                unk_m++;
            }
        }
        if (dist > 1u || unk_m > 0u) {
            printf(" $%04X(%u%s)", a, dist, unk_m ? "+u" : "");
        }
    }
    printf("\n");
}

/* ---- Subcommand: close-region ---- */
int cmd_close_region(int argc, char **argv) {
    const char *rom_path = NULL;
    const char *step_pad_path = NULL;
    const char *keep_path = NULL;
    const char *key_csv = NULL;
    const char *key_file = NULL;
    const char *jkey_csv = NULL;
    const char *jkey_file = NULL;
    const char *out_key_path = NULL;
    const char *out_cert_path = NULL;
    const char *exit_file = NULL;
    const char *widen_fast_file = NULL;
    const char *init_widen_file = NULL;
    const char *watch_path = NULL;
    uint32_t start_step = 0u;
    bool from_reset = false;
    bool intra_join = true;
    uint32_t widen_k = 3u;
    uint32_t widen_top_k = 6u;
    uint32_t max_members = 100000u;
    uint32_t max_passes = 500u;
    uint32_t max_retries = 16u;
    uint64_t max_total_instrs = 12000000ull;
    uint32_t max_exits_opt = 2048u;
    uint32_t max_paths_opt = 4096u;
    uint32_t write_limit_opt = 0u;
    uint32_t read_limit_opt = 0u;
    double max_seconds = 300.0;
    int threads = 4;

    RgExits exits;
    memset(&exits, 0, sizeof(exits));

    for (int i = 0; i < argc; i++) {
        if (strcmp(argv[i], "--rom") == 0 && i + 1 < argc) rom_path = argv[++i];
        else if (strcmp(argv[i], "--step-pad") == 0 && i + 1 < argc) step_pad_path = argv[++i];
        else if (strcmp(argv[i], "--start-step") == 0 && i + 1 < argc) start_step = (uint32_t)strtoul(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--from-reset") == 0) from_reset = true;
        else if (strcmp(argv[i], "--no-intra-join") == 0) intra_join = false;
        else if (strcmp(argv[i], "--keep") == 0 && i + 1 < argc) keep_path = argv[++i];
        else if (strcmp(argv[i], "--key") == 0 && i + 1 < argc) key_csv = argv[++i];
        else if (strcmp(argv[i], "--key-file") == 0 && i + 1 < argc) key_file = argv[++i];
        else if (strcmp(argv[i], "--join-key") == 0 && i + 1 < argc) jkey_csv = argv[++i];
        else if (strcmp(argv[i], "--join-key-file") == 0 && i + 1 < argc) jkey_file = argv[++i];
        else if (strcmp(argv[i], "--out-key") == 0 && i + 1 < argc) out_key_path = argv[++i];
        else if (strcmp(argv[i], "--out") == 0 && i + 1 < argc) out_cert_path = argv[++i];
        else if (strcmp(argv[i], "--exit-file") == 0 && i + 1 < argc) exit_file = argv[++i];
        else if (strcmp(argv[i], "--exit") == 0 && i + 1 < argc) {
            char nm[32];
            snprintf(nm, sizeof(nm), "exit%u", exits.count);
            if (!rg_add_exit_csv(&exits, nm, argv[++i])) {
                fprintf(stderr, "invalid --exit spec\n");
                return 2;
            }
        }
        else if (strcmp(argv[i], "--widen-fast") == 0 && i + 1 < argc) widen_fast_file = argv[++i];
        else if (strcmp(argv[i], "--init-widen") == 0 && i + 1 < argc) init_widen_file = argv[++i];
        else if (strcmp(argv[i], "--watch") == 0 && i + 1 < argc) watch_path = argv[++i];
        else if (strcmp(argv[i], "--widen-k") == 0 && i + 1 < argc) widen_k = (uint32_t)strtoul(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--widen-top-k") == 0 && i + 1 < argc) widen_top_k = (uint32_t)strtoul(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--max-members") == 0 && i + 1 < argc) max_members = (uint32_t)strtoul(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--max-passes") == 0 && i + 1 < argc) max_passes = (uint32_t)strtoul(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--max-retries") == 0 && i + 1 < argc) max_retries = (uint32_t)strtoul(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--max-total-instrs") == 0 && i + 1 < argc) max_total_instrs = strtoull(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--max-exits") == 0 && i + 1 < argc) max_exits_opt = (uint32_t)strtoul(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--max-paths") == 0 && i + 1 < argc) max_paths_opt = (uint32_t)strtoul(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--write-limit") == 0 && i + 1 < argc) write_limit_opt = (uint32_t)strtoul(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--read-limit") == 0 && i + 1 < argc) read_limit_opt = (uint32_t)strtoul(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--max-seconds") == 0 && i + 1 < argc) max_seconds = atof(argv[++i]);
        else if (strcmp(argv[i], "--threads") == 0 && i + 1 < argc) threads = atoi(argv[++i]);
    }
    if (!rom_path || (!from_reset && !step_pad_path)) {
        fprintf(stderr, "usage: lift_abs close-region --rom ROM (--from-reset | --step-pad PAD --start-step S) [--exit SPEC...] [--exit-file FILE] [--key HEX,...] [--key-file FILE] [--keep FILE] [--widen-k K] [--widen-top-k K2] [--out CERT]\n");
        return 2;
    }
    if (exit_file && !rg_load_exit_file(exit_file, &exits)) {
        fprintf(stderr, "cannot load exit file: %s\n", exit_file);
        return 1;
    }
    if (threads < 1) threads = 1;
    if (threads > 4) threads = 4;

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

    uint8_t fast_widen[RAM_SIZE];
    memset(fast_widen, 0, sizeof(fast_widen));
    if (widen_fast_file) {
        WatchList fw;
        if (!watch_list_load(widen_fast_file, &fw)) {
            fprintf(stderr, "cannot load widen-fast file: %s\n", widen_fast_file);
            return 1;
        }
        for (uint32_t i = 0; i < fw.len; i++) fast_widen[fw.addr[i]] = 1u;
    }

    WatchList watch;
    memset(&watch, 0, sizeof(watch));
    if (watch_path && !watch_list_load(watch_path, &watch)) {
        fprintf(stderr, "cannot load watch list: %s\n", watch_path);
        return 1;
    }

    RgKey pk;
    memset(&pk, 0, sizeof(pk));
    if (key_file && !rgk_load_file(key_file, &pk)) {
        fprintf(stderr, "cannot load key file: %s\n", key_file);
        return 1;
    }
    if (key_csv) rgk_parse_csv(key_csv, &pk);

    RgKey jk_explicit;
    memset(&jk_explicit, 0, sizeof(jk_explicit));
    bool use_explicit_jk = (jkey_file != NULL || jkey_csv != NULL);
    if (jkey_file && !rgk_load_file(jkey_file, &jk_explicit)) {
        fprintf(stderr, "cannot load join-key file: %s\n", jkey_file);
        return 1;
    }
    if (jkey_csv) rgk_parse_csv(jkey_csv, &jk_explicit);

    StepConfig cfg = step_config_default();
    cfg.max_total_instrs = max_total_instrs;
    cfg.max_exits = max_exits_opt;
    cfg.max_paths = max_paths_opt;
    if (write_limit_opt > 0u) cfg.write_limit = write_limit_opt;
    if (read_limit_opt > 0u) cfg.read_limit = read_limit_opt;

    /* Build initial state. */
    AbsState init_st;
    memset(&init_st, 0, sizeof(init_st));
    if (from_reset) {
        StepResult sres;
        step_result_init(&sres);
        uint32_t prem = 0u;
        if (!abs_run_reset(&rom, 0x00u, &cfg, &sres, NULL, &prem)) {
            fprintf(stderr, "reset failed\n");
            step_result_free(&sres);
            return 1;
        }
        init_st = sres.exits[0];
        for (uint32_t e = 1; e < sres.n_exits; e++) {
            AbsState tmp;
            state_join(&tmp, &init_st, &sres.exits[e]);
            init_st = tmp;
        }
        step_result_free(&sres);
    } else {
        LiftRom lrom;
        if (lift_load_rom(rom_path, &lrom, err, sizeof(err)) != 0) {
            fprintf(stderr, "exact rom error: %s\n", err);
            return 1;
        }
        RgPadFrame *pads = NULL;
        size_t n_pads = 0;
        if (!rg_load_pad(step_pad_path, &pads, &n_pads) || start_step > n_pads) {
            fprintf(stderr, "cannot load step-pad or start_step out of range\n");
            free(pads);
            return 1;
        }
        LiftConfig lcfg = lift_default_config();
        LiftState lst;
        lift_init(&lrom, &lcfg, &lst, NULL);
        for (uint32_t s = 0; s < start_step; s++) {
            lift_step(&lrom, &lcfg, &lst, pads[s].pad0, pads[s].pad1, NULL);
        }
        free(pads);
        state_set_concrete_ram(&init_st, lst.ram);
        init_st.pc = lst.pc;
        init_st.a = ab_const(lst.a);
        init_st.x = ab_const(lst.x);
        init_st.y = ab_const(lst.y);
        init_st.s = ab_const(lst.s);
        init_st.p = ab_const((uint8_t)((lst.p | 0x20u) & ~0x10u));
        init_st.shift[0] = ab_const(lst.shift[0]);
        init_st.shift[1] = ab_const(lst.shift[1]);
        init_st.strobe = lst.strobe ? AF_1 : AF_0;
    }

    /* Optional initial widening (file lines: ADDR [LO HI], or just ADDR -> Top). */
    if (init_widen_file) {
        FILE *f = fopen(init_widen_file, "r");
        if (!f) { fprintf(stderr, "cannot load init-widen: %s\n", init_widen_file); return 1; }
        char line[256];
        while (fgets(line, sizeof(line), f)) {
            char *p = line;
            while (*p == ' ' || *p == '\t') p++;
            if (*p == '\0' || *p == '\n' || *p == '\r' || *p == '#') continue;
            if (*p == '$') p++;
            unsigned a = 0, lo = 0, hi = 255;
            int got = sscanf(p, "%x %x %x", &a, &lo, &hi);
            if (got >= 1 && a < RAM_SIZE) {
                if (got == 3 && lo <= hi && hi <= 0xFFu) {
                    state_ram_set(&init_st, (uint16_t)a, ab_from_interval((uint8_t)lo, (uint8_t)hi));
                } else {
                    state_ram_set(&init_st, (uint16_t)a, ab_top());
                }
            }
        }
        fclose(f);
    }
    if (use_keep) state_apply_keep(&init_st, &keep);

    rgk_print("Initial region key", &pk);
    printf("CLOSE_REGION start_step=%u from_reset=%d exits=%u widen_k=%u widen_top_k=%u max_members=%u threads=%d",
           start_step, from_reset ? 1 : 0, exits.count, widen_k, widen_top_k, max_members, threads);
    if (watch.len > 0u) {
        printf(" [");
        watch_list_print_abs(&watch, &init_st);
        printf(" ]");
    }
    printf("\n");

    double t0 = rg_wall_s();
    RgTable tab;
    memset(&tab, 0, sizeof(tab));
    bool closed = false;
    uint32_t byte_widen_tot[RAM_SIZE];
    uint32_t byte_top_tot[RAM_SIZE];

    for (uint32_t retry = 0; retry <= max_retries; retry++) {
        rgt_free(&tab);
        rgt_init(&tab, 65536u);
        cfg.intra_join = intra_join;
        const RgKey *jks = use_explicit_jk ? &jk_explicit : &pk;
        cfg.join_key.len = (jks->len <= STEP_JOIN_KEY_MAX) ? jks->len : STEP_JOIN_KEY_MAX;
        for (uint32_t ki = 0; ki < cfg.join_key.len; ki++) {
            cfg.join_key.addr[ki] = jks->addr[ki];
            cfg.join_key.mask[ki] = jks->mask[ki];
        }
        memset(byte_widen_tot, 0, sizeof(byte_widen_tot));
        memset(byte_top_tot, 0, sizeof(byte_top_tot));
        for (uint32_t k = 0; k < exits.count; k++) exits.hit_counts[k] = 0u;

        uint64_t ikh = rgk_hash(&init_st, &pk);
        rgt_add(&tab, &init_st, &pk, ikh, 0u, 0u);

        bool need_retry = false;
        bool failed = false;
        bool hit_limit = false;

        for (uint32_t pass = 1; pass <= max_passes; pass++) {
            if (rg_wall_s() - t0 > max_seconds) {
                hit_limit = true;
                break;
            }
            /* Collect dirty members. */
            uint32_t n_dirty = 0u;
            uint32_t *dirty_ids = (uint32_t *)malloc((size_t)tab.n_nodes * sizeof(uint32_t));
            for (uint32_t i = 0; i < tab.n_nodes; i++) {
                if (tab.nodes[i].dirty) {
                    dirty_ids[n_dirty++] = i;
                    tab.nodes[i].dirty = 0u;
                }
            }
            if (n_dirty == 0u) {
                free(dirty_ids);
                closed = true;
                break;
            }

            /* Step dirty members in parallel batches of up to 512 so timeouts/retries trigger promptly. */
            uint32_t pass_new = 0u, pass_widened = 0u, pass_exits_hit = 0u;
            uint32_t pass_gu = 0u, pass_un = 0u;
            uint32_t pass_byte_widen[RAM_SIZE];
            memset(pass_byte_widen, 0, sizeof(pass_byte_widen));

            uint32_t bpos = 0u;
            while (bpos < n_dirty && !need_retry && !failed && !hit_limit) {
                if (rg_wall_s() - t0 > max_seconds) {
                    hit_limit = true;
                    break;
                }
                uint32_t bcnt = n_dirty - bpos;
                if (bcnt > 32u) bcnt = 32u;

                RgStepOut *bout = (RgStepOut *)calloc(bcnt, sizeof(RgStepOut));
                int use_t = (bcnt >= 8u) ? threads : 1;
                RgWorker workers[4];
                pthread_t tids[4];
                for (int ti = 0; ti < use_t; ti++) {
                    workers[ti].rom = &rom;
                    workers[ti].t = &tab;
                    workers[ti].ids = dirty_ids + bpos;
                    workers[ti].lo = (bcnt * (uint32_t)ti) / (uint32_t)use_t;
                    workers[ti].hi = (bcnt * (uint32_t)(ti + 1)) / (uint32_t)use_t;
                    workers[ti].keep = use_keep ? &keep : NULL;
                    workers[ti].cfg = cfg;
                    workers[ti].out = bout;
                    if (use_t == 1) rg_worker_fn(&workers[0]);
                    else pthread_create(&tids[ti], NULL, rg_worker_fn, &workers[ti]);
                }
                if (use_t > 1) {
                    for (int ti = 0; ti < use_t; ti++) pthread_join(tids[ti], NULL);
                }

                for (uint32_t bi = 0; bi < bcnt; bi++) {
                    RgStepOut *o = &bout[bi];
                    if (need_retry || failed || hit_limit) {
                        free(o->exits);
                        continue;
                    }
                    uint32_t uid = o->node_id;
                    if (o->has_unsafe || o->gave_up) {
                        if (o->has_unsafe) pass_un++; else pass_gu++;
                        if (retry < max_retries) {
                            uint16_t added[4];
                            uint32_t na = rg_refine_any(&rom, &tab, uid, &cfg, o->giveup_src_addr, &pk, added);
                            if (na > 0u) {
                                printf("AUTO_KEY retry=%u (pass=%u uid=%u %s @ $%04X op=$%02X src=$%04X): added",
                                       retry + 1u, pass, uid,
                                       o->has_unsafe ? unsafe_reason_name(o->unsafe_reason)
                                                     : giveup_reason_name(o->giveup_reason),
                                       o->fail_pc, o->fail_opcode, o->giveup_src_addr);
                                for (uint32_t k = 0; k < na; k++) {
                                    uint8_t km = rgk_mask(&pk, added[k]);
                                    if (km == 0xFFu) printf(" $%04X", added[k]);
                                    else printf(" $%04X:%02X", added[k], km);
                                }
                                printf(" (key_len=%u, %.2fs)\n", pk.len, rg_wall_s() - t0);
                                need_retry = true;
                                free(o->exits);
                                continue;
                            }
                        }
                        printf("REGION_FAIL pass=%u uid=%u %s @ $%04X op=$%02X src=$%04X val=%02X/%02X cnt=%u (%.2fs)\n",
                               pass, uid,
                               o->has_unsafe ? unsafe_reason_name(o->unsafe_reason)
                                             : giveup_reason_name(o->giveup_reason),
                               o->fail_pc, o->fail_opcode, o->giveup_src_addr,
                               o->fail_val, o->fail_mask, o->fail_cnt, rg_wall_s() - t0);
                        printf("  FAIL_UNK_RAM (excluding kept-0):");
                        int shown_u = 0;
                        for (uint32_t a = 0; a < RAM_SIZE && shown_u < 40; a++) {
                            if (use_keep && keep.ram.b[a] == 0u) continue;
                            Ab b = state_ram_get(&tab.nodes[uid].st, (uint16_t)a);
                            if (!ab_is_known(b)) {
                                printf(" $%04X=%02X/%02X[%02X..%02X]", a, b.val, b.mask, b.lo, b.hi);
                                shown_u++;
                            }
                        }
                        printf("\n");
                        failed = true;
                        free(o->exits);
                        continue;
                    }

                    uint32_t udepth = tab.nodes[uid].depth;
                    for (uint32_t e = 0; e < o->n_exits; e++) {
                        const AbsState *ex = &o->exits[e];
                        int ex_k = rg_match_definite_exit(&exits, ex);
                        if (ex_k >= 0) {
                            exits.hit_counts[ex_k]++;
                            pass_exits_hit++;
                            continue;
                        }
                        uint64_t kh = rgk_hash(ex, &pk);
                        int32_t vid = rgt_find(&tab, ex, &pk, kh);
                        if (vid < 0) {
                            if (tab.n_nodes >= max_members) {
                                hit_limit = true;
                                break;
                            }
                            rgt_add(&tab, ex, &pk, kh, uid, udepth + 1u);
                            pass_new++;
                        } else {
                            RgNode *vn = &tab.nodes[vid];
                            if (!state_subset(ex, &vn->st)) {
                                AbsState joined;
                                state_join(&joined, &vn->st, ex);
                                /* Apply per-byte widening on RAM bytes that strictly grew (skip exact full-key bytes). */
                                for (uint32_t a = 0; a < RAM_SIZE; a++) {
                                    uint8_t km = rgk_mask(&pk, (uint16_t)a);
                                    Ab old_b = state_ram_get(&vn->st, (uint16_t)a);
                                    Ab new_b = state_ram_get(ex, (uint16_t)a);
                                    if (km == 0xFFu && old_b.mask == 0xFFu && new_b.mask == 0xFFu) continue;
                                    Ab jb = ab_join(old_b, new_b);
                                    if (!ab_eq(jb, old_b)) {
                                        if (vn->byte_joins[a] < 255u) vn->byte_joins[a]++;
                                        Ab wb;
                                        if (fast_widen[a]) {
                                            wb = ab_top();
                                        } else {
                                            wb = widen_byte(old_b, new_b, vn->byte_joins[a],
                                                            widen_k, widen_top_k);
                                        }
                                        /* Preserve any key bitmask on partial-key bytes. */
                                        if (km != 0u && km != 0xFFu && (wb.mask & km) != (old_b.mask & km)) {
                                            wb = jb;
                                        }
                                        state_ram_set(&joined, (uint16_t)a, wb);
                                        pass_byte_widen[a]++;
                                        byte_widen_tot[a]++;
                                        if (wb.mask == 0u && wb.lo == 0u && wb.hi == 0xFFu) {
                                            byte_top_tot[a]++;
                                        }
                                    }
                                }
                                if (use_keep) state_apply_keep(&joined, &keep);
                                /* Note: key bytes might still be identical unless a partial-key byte widened. */
                                vn->st = joined;
                                vn->was_joined = 1u;
                                vn->dirty = 1u;
                                pass_widened++;
                            }
                        }
                    }
                    free(o->exits);
                }
                free(bout);
                bpos += bcnt;
            }
            free(dirty_ids);

            if (need_retry) break;
            printf("PASS %3u: dirty=%u members=%u (+new=%u ~widened=%u) exits=%u gu=%u un=%u (%.2fs)\n",
                   pass, n_dirty, tab.n_nodes, pass_new, pass_widened, pass_exits_hit,
                   pass_gu, pass_un, rg_wall_s() - t0);
            if (failed || hit_limit) break;
        }

        if (!need_retry) break;
    }

    if (out_key_path) rgk_save_file(out_key_path, &pk);
    rgk_print("Final region key", &pk);
    print_region_summary(&tab, &pk, &exits, byte_widen_tot, byte_top_tot);

    if (closed) {
        printf("CLOSE_REGION_CONVERGED members=%u key_len=%u time=%.3fs\n",
               tab.n_nodes, pk.len, rg_wall_s() - t0);
        if (out_cert_path) {
            AbsCertHeader hdr;
            memset(&hdr, 0, sizeof(hdr));
            memcpy(hdr.magic, ABS_CERT_MAGIC, ABS_CERT_MAGIC_LEN);
            hdr.version = ABS_CERT_VERSION;
            hdr.bound_T = 0u;
            hdr.n_members = tab.n_nodes;
            hdr.init_index = 0u;
            hdr.clock_mode = CERT_CLOCK_REGION;
            hdr.ram_fill = 0u;
            memcpy(hdr.rom_sha1, rom.sha1, 20);
            memcpy(hdr.prg_sha1, rom.prg_sha1, 20);
            hdr.read_limit = cfg.read_limit;
            hdr.write_limit = cfg.write_limit;
            hdr.jump_limit = cfg.jump_limit;
            hdr.max_paths = cfg.max_paths;
            hdr.max_instrs = cfg.max_instrs;
            hdr.max_exits = cfg.max_exits;
            hdr.max_total_instrs = cfg.max_total_instrs;
            hdr.n_region_exits = exits.count;
            for (uint32_t k = 0; k < exits.count; k++) {
                hdr.region_exits[k] = exits.specs[k];
                hdr.region_exit_h[k] = 0u;
            }
            hdr.intra_join = cfg.intra_join ? 1u : 0u;
            hdr.join_key = cfg.join_key;
            hdr.keep = keep;

            AbsCertRecord *recs = (AbsCertRecord *)calloc(tab.n_nodes, sizeof(AbsCertRecord));
            for (uint32_t i = 0; i < tab.n_nodes; i++) {
                recs[i].state = tab.nodes[i].st;
                recs[i].h = 0u;
                recs[i].phase = 0u;
            }
            if (!cert_write_file(out_cert_path, &hdr, recs, err, sizeof(err))) {
                fprintf(stderr, "write cert failed: %s\n", err);
                free(recs);
                rgt_free(&tab);
                return 1;
            }
            free(recs);
            printf("Wrote region certificate: %s (%u members, %.2f MiB)\n",
                   out_cert_path, tab.n_nodes,
                   (double)(sizeof(AbsCertHeader) + (size_t)tab.n_nodes * sizeof(AbsCertRecord)) / (1024.0 * 1024.0));
        }
    } else {
        printf("CLOSE_REGION_INCOMPLETE members=%u key_len=%u time=%.3fs\n",
               tab.n_nodes, pk.len, rg_wall_s() - t0);
    }

    rgt_free(&tab);
    return closed ? 0 : 1;
}
