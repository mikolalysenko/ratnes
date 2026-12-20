/*
 * members.c — Sample-driven abstract member hulls, concrete fixpoint widening,
 *             RLFT-mapped text I/O, and one-step abstract closure analysis.
 *
 * Pure ISO C11, game-agnostic. Links tools/lift/abs (rom.c, step.c) read-only
 * for sound known-bits NMI step verification.
 */

#define _POSIX_C_SOURCE 200809L

#include "members.h"
#include "io.h"
#include "lifted.h"
#include "phi.h"

#include "../abs/cert.h"
#include "../abs/domain.h"
#include "../abs/rom.h"
#include "../abs/state.h"
#include "../abs/step.h"

#include <ctype.h>
#include <dirent.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>

static double now_sec(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec * 1e-9;
}

static char *dup_str(const char *s) {
    size_t n = strlen(s) + 1;
    char *p = (char *)malloc(n);
    if (p) memcpy(p, s, n);
    return p;
}

static inline uint64_t xorshift64(uint64_t *s) {
    uint64_t x = *s;
    x ^= x << 13;
    x ^= x >> 7;
    x ^= x << 17;
    *s = x;
    return x;
}

static const char *node_name_safe(const PhiSpec *spec, int idx) {
    if (idx == -1) return "END";
    if (idx < 0 || idx >= spec->n_nodes) return "DEFAULT";
    return spec->nodes[idx].name;
}

static uint8_t tri_from_bit(int b) {
    return b ? 1u : 0u;
}

static uint8_t tri_join(uint8_t a, uint8_t b) {
    if (a == b) return a;
    return 2u; /* Any */
}

static uint8_t tri_to_af(uint8_t t) {
    if (t == 0u) return AF_0;
    if (t == 1u) return AF_1;
    return AF_UNK;
}

/* ==================== Node Read-Key Table ==================== */

#define MAX_KEY_BYTES 96

typedef struct {
    uint16_t addr[MAX_KEY_BYTES];
    uint8_t  mask[MAX_KEY_BYTES];
    int      n;
} NodeKeyDef;

typedef struct {
    NodeKeyDef end_def;
    NodeKeyDef def_def;
    NodeKeyDef *nodes; /* length spec->n_nodes */
    int n_nodes;
} KeyTable;

static void build_key_def(const uint8_t rmask[GAP_RAM_SIZE], NodeKeyDef *kd) {
    kd->n = 0;
    for (int a = 0; a < GAP_RAM_SIZE; a++) {
        if (rmask[a] != 0u && kd->n < MAX_KEY_BYTES) {
            kd->addr[kd->n] = (uint16_t)a;
            kd->mask[kd->n] = rmask[a];
            kd->n++;
        }
    }
}

typedef struct {
    char     pat[64]; /* "*" = all nodes; else substring match on node name */
    uint16_t addr;
    uint8_t  mask;
} RefineRule;

typedef struct {
    RefineRule *rules;
    int         n;
} RefineSpec;

static int load_refine_spec(const char *path, RefineSpec *out) {
    memset(out, 0, sizeof(*out));
    if (!path) return 0;
    FILE *f = fopen(path, "r");
    if (!f) return -1;
    int cap = 64;
    out->rules = (RefineRule *)calloc((size_t)cap, sizeof(RefineRule));
    char line[256];
    while (fgets(line, sizeof(line), f)) {
        char *p = line;
        while (*p == ' ' || *p == '\t') p++;
        if (*p == '\0' || *p == '\n' || *p == '\r' || *p == '#') continue;
        char t1[64] = "", t2[64] = "";
        int nt = sscanf(p, "%63s %63s", t1, t2);
        if (nt < 1) continue;
        const char *pat = (nt >= 2) ? t1 : "*";
        const char *spec = (nt >= 2) ? t2 : t1;
        if (spec[0] == '$') spec++;
        unsigned addr = 0, mask = 0xFFu;
        if (strchr(spec, ':')) {
            if (sscanf(spec, "%x:%x", &addr, &mask) != 2) continue;
        } else {
            if (sscanf(spec, "%x", &addr) != 1) continue;
        }
        if (addr >= GAP_RAM_SIZE || mask == 0u) continue;
        if (out->n >= cap) {
            cap *= 2;
            out->rules = (RefineRule *)realloc(out->rules, (size_t)cap * sizeof(RefineRule));
        }
        snprintf(out->rules[out->n].pat, sizeof(out->rules[out->n].pat), "%s", pat);
        out->rules[out->n].addr = (uint16_t)addr;
        out->rules[out->n].mask = (uint8_t)(mask & 0xFFu);
        out->n++;
    }
    fclose(f);
    return 0;
}

static void apply_refine_mask(const RefineSpec *rf, const char *node_name, uint8_t rmask[GAP_RAM_SIZE]) {
    if (!rf || rf->n == 0) return;
    for (int i = 0; i < rf->n; i++) {
        if (strcmp(rf->rules[i].pat, "*") == 0 ||
            (node_name && strstr(node_name, rf->rules[i].pat) != NULL)) {
            rmask[rf->rules[i].addr] |= rf->rules[i].mask;
        }
    }
}

static void key_table_init(KeyTable *kt, const PhiSpec *spec, const RefineSpec *rf) {
    uint8_t rmask[GAP_RAM_SIZE];
    phi_node_read_mask(spec, -1, rmask);
    build_key_def(rmask, &kt->end_def);
    phi_node_read_mask(spec, -2, rmask);
    apply_refine_mask(rf, "DEFAULT", rmask);
    build_key_def(rmask, &kt->def_def);

    kt->n_nodes = spec->n_nodes;
    kt->nodes = (NodeKeyDef *)calloc((size_t)(spec->n_nodes > 0 ? spec->n_nodes : 1), sizeof(NodeKeyDef));
    for (int i = 0; i < spec->n_nodes; i++) {
        phi_node_read_mask(spec, i, rmask);
        apply_refine_mask(rf, spec->nodes[i].name, rmask);
        build_key_def(rmask, &kt->nodes[i]);
    }
}

static void key_table_free(KeyTable *kt) {
    free(kt->nodes);
    kt->nodes = NULL;
    kt->n_nodes = 0;
}

static const NodeKeyDef *key_table_get(const KeyTable *kt, int node_idx) {
    if (node_idx == -1) return &kt->end_def;
    if (node_idx < 0 || node_idx >= kt->n_nodes) return &kt->def_def;
    return &kt->nodes[node_idx];
}

/* ==================== Member Hull & Class Table ==================== */

#define MAX_SAMPLES_PER_CLASS 24

typedef struct {
    int32_t  node_idx;
    uint8_t  started_key; /* 0, 1, or 2 (not split) */
    uint8_t  n_bytes;
    uint8_t  vals[MAX_KEY_BYTES];
} ClassKey;

typedef struct {
    uint32_t id;
    int32_t  h;
    int32_t  node_idx;
    char     node_name[PHI_MAX_NAME];
    ClassKey key;

    /* RLFT-aligned hull fields */
    uint8_t  kind;         /* 0=KIND_ZERO, 2=KIND_UNTIL_RTI */
    uint8_t  pc_known;
    uint16_t pc;
    uint8_t  started;      /* TriBool 0/1/2 */
    Ab       a, x, y, s, p, sh0, sh1;
    uint8_t  nmi_enabled;  /* TriBool */
    uint8_t  vblank;
    uint8_t  nmi_pending;
    uint8_t  nmi_inhibit;
    uint8_t  strobe;
    uint8_t  dmc_active;
    uint32_t min_until_tick;
    uint8_t  ram_val[GAP_RAM_SIZE];
    uint8_t  ram_mask[GAP_RAM_SIZE];

    uint64_t samples;

    /* Concrete sample reservoir for fixpoint check */
    GapState *res_st;
    uint8_t  *res_started;
    uint8_t  *res_checked;
    int       res_n;
    int       res_cap;
} MemberEntry;

typedef struct {
    uint32_t src;
    uint32_t dst;
    uint64_t count;
} EdgeRec;

typedef struct {
    MemberEntry *arr;
    uint32_t     n;
    uint32_t     cap;

    /* Open-addressing hash table mapping ClassKey -> member id + 1 (0 = empty) */
    uint32_t    *ht;
    uint32_t     ht_cap;

    /* Directed successor edge hash table (key = (src<<32)|dst) */
    EdgeRec     *edges;
    uint32_t     e_cap;
    uint32_t     e_n;
} ClassTable;

static uint64_t hash_class_key(const ClassKey *k) {
    uint64_t h = 14695981039346656037ULL;
    h ^= (uint64_t)(uint32_t)k->node_idx; h *= 1099511628211ULL;
    h ^= (uint64_t)k->started_key;        h *= 1099511628211ULL;
    h ^= (uint64_t)k->n_bytes;            h *= 1099511628211ULL;
    for (int i = 0; i < (int)k->n_bytes; i++) {
        h ^= (uint64_t)k->vals[i];
        h *= 1099511628211ULL;
    }
    return h;
}

static int eq_class_key(const ClassKey *a, const ClassKey *b) {
    if (a->node_idx != b->node_idx || a->started_key != b->started_key || a->n_bytes != b->n_bytes) {
        return 0;
    }
    return memcmp(a->vals, b->vals, a->n_bytes) == 0;
}

static void make_class_key(const KeyTable *kt, int node_idx, int split_started,
                           uint8_t started, const uint8_t ram[GAP_RAM_SIZE], ClassKey *out) {
    const NodeKeyDef *kd = key_table_get(kt, node_idx);
    out->node_idx = node_idx;
    out->started_key = split_started ? (started ? 1u : 0u) : 2u;
    out->n_bytes = (uint8_t)kd->n;
    for (int i = 0; i < kd->n; i++) {
        out->vals[i] = (uint8_t)(ram[kd->addr[i]] & kd->mask[i]);
    }
}

static void class_table_init(ClassTable *ct) {
    memset(ct, 0, sizeof(*ct));
    ct->cap = 4096;
    ct->arr = (MemberEntry *)calloc(ct->cap, sizeof(MemberEntry));
    ct->ht_cap = 16384;
    ct->ht = (uint32_t *)calloc(ct->ht_cap, sizeof(uint32_t));
    ct->e_cap = 32768;
    ct->edges = (EdgeRec *)calloc(ct->e_cap, sizeof(EdgeRec));
}

static void class_table_free(ClassTable *ct) {
    for (uint32_t i = 0; i < ct->n; i++) {
        free(ct->arr[i].res_st);
        free(ct->arr[i].res_started);
        free(ct->arr[i].res_checked);
    }
    free(ct->arr);
    free(ct->ht);
    free(ct->edges);
    memset(ct, 0, sizeof(*ct));
}

static void class_table_rehash(ClassTable *ct) {
    uint32_t ncap = ct->ht_cap * 2u;
    uint32_t *nht = (uint32_t *)calloc(ncap, sizeof(uint32_t));
    uint32_t mask = ncap - 1u;
    for (uint32_t i = 0; i < ct->n; i++) {
        uint32_t slot = (uint32_t)(hash_class_key(&ct->arr[i].key) & mask);
        while (nht[slot] != 0u) slot = (slot + 1u) & mask;
        nht[slot] = i + 1u;
    }
    free(ct->ht);
    ct->ht = nht;
    ct->ht_cap = ncap;
}

static void edge_table_add(ClassTable *ct, uint32_t src, uint32_t dst) {
    if ((ct->e_n + 1u) * 10u >= ct->e_cap * 7u) {
        uint32_t ncap = ct->e_cap * 2u;
        EdgeRec *ne = (EdgeRec *)calloc(ncap, sizeof(EdgeRec));
        uint32_t mask = ncap - 1u;
        for (uint32_t i = 0; i < ct->e_cap; i++) {
            if (ct->edges[i].count == 0u) continue;
            uint64_t kh = (((uint64_t)ct->edges[i].src << 32) | ct->edges[i].dst) * 11400714819323198485ULL;
            uint32_t slot = (uint32_t)(kh >> 32) & mask;
            while (ne[slot].count != 0u) slot = (slot + 1u) & mask;
            ne[slot] = ct->edges[i];
        }
        free(ct->edges);
        ct->edges = ne;
        ct->e_cap = ncap;
    }
    uint32_t mask = ct->e_cap - 1u;
    uint64_t kh = (((uint64_t)src << 32) | dst) * 11400714819323198485ULL;
    uint32_t slot = (uint32_t)(kh >> 32) & mask;
    while (ct->edges[slot].count != 0u) {
        if (ct->edges[slot].src == src && ct->edges[slot].dst == dst) {
            ct->edges[slot].count++;
            return;
        }
        slot = (slot + 1u) & mask;
    }
    ct->edges[slot].src = src;
    ct->edges[slot].dst = dst;
    ct->edges[slot].count = 1u;
    ct->e_n++;
}

static int member_contains_concrete(const MemberEntry *m, const GapState *st, uint8_t started) {
    if (m->pc_known && m->pc != st->pc) return 0;
    if (m->started != 2u && m->started != tri_from_bit(started)) return 0;
    if (!ab_contains(m->a, st->a) || !ab_contains(m->x, st->x) || !ab_contains(m->y, st->y) ||
        !ab_contains(m->s, st->s) || !ab_contains(m->p, st->p) ||
        !ab_contains(m->sh0, st->shift[0]) || !ab_contains(m->sh1, st->shift[1])) {
        return 0;
    }
    if (m->nmi_enabled != 2u && m->nmi_enabled != tri_from_bit(st->nmi_enabled)) return 0;
    if (m->vblank != 2u && m->vblank != tri_from_bit(st->vblank)) return 0;
    if (m->strobe != 2u && m->strobe != tri_from_bit(st->strobe)) return 0;
    for (int i = 0; i < GAP_RAM_SIZE; i++) {
        if ((uint8_t)(st->ram[i] & m->ram_mask[i]) != m->ram_val[i]) return 0;
    }
    return 1;
}

static int count_ab_drop(Ab before, Ab after) {
    return __builtin_popcount((unsigned)(uint8_t)(before.mask & (uint8_t)~after.mask));
}

static uint64_t member_widen_concrete(MemberEntry *m, const GapState *st, uint8_t started) {
    uint64_t dropped = 0;
    if (m->samples == 0) {
        m->pc_known = 1u;
        m->pc = st->pc;
        m->started = tri_from_bit(started);
        m->a = ab_const(st->a);
        m->x = ab_const(st->x);
        m->y = ab_const(st->y);
        m->s = ab_const(st->s);
        m->p = ab_const((uint8_t)((st->p | 0x20u) & (uint8_t)~0x10u));
        m->sh0 = ab_const(st->shift[0]);
        m->sh1 = ab_const(st->shift[1]);
        m->nmi_enabled = tri_from_bit(st->nmi_enabled);
        m->vblank = tri_from_bit(st->vblank);
        m->nmi_pending = 0u;
        m->nmi_inhibit = 0u;
        m->strobe = tri_from_bit(st->strobe);
        m->dmc_active = 0u;
        m->min_until_tick = 0u;
        memcpy(m->ram_val, st->ram, GAP_RAM_SIZE);
        memset(m->ram_mask, 0xFF, GAP_RAM_SIZE);
        m->samples = 1;
        return 0;
    }
    m->samples++;
    if (m->pc_known && m->pc != st->pc) {
        m->pc_known = 0u;
        m->pc = 0u;
        dropped += 16;
    }
    uint8_t ns = tri_join(m->started, tri_from_bit(started));
    if (ns != m->started) { m->started = ns; dropped++; }

    Ab na = ab_join(m->a, ab_const(st->a)); dropped += (uint64_t)count_ab_drop(m->a, na); m->a = na;
    Ab nx = ab_join(m->x, ab_const(st->x)); dropped += (uint64_t)count_ab_drop(m->x, nx); m->x = nx;
    Ab ny = ab_join(m->y, ab_const(st->y)); dropped += (uint64_t)count_ab_drop(m->y, ny); m->y = ny;
    Ab nsp = ab_join(m->s, ab_const(st->s)); dropped += (uint64_t)count_ab_drop(m->s, nsp); m->s = nsp;
    uint8_t pv = (uint8_t)((st->p | 0x20u) & (uint8_t)~0x10u);
    Ab np = ab_join(m->p, ab_const(pv)); dropped += (uint64_t)count_ab_drop(m->p, np); m->p = np;
    Ab n0 = ab_join(m->sh0, ab_const(st->shift[0])); dropped += (uint64_t)count_ab_drop(m->sh0, n0); m->sh0 = n0;
    Ab n1 = ab_join(m->sh1, ab_const(st->shift[1])); dropped += (uint64_t)count_ab_drop(m->sh1, n1); m->sh1 = n1;

    uint8_t nnmi = tri_join(m->nmi_enabled, tri_from_bit(st->nmi_enabled));
    if (nnmi != m->nmi_enabled) { m->nmi_enabled = nnmi; dropped++; }
    uint8_t nvb = tri_join(m->vblank, tri_from_bit(st->vblank));
    if (nvb != m->vblank) { m->vblank = nvb; dropped++; }
    uint8_t nstr = tri_join(m->strobe, tri_from_bit(st->strobe));
    if (nstr != m->strobe) { m->strobe = nstr; dropped++; }

    for (int i = 0; i < GAP_RAM_SIZE; i++) {
        uint8_t old_m = m->ram_mask[i];
        if (!old_m) continue;
        uint8_t diff = (uint8_t)((m->ram_val[i] ^ st->ram[i]) & old_m);
        if (diff) {
            dropped += (uint64_t)__builtin_popcount((unsigned)diff);
            uint8_t new_m = (uint8_t)(old_m & (uint8_t)~diff);
            m->ram_mask[i] = new_m;
            m->ram_val[i] &= new_m;
        }
    }
    return dropped;
}

static void member_add_sample(MemberEntry *m, const GapState *st, uint8_t started, int max_res) {
    if (m->res_n >= max_res) return;
    if (m->res_n == m->res_cap) {
        int ncap = m->res_cap ? m->res_cap * 2 : 4;
        if (ncap > max_res) ncap = max_res;
        m->res_st = (GapState *)realloc(m->res_st, (size_t)ncap * sizeof(GapState));
        m->res_started = (uint8_t *)realloc(m->res_started, (size_t)ncap);
        m->res_checked = (uint8_t *)realloc(m->res_checked, (size_t)ncap);
        m->res_cap = ncap;
    }
    m->res_st[m->res_n] = *st;
    m->res_started[m->res_n] = started;
    m->res_checked[m->res_n] = 0u;
    m->res_n++;
}

static uint32_t class_table_observe(ClassTable *ct, const PhiSpec *spec, const KeyTable *kt,
                                    const GapState *st, uint8_t started, int split_started,
                                    int max_res, int *is_new_out, uint64_t *bits_dropped_out,
                                    uint64_t *constancy_viols) {
    int node_idx = -2;
    int32_t h = phi_eval(spec, st->ram, &node_idx);
    ClassKey k;
    make_class_key(kt, node_idx, split_started, started, st->ram, &k);

    if ((ct->n + 1u) * 10u >= ct->ht_cap * 7u) class_table_rehash(ct);
    uint32_t mask = ct->ht_cap - 1u;
    uint32_t slot = (uint32_t)(hash_class_key(&k) & mask);
    while (ct->ht[slot] != 0u) {
        uint32_t id = ct->ht[slot] - 1u;
        if (eq_class_key(&ct->arr[id].key, &k)) {
            MemberEntry *m = &ct->arr[id];
            if (m->h != h && constancy_viols) (*constancy_viols)++;
            int outside = !member_contains_concrete(m, st, started);
            uint64_t dr = member_widen_concrete(m, st, started);
            if (outside || m->res_n < 2) {
                member_add_sample(m, st, started, max_res);
            }
            if (is_new_out) *is_new_out = 0;
            if (bits_dropped_out) *bits_dropped_out = dr;
            return id;
        }
        slot = (slot + 1u) & mask;
    }

    if (ct->n == ct->cap) {
        ct->cap *= 2u;
        ct->arr = (MemberEntry *)realloc(ct->arr, (size_t)ct->cap * sizeof(MemberEntry));
    }
    uint32_t id = ct->n++;
    MemberEntry *m = &ct->arr[id];
    memset(m, 0, sizeof(*m));
    m->id = id;
    m->h = h;
    m->node_idx = node_idx;
    snprintf(m->node_name, sizeof(m->node_name), "%s", node_name_safe(spec, node_idx));
    m->key = k;
    m->kind = (h == 0) ? 0u : 2u; /* 0=KIND_ZERO, 2=KIND_UNTIL_RTI */
    member_widen_concrete(m, st, started);
    member_add_sample(m, st, started, max_res);
    ct->ht[slot] = id + 1u;

    if (is_new_out) *is_new_out = 1;
    if (bits_dropped_out) *bits_dropped_out = 0;
    return id;
}

/* ==================== Plain-Text Member Format I/O (RLFT-mapped) ==================== */

static const char *kind_to_str(uint8_t k) {
    switch (k) {
        case 0: return "KIND_ZERO";
        case 1: return "KIND_UNTIL_NMI";
        case 2: return "KIND_UNTIL_RTI";
        case 3: return "KIND_UNTIL_PC";
        case 4: return "KIND_SPLIT";
        default: return "KIND_ZERO";
    }
}

static uint8_t str_to_kind(const char *s) {
    if (strcmp(s, "KIND_ZERO") == 0) return 0u;
    if (strcmp(s, "KIND_UNTIL_NMI") == 0) return 1u;
    if (strcmp(s, "KIND_UNTIL_RTI") == 0) return 2u;
    if (strcmp(s, "KIND_UNTIL_PC") == 0) return 3u;
    if (strcmp(s, "KIND_SPLIT") == 0) return 4u;
    return 2u;
}

static int write_members_file(const char *path, const PhiSpec *spec, const ClassTable *ct) {
    FILE *f = fopen(path, "w");
    if (!f) return -1;
    fprintf(f, "# rlft-members-v1\n");
    fprintf(f, "# goals");
    for (int i = 0; i < spec->n_end_preds; i++) {
        fprintf(f, " %04X:%02X:%02X",
                spec->end_preds[i].addr,
                (unsigned)(uint8_t)spec->end_preds[i].v2,
                (unsigned)(uint8_t)spec->end_preds[i].v1);
    }
    fprintf(f, "\n");
    fprintf(f, "# count %u\n", ct->n);

    for (uint32_t i = 0; i < ct->n; i++) {
        const MemberEntry *m = &ct->arr[i];
        fprintf(f, "id=%u h=%d kind=%s ", m->id, m->h, kind_to_str(m->kind));
        if (m->pc_known) fprintf(f, "pc=%04X ", m->pc);
        else fprintf(f, "pc=* ");
        fprintf(f, "started=%u a=%02X:%02X x=%02X:%02X y=%02X:%02X s=%02X:%02X p=%02X:%02X "
                   "sh0=%02X:%02X sh1=%02X:%02X nmi=%u vb=%u np=%u ni=%u str=%u dmc=%u mut=%u "
                   "node=%s samples=%llu ram=",
                m->started,
                m->a.val, m->a.mask, m->x.val, m->x.mask, m->y.val, m->y.mask,
                m->s.val, m->s.mask, m->p.val, m->p.mask,
                m->sh0.val, m->sh0.mask, m->sh1.val, m->sh1.mask,
                m->nmi_enabled, m->vblank, m->nmi_pending, m->nmi_inhibit,
                m->strobe, m->dmc_active, m->min_until_tick,
                m->node_name, (unsigned long long)m->samples);
        int first = 1;
        for (int a = 0; a < GAP_RAM_SIZE; a++) {
            if (m->ram_mask[a] != 0u) {
                fprintf(f, "%s%04X:%02X:%02X", first ? "" : ",",
                        (unsigned)a, (unsigned)m->ram_val[a], (unsigned)m->ram_mask[a]);
                first = 0;
            }
        }
        if (first) fprintf(f, "-");
        fprintf(f, "\n");
    }
    fclose(f);
    return 0;
}

static int cmp_edge(const void *a, const void *b) {
    const EdgeRec *x = (const EdgeRec *)a;
    const EdgeRec *y = (const EdgeRec *)b;
    if (x->src != y->src) return (x->src < y->src) ? -1 : 1;
    if (x->dst != y->dst) return (x->dst < y->dst) ? -1 : 1;
    return 0;
}

static int write_graph_file(const char *path, const ClassTable *ct) {
    EdgeRec *sorted = (EdgeRec *)malloc((size_t)(ct->e_n > 0 ? ct->e_n : 1) * sizeof(EdgeRec));
    uint32_t k = 0;
    for (uint32_t i = 0; i < ct->e_cap; i++) {
        if (ct->edges[i].count > 0u) sorted[k++] = ct->edges[i];
    }
    qsort(sorted, k, sizeof(EdgeRec), cmp_edge);
    FILE *f = fopen(path, "w");
    if (!f) { free(sorted); return -1; }
    fprintf(f, "# rlft-graph-v1\n");
    fprintf(f, "# edges %u\n", k);
    for (uint32_t i = 0; i < k; i++) {
        fprintf(f, "%u %u %llu\n", sorted[i].src, sorted[i].dst, (unsigned long long)sorted[i].count);
    }
    fclose(f);
    free(sorted);
    return 0;
}

typedef struct {
    MemberEntry *arr;
    uint32_t     n;
    GoalSpec     goal;
} LoadedMembers;

static int parse_ab(const char *s, Ab *out) {
    unsigned v = 0, m = 0;
    if (sscanf(s, "%2x:%2x", &v, &m) != 2) return -1;
    out->val = (uint8_t)(v & m);
    out->mask = (uint8_t)m;
    return 0;
}

static int load_members_file(const char *path, LoadedMembers *out) {
    memset(out, 0, sizeof(*out));
    FILE *f = fopen(path, "r");
    if (!f) return -1;

    uint32_t cap = 4096;
    out->arr = (MemberEntry *)calloc(cap, sizeof(MemberEntry));
    char *line = (char *)malloc(65536);
    if (!out->arr || !line) { free(out->arr); free(line); fclose(f); return -1; }

    while (fgets(line, 65536, f)) {
        char *p = line;
        while (*p && isspace((unsigned char)*p)) p++;
        if (*p == '\0') continue;
        if (*p == '#') {
            if (strncmp(p, "# goals", 7) == 0) {
                char *q = p + 7;
                while (*q) {
                    while (*q && isspace((unsigned char)*q)) q++;
                    if (!*q) break;
                    unsigned a = 0, v = 0, m = 0;
                    if (sscanf(q, "%4x:%2x:%2x", &a, &v, &m) == 3 && out->goal.n_clauses < GOAL_MAX_CLAUSES) {
                        GoalClause *gc = &out->goal.clauses[out->goal.n_clauses++];
                        gc->addr = (uint16_t)(a & 0x7FFu);
                        gc->op = GOAL_OP_EQ;
                        gc->val = (uint8_t)v;
                    }
                    while (*q && !isspace((unsigned char)*q)) q++;
                }
            }
            continue;
        }
        if (out->n == cap) {
            cap *= 2u;
            out->arr = (MemberEntry *)realloc(out->arr, (size_t)cap * sizeof(MemberEntry));
        }
        MemberEntry *m = &out->arr[out->n];
        memset(m, 0, sizeof(*m));
        m->id = out->n;

        char *tok = p;
        while (*tok) {
            while (*tok && isspace((unsigned char)*tok)) tok++;
            if (!*tok) break;
            char *end = tok;
            while (*end && !isspace((unsigned char)*end)) end++;
            char saved = *end;
            *end = '\0';

            if (strncmp(tok, "id=", 3) == 0) m->id = (uint32_t)strtoul(tok + 3, NULL, 10);
            else if (strncmp(tok, "h=", 2) == 0) m->h = (int32_t)strtol(tok + 2, NULL, 10);
            else if (strncmp(tok, "kind=", 5) == 0) m->kind = str_to_kind(tok + 5);
            else if (strncmp(tok, "pc=", 3) == 0) {
                if (tok[3] == '*') { m->pc_known = 0u; m->pc = 0u; }
                else { m->pc_known = 1u; m->pc = (uint16_t)strtoul(tok + 3, NULL, 16); }
            }
            else if (strncmp(tok, "started=", 8) == 0) m->started = (uint8_t)atoi(tok + 8);
            else if (strncmp(tok, "a=", 2) == 0) parse_ab(tok + 2, &m->a);
            else if (strncmp(tok, "x=", 2) == 0) parse_ab(tok + 2, &m->x);
            else if (strncmp(tok, "y=", 2) == 0) parse_ab(tok + 2, &m->y);
            else if (strncmp(tok, "s=", 2) == 0) parse_ab(tok + 2, &m->s);
            else if (strncmp(tok, "p=", 2) == 0) parse_ab(tok + 2, &m->p);
            else if (strncmp(tok, "sh0=", 4) == 0) parse_ab(tok + 4, &m->sh0);
            else if (strncmp(tok, "sh1=", 4) == 0) parse_ab(tok + 4, &m->sh1);
            else if (strncmp(tok, "nmi=", 4) == 0) m->nmi_enabled = (uint8_t)atoi(tok + 4);
            else if (strncmp(tok, "vb=", 3) == 0) m->vblank = (uint8_t)atoi(tok + 3);
            else if (strncmp(tok, "np=", 3) == 0) m->nmi_pending = (uint8_t)atoi(tok + 3);
            else if (strncmp(tok, "ni=", 3) == 0) m->nmi_inhibit = (uint8_t)atoi(tok + 3);
            else if (strncmp(tok, "str=", 4) == 0) m->strobe = (uint8_t)atoi(tok + 4);
            else if (strncmp(tok, "dmc=", 4) == 0) m->dmc_active = (uint8_t)atoi(tok + 4);
            else if (strncmp(tok, "mut=", 4) == 0) m->min_until_tick = (uint32_t)strtoul(tok + 4, NULL, 10);
            else if (strncmp(tok, "node=", 5) == 0) snprintf(m->node_name, sizeof(m->node_name), "%s", tok + 5);
            else if (strncmp(tok, "samples=", 8) == 0) m->samples = (uint64_t)strtoull(tok + 8, NULL, 10);
            else if (strncmp(tok, "ram=", 4) == 0) {
                char *q = tok + 4;
                if (strcmp(q, "-") != 0) {
                    while (*q) {
                        unsigned a = 0, v = 0, mk = 0;
                        if (sscanf(q, "%4x:%2x:%2x", &a, &v, &mk) == 3 && a < GAP_RAM_SIZE) {
                            m->ram_mask[a] = (uint8_t)mk;
                            m->ram_val[a] = (uint8_t)(v & mk);
                        }
                        while (*q && *q != ',') q++;
                        if (*q == ',') q++;
                    }
                }
            }
            *end = saved;
            tok = end;
        }
        out->n++;
    }
    free(line);
    fclose(f);
    return 0;
}

static void member_to_abs_state(const MemberEntry *m, AbsState *st) {
    memset(st, 0, sizeof(*st));
    if (!m->pc_known) {
        state_set_top(st);
        return;
    }
    st->is_top = 0u;
    st->pc = m->pc;
    st->a = m->a;
    st->x = m->x;
    st->y = m->y;
    st->s = m->s;
    st->p = m->p;
    st->p.mask = (uint8_t)(st->p.mask | 0x30u);
    st->p.val  = (uint8_t)(((st->p.val & st->p.mask) | 0x20u) & (uint8_t)~0x10u);
    st->shift[0] = m->sh0;
    st->shift[1] = m->sh1;
    st->strobe = tri_to_af(m->strobe);
    memcpy(st->ram_val.b, m->ram_val, GAP_RAM_SIZE);
    memcpy(st->ram_mask.b, m->ram_mask, GAP_RAM_SIZE);
    state_zero_pad(st);
}

/* ==================== cmd_members (Section 2) ==================== */

static int cmp_str(const void *a, const void *b) {
    return strcmp(*(const char *const *)a, *(const char *const *)b);
}

static const uint8_t MBEAM_INPUTS[20] = {
    0x00, 0x80, 0x81, 0x82, 0x83,
    0x40, 0x41, 0x42, 0x43,
    0xC0, 0xC1, 0xC2, 0xC3,
    0x20, 0xA0, 0x60, 0x10,
    0x90, 0x08, 0x09
};

typedef struct {
    GapState st;
    uint8_t  started;
} MSeed;

typedef struct {
    char     name[PHI_MAX_NAME];
    uint32_t count;
} FamilyStat;

static int cmp_fam_desc(const void *a, const void *b) {
    const FamilyStat *x = (const FamilyStat *)a;
    const FamilyStat *y = (const FamilyStat *)b;
    if (y->count != x->count) return (y->count > x->count) ? 1 : -1;
    return strcmp(x->name, y->name);
}

typedef struct {
    uint32_t ci;
    int32_t  h0;
    uint8_t  started;
    GapState st;
} FpTask;

typedef struct {
    const GapRom   *rom;
    const PhiSpec  *spec;
    const KeyTable *kt;
    ClassTable     *ct;
    const FpTask   *tasks;
    size_t          n_tasks;
    uint8_t         start_bit;
    int             split_started;
    int             max_res;
    uint64_t        round_seed;

    pthread_mutex_t mu;
    size_t          next_idx;
    uint32_t        new_classes;
    uint64_t        bits_dropped;
    uint64_t        constancy_viols;
    uint64_t        step_viols;
} FpCtx;

typedef struct {
    FpCtx *ctx;
    int    tid;
} FpWorkerArg;

static void *fp_worker(void *arg) {
    FpWorkerArg *wa = (FpWorkerArg *)arg;
    FpCtx *ctx = wa->ctx;
    uint64_t rng = ctx->round_seed ^ ((uint64_t)(wa->tid + 1) * 0xBF58476D1CE4E5B9ULL);
    if (rng == 0) rng = 0x9E3779B97F4A7C15ULL;

    GapState *succ = (GapState *)malloc(320 * sizeof(GapState));
    uint8_t  succ_s[320];
    if (!succ) return NULL;

    for (;;) {
        pthread_mutex_lock(&ctx->mu);
        size_t ti = ctx->next_idx++;
        pthread_mutex_unlock(&ctx->mu);
        if (ti >= ctx->n_tasks) break;

        const FpTask *tk = &ctx->tasks[ti];
        int ns = 0;

        /* All 256 P1 inputs */
        for (int p1 = 0; p1 < 256; p1++) {
            GapState nxt = tk->st;
            if (gap_step_fast(ctx->rom, &nxt, (uint8_t)p1, 0) != GAP_OK) continue;
            succ[ns] = nxt;
            succ_s[ns] = tk->started | (((uint8_t)p1 & ctx->start_bit) ? 1u : 0u);
            ns++;
        }
        /* 32 P2 + 32 joint inputs */
        for (int k = 0; k < 32; k++) {
            uint8_t p2 = (uint8_t)((k * 8) ^ (k & 7));
            GapState nxt = tk->st;
            if (gap_step_fast(ctx->rom, &nxt, 0, p2) == GAP_OK) {
                succ[ns] = nxt;
                succ_s[ns] = tk->started | ((p2 & ctx->start_bit) ? 1u : 0u);
                ns++;
            }
            uint64_t r = xorshift64(&rng);
            uint8_t rp1 = (uint8_t)(r & 0xFFu), rp2 = (uint8_t)((r >> 8) & 0xFFu);
            nxt = tk->st;
            if (gap_step_fast(ctx->rom, &nxt, rp1, rp2) == GAP_OK) {
                succ[ns] = nxt;
                succ_s[ns] = tk->started | (((rp1 | rp2) & ctx->start_bit) ? 1u : 0u);
                ns++;
            }
        }

        pthread_mutex_lock(&ctx->mu);
        for (int i = 0; i < ns; i++) {
            int is_new = 0;
            uint64_t dr = 0;
            uint32_t c1 = class_table_observe(ctx->ct, ctx->spec, ctx->kt, &succ[i], succ_s[i],
                                              ctx->split_started, ctx->max_res,
                                              &is_new, &dr, &ctx->constancy_viols);
            edge_table_add(ctx->ct, tk->ci, c1);
            if (is_new) ctx->new_classes++;
            ctx->bits_dropped += dr;
            if (tk->h0 > 1 + ctx->ct->arr[c1].h) ctx->step_viols++;
        }
        pthread_mutex_unlock(&ctx->mu);
    }

    free(succ);
    return NULL;
}

int cmd_members(int argc, char **argv) {
    if (argc < 1) {
        fprintf(stderr, "usage: lift-gap members ROM --phi FILE --pads FILE_OR_DIR "
                        "--out MEMBERS.txt [--graph GRAPH.txt] [--start-bit HEX] "
                        "[--no-split-started] [--seed-stride N] [--all256 N] "
                        "[--beam-starts K] [--beam-width W] [--beam-horizon H] "
                        "[--walks N] [--walk-len L] [--max-samples-per-class K] "
                        "[--max-fixpoint-rounds R]\n");
        return 2;
    }
    const char *rom_path = argv[0];
    const char *phi_path = NULL;
    const char *pads_path = NULL;
    const char *out_path = NULL;
    const char *graph_path = NULL;
    const char *refine_path = NULL;
    uint8_t start_bit = 0x08u;
    int split_started = 1;
    size_t seed_stride = 40;
    size_t all256_n = 2000;
    size_t beam_starts = 200;
    int beam_width = 8;
    int beam_horizon = 16;
    size_t total_walks = 20000;
    int walk_len = 200;
    int max_res = 12;
    int max_fp_rounds = 12;
    int threads = 4;

    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--phi") == 0 && i + 1 < argc) phi_path = argv[++i];
        else if (strcmp(argv[i], "--pads") == 0 && i + 1 < argc) pads_path = argv[++i];
        else if (strcmp(argv[i], "--out") == 0 && i + 1 < argc) out_path = argv[++i];
        else if (strcmp(argv[i], "--graph") == 0 && i + 1 < argc) graph_path = argv[++i];
        else if (strcmp(argv[i], "--refine-key") == 0 && i + 1 < argc) refine_path = argv[++i];
        else if (strcmp(argv[i], "--threads") == 0 && i + 1 < argc) threads = atoi(argv[++i]);
        else if (strcmp(argv[i], "--start-bit") == 0 && i + 1 < argc) start_bit = (uint8_t)strtoul(argv[++i], NULL, 16);
        else if (strcmp(argv[i], "--no-split-started") == 0) split_started = 0;
        else if (strcmp(argv[i], "--seed-stride") == 0 && i + 1 < argc) seed_stride = (size_t)strtoull(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--all256") == 0 && i + 1 < argc) all256_n = (size_t)strtoull(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--beam-starts") == 0 && i + 1 < argc) beam_starts = (size_t)strtoull(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--beam-width") == 0 && i + 1 < argc) beam_width = atoi(argv[++i]);
        else if (strcmp(argv[i], "--beam-horizon") == 0 && i + 1 < argc) beam_horizon = atoi(argv[++i]);
        else if (strcmp(argv[i], "--walks") == 0 && i + 1 < argc) total_walks = (size_t)strtoull(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--walk-len") == 0 && i + 1 < argc) walk_len = atoi(argv[++i]);
        else if (strcmp(argv[i], "--max-samples-per-class") == 0 && i + 1 < argc) max_res = atoi(argv[++i]);
        else if (strcmp(argv[i], "--max-fixpoint-rounds") == 0 && i + 1 < argc) max_fp_rounds = atoi(argv[++i]);
        else { fprintf(stderr, "unknown option '%s'\n", argv[i]); return 2; }
    }
    if (!phi_path || !pads_path || !out_path) {
        fprintf(stderr, "members requires --phi, --pads, and --out\n");
        return 2;
    }
    if (max_res < 1) max_res = 1;
    if (max_res > MAX_SAMPLES_PER_CLASS) max_res = MAX_SAMPLES_PER_CLASS;
    if (threads < 1) threads = 1;
    if (threads > 16) threads = 16;

    char err[256];
    GapRom rom;
    if (gap_load_rom(rom_path, &rom, err, sizeof(err)) != 0) {
        fprintf(stderr, "rom error: %s\n", err);
        return 1;
    }
    PhiSpec *spec = (PhiSpec *)calloc(1, sizeof(*spec));
    if (!spec || phi_load(phi_path, spec, err, sizeof(err)) != 0) {
        fprintf(stderr, "phi error: %s\n", spec ? err : "oom");
        free(spec);
        return 1;
    }

    char *files[256];
    int nf = 0;
    struct stat sb;
    if (stat(pads_path, &sb) != 0) {
        fprintf(stderr, "cannot stat '%s'\n", pads_path);
        phi_free(spec); free(spec);
        return 1;
    }
    if (S_ISDIR(sb.st_mode)) {
        DIR *d = opendir(pads_path);
        if (!d) { phi_free(spec); free(spec); return 1; }
        struct dirent *de;
        while ((de = readdir(d)) != NULL && nf < 256) {
            size_t len = strlen(de->d_name);
            if (len > 4 && strcmp(de->d_name + len - 4, ".pad") == 0) {
                char pbuf[1024];
                snprintf(pbuf, sizeof(pbuf), "%s/%s", pads_path, de->d_name);
                files[nf++] = dup_str(pbuf);
            }
        }
        closedir(d);
        qsort(files, (size_t)nf, sizeof(char *), cmp_str);
    } else {
        files[nf++] = dup_str(pads_path);
    }

    RefineSpec rf;
    if (load_refine_spec(refine_path, &rf) != 0) {
        fprintf(stderr, "cannot open refine key '%s'\n", refine_path);
        for (int fi = 0; fi < nf; fi++) free(files[fi]);
        phi_free(spec); free(spec);
        return 1;
    }

    KeyTable kt;
    key_table_init(&kt, spec, &rf);
    free(rf.rules);
    ClassTable ct;
    class_table_init(&ct);

    double t0 = now_sec();
    size_t seed_cap = 32768, n_seeds = 0;
    MSeed *seeds = (MSeed *)malloc(seed_cap * sizeof(MSeed));
    uint64_t constancy_viols = 0, step_viols = 0, total_obs = 0;
    if (seed_stride == 0) seed_stride = 1;

    /* Phase 1: Replay all pad files */
    for (int fi = 0; fi < nf; fi++) {
        GapPadMovie mv = {NULL, 0};
        if (gap_pad_load(files[fi], &mv, err, sizeof(err)) != 0) continue;
        GapState st;
        if (gap_init(&rom, &st, 500000u) != GAP_OK) { gap_pad_free(&mv); continue; }
        uint8_t started = 0;
        int prev_n = -999;

        for (size_t s = 0; s < mv.count; s++) {
            uint8_t p1 = mv.frames[s].p1, p2 = mv.frames[s].p2;
            uint32_t c0 = class_table_observe(&ct, spec, &kt, &st, started, split_started,
                                              max_res, NULL, NULL, &constancy_viols);
            total_obs++;
            int n0 = ct.arr[c0].node_idx;
            int32_t h0 = ct.arr[c0].h;
            if ((s % seed_stride == 0 || n0 != prev_n) && n_seeds < 65536) {
                if (n_seeds == seed_cap) {
                    seed_cap *= 2;
                    seeds = (MSeed *)realloc(seeds, seed_cap * sizeof(MSeed));
                }
                seeds[n_seeds].st = st;
                seeds[n_seeds].started = started;
                n_seeds++;
            }
            prev_n = n0;

            uint8_t next_started = started | (((p1 | p2) & start_bit) ? 1u : 0u);
            if (gap_step_fast(&rom, &st, p1, p2) != GAP_OK) break;
            started = next_started;
            uint32_t c1 = class_table_observe(&ct, spec, &kt, &st, started, split_started,
                                              max_res, NULL, NULL, &constancy_viols);
            edge_table_add(&ct, c0, c1);
            if (h0 > 1 + ct.arr[c1].h) step_viols++;
        }
        gap_pad_free(&mv);
    }
    printf("members phase1(runs=%d): classes=%u seeds=%zu obs=%llu step_viols=%llu (%.2fs)\n",
           nf, ct.n, n_seeds, (unsigned long long)total_obs, (unsigned long long)step_viols, now_sec() - t0);
    fflush(stdout);

    uint64_t rng = 0x243F6A8885A308D3ULL;

    /* Phase 2: All-256 P1 + 64 P2 sweeps */
    if (all256_n > 0 && n_seeds > 0) {
        double ta = now_sec();
        for (size_t idx = 0; idx < all256_n; idx++) {
            size_t si = (idx * n_seeds) / all256_n;
            const MSeed *sd = &seeds[si];
            uint32_t c0 = class_table_observe(&ct, spec, &kt, &sd->st, sd->started, split_started,
                                              max_res, NULL, NULL, &constancy_viols);
            int32_t h0 = ct.arr[c0].h;
            for (int p1 = 0; p1 < 256; p1++) {
                GapState nxt = sd->st;
                if (gap_step_fast(&rom, &nxt, (uint8_t)p1, 0) != GAP_OK) continue;
                uint8_t ns = sd->started | (((uint8_t)p1 & start_bit) ? 1u : 0u);
                uint32_t c1 = class_table_observe(&ct, spec, &kt, &nxt, ns, split_started,
                                                  max_res, NULL, NULL, &constancy_viols);
                edge_table_add(&ct, c0, c1);
                total_obs++;
                if (h0 > 1 + ct.arr[c1].h) step_viols++;
            }
            for (int k = 0; k < 32; k++) {
                uint8_t p2 = (uint8_t)((k * 8) ^ (k & 7));
                GapState nxt = sd->st;
                if (gap_step_fast(&rom, &nxt, 0, p2) == GAP_OK) {
                    uint8_t ns = sd->started | ((p2 & start_bit) ? 1u : 0u);
                    uint32_t c1 = class_table_observe(&ct, spec, &kt, &nxt, ns, split_started,
                                                      max_res, NULL, NULL, &constancy_viols);
                    edge_table_add(&ct, c0, c1);
                    total_obs++;
                    if (h0 > 1 + ct.arr[c1].h) step_viols++;
                }
                uint64_t r = xorshift64(&rng);
                uint8_t rp1 = (uint8_t)(r & 0xFFu), rp2 = (uint8_t)((r >> 8) & 0xFFu);
                nxt = sd->st;
                if (gap_step_fast(&rom, &nxt, rp1, rp2) == GAP_OK) {
                    uint8_t ns = sd->started | (((rp1 | rp2) & start_bit) ? 1u : 0u);
                    uint32_t c1 = class_table_observe(&ct, spec, &kt, &nxt, ns, split_started,
                                                      max_res, NULL, NULL, &constancy_viols);
                    edge_table_add(&ct, c0, c1);
                    total_obs++;
                    if (h0 > 1 + ct.arr[c1].h) step_viols++;
                }
            }
        }
        printf("members phase2(all256=%zu): classes=%u obs=%llu step_viols=%llu (%.2fs)\n",
               all256_n, ct.n, (unsigned long long)total_obs, (unsigned long long)step_viols, now_sec() - ta);
        fflush(stdout);
    }

    /* Phase 3: Beam search */
    if (beam_starts > 0 && n_seeds > 0) {
        double ta = now_sec();
        MSeed *cur_b = (MSeed *)malloc((size_t)beam_width * sizeof(MSeed));
        MSeed *nxt_b = (MSeed *)malloc((size_t)beam_width * 20u * sizeof(MSeed));
        int32_t *nxt_sc = (int32_t *)malloc((size_t)beam_width * 20u * sizeof(int32_t));
        uint64_t *nxt_hs = (uint64_t *)malloc((size_t)beam_width * 20u * sizeof(uint64_t));
        for (size_t idx = 0; idx < beam_starts; idx++) {
            size_t si = (idx * n_seeds) / beam_starts;
            cur_b[0] = seeds[si];
            int cur_n = 1;
            int32_t h_root = phi_eval(spec, seeds[si].st.ram, NULL);
            for (int d = 0; d < beam_horizon; d++) {
                int nc = 0;
                for (int bi = 0; bi < cur_n; bi++) {
                    uint32_t c0 = class_table_observe(&ct, spec, &kt, &cur_b[bi].st, cur_b[bi].started,
                                                      split_started, max_res, NULL, NULL, &constancy_viols);
                    int32_t h0 = ct.arr[c0].h;
                    for (int ii = 0; ii < 20; ii++) {
                        uint8_t p1 = MBEAM_INPUTS[ii];
                        GapState nxt = cur_b[bi].st;
                        if (gap_step_fast(&rom, &nxt, p1, 0) != GAP_OK) continue;
                        uint8_t ns = cur_b[bi].started | ((p1 & start_bit) ? 1u : 0u);
                        uint32_t c1 = class_table_observe(&ct, spec, &kt, &nxt, ns, split_started,
                                                          max_res, NULL, NULL, &constancy_viols);
                        edge_table_add(&ct, c0, c1);
                        total_obs++;
                        if (h0 > 1 + ct.arr[c1].h) step_viols++;
                        nxt_b[nc].st = nxt;
                        nxt_b[nc].started = ns;
                        nxt_sc[nc] = h_root - ct.arr[c1].h - (d + 1);
                        nxt_hs[nc] = gap_state_hash(&nxt);
                        nc++;
                    }
                }
                /* Pick top beam_width distinct hashes by score */
                cur_n = 0;
                for (int k = 0; k < beam_width && k < nc; k++) {
                    int best_i = -1;
                    for (int j = 0; j < nc; j++) {
                        if (nxt_hs[j] == 0xFFFFFFFFFFFFFFFFULL) continue;
                        if (best_i < 0 || nxt_sc[j] > nxt_sc[best_i]) best_i = j;
                    }
                    if (best_i < 0) break;
                    uint64_t bh = nxt_hs[best_i];
                    cur_b[cur_n++] = nxt_b[best_i];
                    for (int j = 0; j < nc; j++) {
                        if (nxt_hs[j] == bh) nxt_hs[j] = 0xFFFFFFFFFFFFFFFFULL;
                    }
                }
            }
        }
        free(cur_b); free(nxt_b); free(nxt_sc); free(nxt_hs);
        printf("members phase3(beam=%zu): classes=%u obs=%llu step_viols=%llu (%.2fs)\n",
               beam_starts, ct.n, (unsigned long long)total_obs, (unsigned long long)step_viols, now_sec() - ta);
        fflush(stdout);
    }

    /* Phase 4: Random walks */
    if (total_walks > 0 && n_seeds > 0) {
        double ta = now_sec();
        for (size_t w = 0; w < total_walks; w++) {
            size_t si = (size_t)(xorshift64(&rng) % n_seeds);
            GapState cur = seeds[si].st;
            uint8_t cur_s = seeds[si].started;
            int style = (int)(w & 3u);
            uint8_t held_p1 = 0;
            int hold_rem = 0;
            uint32_t c0 = class_table_observe(&ct, spec, &kt, &cur, cur_s, split_started,
                                              max_res, NULL, NULL, &constancy_viols);
            for (int stp = 0; stp < walk_len; stp++) {
                uint64_t r = xorshift64(&rng);
                uint8_t p1, p2 = 0;
                if (style == 0) { p1 = (uint8_t)(r & 0xFFu); p2 = (uint8_t)((r >> 8) & 0xFFu); }
                else if (style == 1) { p1 = MBEAM_INPUTS[r % 20u]; if ((r & 0xFF00u) == 0) p2 = (uint8_t)((r >> 16) & 0xFFu); }
                else if (style == 2) {
                    if (hold_rem <= 0) {
                        held_p1 = ((r & 3u) == 0) ? (uint8_t)((r >> 8) & 0xFFu) : MBEAM_INPUTS[(r >> 8) % 20u];
                        hold_rem = 1 + (int)((r >> 16) & 15u);
                    }
                    p1 = held_p1; hold_rem--;
                } else { p1 = (uint8_t)(r & 0xFFu); }

                int32_t h0 = ct.arr[c0].h;
                if (gap_step_fast(&rom, &cur, p1, p2) != GAP_OK) break;
                cur_s |= (((p1 | p2) & start_bit) ? 1u : 0u);
                uint32_t c1 = class_table_observe(&ct, spec, &kt, &cur, cur_s, split_started,
                                                  max_res, NULL, NULL, &constancy_viols);
                edge_table_add(&ct, c0, c1);
                total_obs++;
                if (h0 > 1 + ct.arr[c1].h) step_viols++;
                c0 = c1;
            }
        }
        printf("members phase4(walks=%zu len=%d): classes=%u obs=%llu step_viols=%llu (%.2fs)\n",
               total_walks, walk_len, ct.n, (unsigned long long)total_obs, (unsigned long long)step_viols, now_sec() - ta);
        fflush(stdout);
    }

    /* Concrete verification & fixpoint widening over all stored class samples (multi-threaded) */
    uint64_t fp_total_bits = 0;
    uint32_t fp_total_new_classes = 0;
    int fp_rounds = 0;
    for (int round = 1; round <= max_fp_rounds; round++) {
        double tr = now_sec();
        uint32_t n_start = ct.n;
        size_t n_tasks = 0;
        for (uint32_t ci = 0; ci < n_start; ci++) {
            for (int ri = 0; ri < ct.arr[ci].res_n; ri++) {
                if (!ct.arr[ci].res_checked[ri]) n_tasks++;
            }
        }
        if (n_tasks == 0) {
            fp_rounds = round;
            printf("fixpoint round %d: samples_checked=0 new_classes=0 bits_dropped=0 total_classes=%u (0.00s)\n",
                   round, ct.n);
            fflush(stdout);
            break;
        }
        FpTask *tasks = (FpTask *)malloc(n_tasks * sizeof(FpTask));
        if (!tasks) { fprintf(stderr, "out of memory for fixpoint tasks\n"); break; }
        size_t tk_i = 0;
        for (uint32_t ci = 0; ci < n_start; ci++) {
            for (int ri = 0; ri < ct.arr[ci].res_n; ri++) {
                if (ct.arr[ci].res_checked[ri]) continue;
                ct.arr[ci].res_checked[ri] = 1u;
                tasks[tk_i].ci = ci;
                tasks[tk_i].h0 = ct.arr[ci].h;
                tasks[tk_i].started = ct.arr[ci].res_started[ri];
                tasks[tk_i].st = ct.arr[ci].res_st[ri];
                tk_i++;
            }
        }

        FpCtx fctx;
        memset(&fctx, 0, sizeof(fctx));
        fctx.rom = &rom;
        fctx.spec = spec;
        fctx.kt = &kt;
        fctx.ct = &ct;
        fctx.tasks = tasks;
        fctx.n_tasks = n_tasks;
        fctx.start_bit = start_bit;
        fctx.split_started = split_started;
        fctx.max_res = max_res;
        fctx.round_seed = xorshift64(&rng);
        pthread_mutex_init(&fctx.mu, NULL);

        pthread_t th[16];
        FpWorkerArg wargs[16];
        for (int t = 0; t < threads; t++) {
            wargs[t].ctx = &fctx;
            wargs[t].tid = t;
            pthread_create(&th[t], NULL, fp_worker, &wargs[t]);
        }
        for (int t = 0; t < threads; t++) pthread_join(th[t], NULL);
        pthread_mutex_destroy(&fctx.mu);
        free(tasks);

        constancy_viols += fctx.constancy_viols;
        step_viols += fctx.step_viols;
        fp_rounds = round;
        fp_total_new_classes += fctx.new_classes;
        fp_total_bits += fctx.bits_dropped;
        printf("fixpoint round %d: samples_checked=%zu new_classes=%u bits_dropped=%llu total_classes=%u (%.2fs)\n",
               round, n_tasks, fctx.new_classes,
               (unsigned long long)fctx.bits_dropped, ct.n, now_sec() - tr);
        fflush(stdout);
        if (fctx.new_classes == 0 && fctx.bits_dropped == 0) break;
    }

    /* Write outputs */
    if (write_members_file(out_path, spec, &ct) != 0) {
        fprintf(stderr, "failed to write '%s'\n", out_path);
    }
    if (graph_path && write_graph_file(graph_path, &ct) != 0) {
        fprintf(stderr, "failed to write '%s'\n", graph_path);
    }

    /* Compute & print summary statistics */
    uint64_t total_known_bits = 0, sum_full = 0, sum_part = 0, sum_unk = 0;
    uint32_t lt10 = 0, lt100 = 0, lt1000 = 0, ge1000 = 0;
    FamilyStat *fams = (FamilyStat *)calloc((size_t)(ct.n > 0 ? ct.n : 1), sizeof(FamilyStat));
    uint32_t n_fams = 0;

    for (uint32_t i = 0; i < ct.n; i++) {
        const MemberEntry *m = &ct.arr[i];
        if (m->samples < 10) lt10++;
        if (m->samples < 100) lt100++;
        else if (m->samples < 1000) lt1000++;
        else ge1000++;

        for (int a = 0; a < GAP_RAM_SIZE; a++) {
            uint8_t mk = m->ram_mask[a];
            if (mk == 0xFFu) { sum_full++; total_known_bits += 8; }
            else if (mk == 0x00u) { sum_unk++; }
            else { sum_part++; total_known_bits += (uint64_t)__builtin_popcount((unsigned)mk); }
        }
        total_known_bits += (uint64_t)(__builtin_popcount((unsigned)m->a.mask) +
                                       __builtin_popcount((unsigned)m->x.mask) +
                                       __builtin_popcount((unsigned)m->y.mask) +
                                       __builtin_popcount((unsigned)m->s.mask) +
                                       __builtin_popcount((unsigned)m->p.mask) +
                                       __builtin_popcount((unsigned)m->sh0.mask) +
                                       __builtin_popcount((unsigned)m->sh1.mask));

        uint32_t fi = 0;
        for (; fi < n_fams; fi++) {
            if (strcmp(fams[fi].name, m->node_name) == 0) { fams[fi].count++; break; }
        }
        if (fi == n_fams) {
            snprintf(fams[n_fams].name, sizeof(fams[n_fams].name), "%s", m->node_name);
            fams[n_fams].count = 1;
            n_fams++;
        }
    }
    qsort(fams, n_fams, sizeof(FamilyStat), cmp_fam_desc);

    struct stat st_out;
    unsigned long long fsize = (stat(out_path, &st_out) == 0) ? (unsigned long long)st_out.st_size : 0ULL;
    double denom = ct.n > 0 ? (double)ct.n : 1.0;

    printf("MEMBERS_SUMMARY: classes=%u edges=%u total_known_bits=%llu avg_full=%.1f avg_part=%.1f avg_unk=%.1f "
           "lt10=%u lt100=%u lt1000=%u ge1000=%u fp_rounds=%d fp_new_classes=%u fp_bits_dropped=%llu "
           "constancy_viols=%llu step_viols=%llu file_bytes=%llu time=%.2fs\n",
           ct.n, ct.e_n, (unsigned long long)total_known_bits,
           (double)sum_full / denom, (double)sum_part / denom, (double)sum_unk / denom,
           lt10, lt100, lt1000, ge1000,
           fp_rounds, fp_total_new_classes, (unsigned long long)fp_total_bits,
           (unsigned long long)constancy_viols, (unsigned long long)step_viols,
           fsize, now_sec() - t0);
    printf("TOP_FAMILIES:");
    for (uint32_t i = 0; i < n_fams && i < 10; i++) {
        printf(" %s=%u", fams[i].name, fams[i].count);
    }
    printf("\n");

    free(fams);
    free(seeds);
    for (int fi = 0; fi < nf; fi++) free(files[fi]);
    class_table_free(&ct);
    key_table_free(&kt);
    phi_free(spec);
    free(spec);
    return (constancy_viols == 0 && step_viols == 0) ? 0 : 1;
}

/* ==================== cmd_abs_close (Section 3) ==================== */

typedef enum {
    OUT_ZERO = 0,
    OUT_CLOSED,
    OUT_UNSAFE,
    OUT_GIVEUP,
    OUT_ESCAPE
} CloseOutcome;

typedef struct {
    CloseOutcome outcome;
    uint32_t     n_exits;
    GiveUpReason gu_reason;
    uint16_t     gu_pc;
    uint8_t      gu_op;
    UnsafeReason un_reason;
    SideCondError sc_err;
    uint16_t     un_pc;
    uint8_t      un_op;
    int32_t      best_target;
    uint32_t     esc_bytes;
    int          closed_by_widen;
    uint8_t      esc_ram[GAP_RAM_SIZE]; /* bits escaped on best target */
    uint8_t      esc_regs;              /* bitmask: 0=A,1=X,2=Y,3=S,4=P,5=sh0,6=sh1,7=strobe */
} MemberCloseRes;

typedef struct {
    const NromRom      *rom;
    const LoadedMembers *lm;
    const AbsState     *abs_st;
    AbsState           *next_abs;   /* optional: when non-NULL, widen non-locked targets */
    const uint8_t      *lock_masks; /* lm->n * GAP_RAM_SIZE, or NULL */
    StepConfig          cfg;
    int                 widen_test;
    int                 phase_split;
    uint32_t            start_idx;
    uint32_t            end_idx;

    pthread_mutex_t     mu;
    uint32_t            next_idx;
    uint64_t            widen_changed;
    MemberCloseRes     *results;
} CloseCtx;

static int exit_covered_by_member(const AbsState *ex, const AbsState *tgt) {
    return state_subset(ex, tgt) ? 1 : 0;
}

/* Compute mismatching bits of `ex` against `tgt` (how many bits of `tgt` would have to be dropped).
 * Uses 64-bit word scan + early abort when `esc_ram == NULL`. */
static uint32_t exit_escape_bits(const AbsState *ex, const AbsState *tgt,
                                 uint8_t esc_ram[GAP_RAM_SIZE], uint8_t *esc_regs,
                                 const uint8_t *lock_mask, int *hits_lock,
                                 int max_hl, uint32_t max_bits) {
    uint32_t bits = 0;
    uint8_t er = 0;
    int hl = 0;
    if (tgt->is_top) return 0;
    if (ex->is_top || ex->pc != tgt->pc) {
        if (hits_lock) *hits_lock = 1;
        return 1000000u;
    }
    Ab regs_ex[7] = { ex->a, ex->x, ex->y, ex->s, ex->p, ex->shift[0], ex->shift[1] };
    Ab regs_tg[7] = { tgt->a, tgt->x, tgt->y, tgt->s, tgt->p, tgt->shift[0], tgt->shift[1] };
    for (int r = 0; r < 7; r++) {
        uint8_t missing = (uint8_t)(regs_tg[r].mask & (uint8_t)~regs_ex[r].mask);
        uint8_t diff = (uint8_t)((regs_tg[r].val ^ regs_ex[r].val) & regs_tg[r].mask & regs_ex[r].mask);
        uint8_t bad = (uint8_t)(missing | diff);
        if (bad) {
            bits += (uint32_t)__builtin_popcount((unsigned)bad);
            er |= (uint8_t)(1u << r);
        }
    }
    if ((ex->strobe & tgt->strobe) != ex->strobe) {
        bits++;
        er |= 0x80u;
    }
    if (!esc_ram) {
        const uint64_t *lm_w = (const uint64_t *)lock_mask;
        for (uint32_t w = 0; w < RAM_WORDS; w++) {
            uint64_t tm = tgt->ram_mask.w[w];
            if (!tm) continue;
            uint64_t em = ex->ram_mask.w[w];
            uint64_t bad = (tm & ~em) | ((tgt->ram_val.w[w] ^ ex->ram_val.w[w]) & tm & em);
            if (bad) {
                if (lm_w && (bad & lm_w[w])) {
                    hl = 1;
                    if (hl > max_hl) {
                        if (hits_lock) *hits_lock = 1;
                        return 1000000u;
                    }
                }
                bits += (uint32_t)__builtin_popcountll(bad);
                if (hl == max_hl && bits >= max_bits) {
                    if (hits_lock) *hits_lock = hl;
                    return 1000000u;
                }
            }
        }
        if (esc_regs) *esc_regs |= er;
        if (hits_lock) *hits_lock = hl;
        return bits;
    }
    for (int a = 0; a < GAP_RAM_SIZE; a++) {
        uint8_t tm = tgt->ram_mask.b[a];
        if (!tm) continue;
        uint8_t em = ex->ram_mask.b[a];
        uint8_t missing = (uint8_t)(tm & (uint8_t)~em);
        uint8_t diff = (uint8_t)((tgt->ram_val.b[a] ^ ex->ram_val.b[a]) & tm & em);
        uint8_t bad = (uint8_t)(missing | diff);
        if (bad) {
            bits += (uint32_t)__builtin_popcount((unsigned)bad);
            esc_ram[a] |= bad;
            if (lock_mask && (bad & lock_mask[a])) hl = 1;
        }
    }
    if (esc_regs) *esc_regs |= er;
    if (hits_lock) *hits_lock = hl;
    return bits;
}

static void *close_worker(void *arg) {
    CloseCtx *ctx = (CloseCtx *)arg;
    StepResult res;
    step_result_init(&res);
    StepDiag diag;

    for (;;) {
        pthread_mutex_lock(&ctx->mu);
        uint32_t idx = ctx->next_idx++;
        pthread_mutex_unlock(&ctx->mu);
        if (idx >= ctx->end_idx) break;

        const MemberEntry *m = &ctx->lm->arr[idx];
        MemberCloseRes *cr = &ctx->results[idx - ctx->start_idx];
        memset(cr, 0, sizeof(*cr));
        cr->best_target = -1;

        if (m->h == 0 || m->kind == 0u) {
            cr->outcome = OUT_ZERO;
            continue;
        }

        Ab cp0[3], cp1[3];
        int32_t c_cost[3];
        uint8_t c_phase[3];
        int n_cubes = 1;
        if (ctx->phase_split && m->started == 0u) {
            cp0[0] = (Ab){ 0x00u, 0x08u }; cp1[0] = (Ab){ 0x00u, 0x08u }; c_cost[0] = 0; c_phase[0] = 0u;
            cp0[1] = (Ab){ 0x08u, 0x08u }; cp1[1] = ab_top();             c_cost[1] = 1; c_phase[1] = 1u;
            cp0[2] = ab_top();             cp1[2] = (Ab){ 0x08u, 0x08u }; c_cost[2] = 1; c_phase[2] = 1u;
            n_cubes = 3;
        } else {
            cp0[0] = ab_top(); cp1[0] = ab_top(); c_cost[0] = 1;
            c_phase[0] = ctx->phase_split ? 1u : 2u;
        }

        int all_closed = 1;
        int all_widenable = 1;
        int stopped_err = 0;
        for (int ci = 0; ci < n_cubes && !stopped_err; ci++) {
            step_result_clear(&res);
            step_diag_init(&diag);
            abs_step_nmi(ctx->rom, &ctx->abs_st[idx], cp0[ci], cp1[ci], NULL, &ctx->cfg, &res, &diag);
            cr->n_exits += res.n_exits;

            if (res.has_unsafe) {
                cr->outcome = OUT_UNSAFE;
                cr->un_reason = res.unsafe_reason;
                cr->sc_err = res.side_cond_err;
                cr->un_pc = res.unsafe_pc;
                cr->un_op = res.unsafe_opcode;
                stopped_err = 1;
                break;
            }
            if (res.gave_up) {
                cr->outcome = OUT_GIVEUP;
                cr->gu_reason = res.giveup_reason;
                cr->gu_pc = res.giveup_pc;
                cr->gu_op = res.giveup_opcode;
                stopped_err = 1;
                break;
            }

            int32_t min_h = (m->h > c_cost[ci]) ? (m->h - c_cost[ci]) : 0;
            uint8_t want_p = c_phase[ci];
            for (uint32_t ei = 0; ei < res.n_exits; ei++) {
                const AbsState *ex = &res.exits[ei];
                int covered = 0;
                for (uint32_t tj = 0; tj < ctx->lm->n; tj++) {
                    if (ctx->lm->arr[tj].h < min_h) continue;
                    if (want_p != 2u) {
                        uint8_t tp = (ctx->lm->arr[tj].started == 0u) ? 0u : 1u;
                        if (tp != want_p && !(min_h == 0 && ctx->lm->arr[tj].h == 0)) continue;
                    }
                    if (exit_covered_by_member(ex, &ctx->abs_st[tj])) {
                        covered = 1;
                        break;
                    }
                }
                if (covered) continue;
                all_closed = 0;

                /* Find closest target with h >= min_h (preferring one that does not violate locked key bits) */
                uint32_t best_bits = 0xFFFFFFFFu;
                int32_t best_j = -1;
                int best_hl = 1;
                for (uint32_t tj = 0; tj < ctx->lm->n; tj++) {
                    if (ctx->lm->arr[tj].h < min_h) continue;
                    if (want_p != 2u) {
                        uint8_t tp = (ctx->lm->arr[tj].started == 0u) ? 0u : 1u;
                        if (tp != want_p && !(min_h == 0 && ctx->lm->arr[tj].h == 0)) continue;
                    }
                    const uint8_t *lm_ptr = ctx->lock_masks ? (ctx->lock_masks + (size_t)tj * GAP_RAM_SIZE) : NULL;
                    int hl = 0;
                    uint32_t b = exit_escape_bits(ex, &ctx->abs_st[tj], NULL, NULL, lm_ptr, &hl, best_hl, best_bits);
                    if (b < 1000000u) {
                        if (best_j < 0 || (hl < best_hl) || (hl == best_hl && b < best_bits)) {
                            best_j = (int32_t)tj;
                            best_bits = b;
                            best_hl = hl;
                        }
                    }
                }
                if (best_j >= 0) {
                    cr->best_target = best_j;
                    const uint8_t *lm_ptr = ctx->lock_masks ? (ctx->lock_masks + (size_t)best_j * GAP_RAM_SIZE) : NULL;
                    int hl = 0;
                    exit_escape_bits(ex, &ctx->abs_st[best_j], cr->esc_ram, &cr->esc_regs, lm_ptr, &hl, 2, 1000000u);
                    if (hl) {
                        all_widenable = 0;
                    } else if (ctx->next_abs) {
                        pthread_mutex_lock(&ctx->mu);
                        AbsState joined;
                        state_join(&joined, &ctx->next_abs[best_j], ex);
                        if (!state_eq(&joined, &ctx->next_abs[best_j])) {
                            ctx->next_abs[best_j] = joined;
                            ctx->widen_changed++;
                        }
                        pthread_mutex_unlock(&ctx->mu);
                    }
                } else {
                    all_widenable = 0;
                }
            }
        }
        if (stopped_err) continue;
        if (all_closed) {
            cr->outcome = OUT_CLOSED;
        } else {
            cr->outcome = OUT_ESCAPE;
            cr->closed_by_widen = all_widenable;
            for (int a = 0; a < GAP_RAM_SIZE; a++) {
                if (cr->esc_ram[a]) cr->esc_bytes++;
            }
        }
    }

    step_result_free(&res);
    return NULL;
}

typedef struct {
    int      kind; /* 0=giveup, 1=unsafe */
    uint8_t  reason;
    uint8_t  sub;
    uint16_t pc;
    uint8_t  op;
    uint32_t count;
} ReasonKey;

static int cmp_reason_desc(const void *a, const void *b) {
    const ReasonKey *x = (const ReasonKey *)a;
    const ReasonKey *y = (const ReasonKey *)b;
    if (y->count != x->count) return (y->count > x->count) ? 1 : -1;
    return (x->pc < y->pc) ? -1 : (x->pc > y->pc ? 1 : 0);
}

typedef struct {
    uint16_t addr;
    uint32_t count;
} AddrCount;

static int cmp_addr_desc(const void *a, const void *b) {
    const AddrCount *x = (const AddrCount *)a;
    const AddrCount *y = (const AddrCount *)b;
    if (y->count != x->count) return (y->count > x->count) ? 1 : -1;
    return (x->addr < y->addr) ? -1 : 1;
}

int cmd_abs_close(int argc, char **argv) {
    if (argc < 1) {
        fprintf(stderr, "usage: lift-gap abs-close ROM --members FILE [--phi FILE] [--threads 4] "
                        "[--max-paths 2048] [--max-exits 512] [--max-instrs 100000] "
                        "[--max-total-instrs 2000000] [--out-escapes FILE]\n");
        return 2;
    }
    const char *rom_path = argv[0];
    const char *members_path = NULL;
    const char *phi_path = NULL;
    const char *refine_path = NULL;
    const char *out_escapes = NULL;
    const char *export_cert = NULL;
    int threads = 4;
    int widen_rounds = 0;
    uint32_t start_idx = 0;
    uint32_t end_idx = 0xFFFFFFFFu;
    StepConfig cfg = step_config_default();

    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--members") == 0 && i + 1 < argc) members_path = argv[++i];
        else if (strcmp(argv[i], "--phi") == 0 && i + 1 < argc) phi_path = argv[++i];
        else if (strcmp(argv[i], "--refine-key") == 0 && i + 1 < argc) refine_path = argv[++i];
        else if (strcmp(argv[i], "--out-escapes") == 0 && i + 1 < argc) out_escapes = argv[++i];
        else if (strcmp(argv[i], "--export-cert") == 0 && i + 1 < argc) export_cert = argv[++i];
        else if (strcmp(argv[i], "--start-idx") == 0 && i + 1 < argc) start_idx = (uint32_t)strtoul(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--end-idx") == 0 && i + 1 < argc) end_idx = (uint32_t)strtoul(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--threads") == 0 && i + 1 < argc) threads = atoi(argv[++i]);
        else if (strcmp(argv[i], "--widen-rounds") == 0 && i + 1 < argc) widen_rounds = atoi(argv[++i]);
        else if (strcmp(argv[i], "--max-paths") == 0 && i + 1 < argc) cfg.max_paths = (uint32_t)strtoul(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--max-exits") == 0 && i + 1 < argc) cfg.max_exits = (uint32_t)strtoul(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--max-instrs") == 0 && i + 1 < argc) cfg.max_instrs = (uint32_t)strtoul(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--max-total-instrs") == 0 && i + 1 < argc) cfg.max_total_instrs = strtoull(argv[++i], NULL, 10);
        else { fprintf(stderr, "unknown option '%s'\n", argv[i]); return 2; }
    }
    if (!members_path) {
        fprintf(stderr, "abs-close requires --members\n");
        return 2;
    }
    if (threads < 1) threads = 1;
    if (threads > 16) threads = 16;

    char err[256];
    NromRom nrom;
    if (!rom_load_file(rom_path, &nrom, err, sizeof(err))) {
        fprintf(stderr, "rom error: %s\n", err);
        return 1;
    }
    LoadedMembers lm;
    if (load_members_file(members_path, &lm) != 0) {
        fprintf(stderr, "failed to load members '%s'\n", members_path);
        return 1;
    }
    if (lm.goal.n_clauses > 0) cfg.goal = &lm.goal;
    if (start_idx > lm.n) start_idx = lm.n;
    if (end_idx > lm.n) end_idx = lm.n;
    if (end_idx < start_idx) end_idx = start_idx;
    uint32_t span = end_idx - start_idx;

    /* Optional locked key masks from .phi (+ --refine-key) so widening never weakens key bits */
    uint8_t *lock_masks = NULL;
    if (phi_path) {
        RefineSpec rf;
        if (load_refine_spec(refine_path, &rf) != 0) {
            fprintf(stderr, "cannot open refine key '%s'\n", refine_path);
            free(lm.arr);
            return 1;
        }
        PhiSpec *spec = (PhiSpec *)calloc(1, sizeof(*spec));
        if (spec && phi_load(phi_path, spec, err, sizeof(err)) == 0) {
            lock_masks = (uint8_t *)calloc((size_t)(lm.n > 0 ? lm.n : 1), GAP_RAM_SIZE);
            for (uint32_t i = 0; i < lm.n; i++) {
                int ni = phi_find_node(spec, lm.arr[i].node_name);
                if (strcmp(lm.arr[i].node_name, "END") == 0) ni = -1;
                uint8_t *dst = lock_masks + (size_t)i * GAP_RAM_SIZE;
                phi_node_read_mask(spec, ni, dst);
                apply_refine_mask(&rf, lm.arr[i].node_name, dst);
            }
            phi_free(spec);
        }
        free(spec);
        free(rf.rules);
    }

    AbsState *abs_st = (AbsState *)calloc((size_t)(lm.n > 0 ? lm.n : 1), sizeof(AbsState));
    AbsState *next_abs = NULL;
    if (widen_rounds > 0) {
        next_abs = (AbsState *)calloc((size_t)(lm.n > 0 ? lm.n : 1), sizeof(AbsState));
    }
    for (uint32_t i = 0; i < lm.n; i++) {
        member_to_abs_state(&lm.arr[i], &abs_st[i]);
    }

    /* When exporting a RATABS01 certificate, ensure post-reset exit(s) are covered by
     * their matching phase-0 member before running widen_rounds (e.g., unknown post-reset
     * shift/strobe registers). */
    if (export_cert) {
        StepResult rres; step_result_init(&rres);
        StepDiag rdiag; step_diag_init(&rdiag);
        uint32_t prem_nmi = 0;
        if (abs_run_reset(&nrom, 0x00u, &cfg, &rres, &rdiag, &prem_nmi)) {
            for (uint32_t e = 0; e < rres.n_exits; e++) {
                int32_t best_j = -1;
                uint32_t best_b = 0xFFFFFFFFu;
                for (uint32_t i = 0; i < lm.n; i++) {
                    if (lm.arr[i].started != 0u || lm.arr[i].h <= 0) continue;
                    const uint8_t *lm_ptr = lock_masks ? (lock_masks + (size_t)i * GAP_RAM_SIZE) : NULL;
                    int hl = 0;
                    uint32_t b = exit_escape_bits(&rres.exits[e], &abs_st[i], NULL, NULL, lm_ptr, &hl, 0, best_b);
                    if (hl == 0 && b < best_b) { best_b = b; best_j = (int32_t)i; }
                }
                if (best_j >= 0) {
                    AbsState joined;
                    state_join(&joined, &abs_st[best_j], &rres.exits[e]);
                    abs_st[best_j] = joined;
                }
            }
        }
        step_result_free(&rres);
    }

    double t0 = now_sec();
    CloseCtx ctx;
    memset(&ctx, 0, sizeof(ctx));
    ctx.rom = &nrom;
    ctx.lm = &lm;
    ctx.abs_st = abs_st;
    ctx.lock_masks = lock_masks;
    ctx.cfg = cfg;
    ctx.widen_test = 1;
    ctx.phase_split = (export_cert != NULL) ? 1 : 0;
    ctx.start_idx = start_idx;
    ctx.end_idx = end_idx;
    pthread_mutex_init(&ctx.mu, NULL);
    ctx.results = (MemberCloseRes *)calloc((size_t)(span > 0 ? span : 1), sizeof(MemberCloseRes));

    pthread_t th[16];
    for (int round = 0; round <= widen_rounds; round++) {
        memset(ctx.results, 0, (size_t)(span > 0 ? span : 1) * sizeof(MemberCloseRes));
        ctx.next_idx = start_idx;
        ctx.widen_changed = 0;
        if (round < widen_rounds && next_abs) {
            memcpy(next_abs, abs_st, (size_t)(lm.n > 0 ? lm.n : 1) * sizeof(AbsState));
            ctx.next_abs = next_abs;
        } else {
            ctx.next_abs = NULL;
        }
        for (int i = 0; i < threads; i++) pthread_create(&th[i], NULL, close_worker, &ctx);
        for (int i = 0; i < threads; i++) pthread_join(th[i], NULL);

        if (widen_rounds > 0) {
            uint32_t rc_z = 0, rc_c = 0, rc_e = 0, rc_w = 0, rc_g = 0, rc_u = 0;
            for (uint32_t i = 0; i < span; i++) {
                if (ctx.results[i].outcome == OUT_ZERO) rc_z++;
                else if (ctx.results[i].outcome == OUT_CLOSED) rc_c++;
                else if (ctx.results[i].outcome == OUT_ESCAPE) { rc_e++; if (ctx.results[i].closed_by_widen) rc_w++; }
                else if (ctx.results[i].outcome == OUT_GIVEUP) rc_g++;
                else if (ctx.results[i].outcome == OUT_UNSAFE) rc_u++;
            }
            uint32_t stp = span - rc_z;
            printf("WIDEN_ROUND %d: closed=%u/%u (%.1f%%) escape=%u (widenable=%u) giveup=%u unsafe=%u changed=%llu\n",
                   round, rc_c, stp, stp > 0 ? (100.0 * (double)rc_c / (double)stp) : 100.0,
                   rc_e, rc_w, rc_g, rc_u, (unsigned long long)ctx.widen_changed);
            fflush(stdout);
            if (round < widen_rounds && next_abs && ctx.widen_changed > 0) {
                memcpy(abs_st, next_abs, (size_t)(lm.n > 0 ? lm.n : 1) * sizeof(AbsState));
            } else {
                break;
            }
        }
    }

    uint32_t n_zero = 0, n_closed = 0, n_unsafe = 0, n_giveup = 0, n_escape = 0, n_widen_ok = 0;
    ReasonKey reasons[512];
    int n_reasons = 0;
    uint32_t addr_esc[GAP_RAM_SIZE];
    memset(addr_esc, 0, sizeof(addr_esc));
    uint32_t reg_esc[8] = {0};

    for (uint32_t k = 0; k < span; k++) {
        const MemberCloseRes *cr = &ctx.results[k];
        switch (cr->outcome) {
            case OUT_ZERO: n_zero++; break;
            case OUT_CLOSED: n_closed++; break;
            case OUT_UNSAFE: {
                n_unsafe++;
                int found = -1;
                for (int r = 0; r < n_reasons; r++) {
                    if (reasons[r].kind == 1 && reasons[r].reason == (uint8_t)cr->un_reason &&
                        reasons[r].sub == (uint8_t)cr->sc_err && reasons[r].pc == cr->un_pc) {
                        found = r; break;
                    }
                }
                if (found >= 0) reasons[found].count++;
                else if (n_reasons < 512) {
                    reasons[n_reasons++] = (ReasonKey){1, (uint8_t)cr->un_reason, (uint8_t)cr->sc_err, cr->un_pc, cr->un_op, 1};
                }
                break;
            }
            case OUT_GIVEUP: {
                n_giveup++;
                int found = -1;
                for (int r = 0; r < n_reasons; r++) {
                    if (reasons[r].kind == 0 && reasons[r].reason == (uint8_t)cr->gu_reason &&
                        reasons[r].pc == cr->gu_pc) {
                        found = r; break;
                    }
                }
                if (found >= 0) reasons[found].count++;
                else if (n_reasons < 512) {
                    reasons[n_reasons++] = (ReasonKey){0, (uint8_t)cr->gu_reason, 0, cr->gu_pc, cr->gu_op, 1};
                }
                break;
            }
            case OUT_ESCAPE: {
                n_escape++;
                if (cr->closed_by_widen) n_widen_ok++;
                for (int a = 0; a < GAP_RAM_SIZE; a++) if (cr->esc_ram[a]) addr_esc[a]++;
                for (int r = 0; r < 8; r++) if (cr->esc_regs & (1u << r)) reg_esc[r]++;
                break;
            }
        }
    }

    uint32_t stepped = span - n_zero;
    printf("ABS_CLOSE: range=%u..%u total=%u zero=%u stepped=%u closed=%u (%.1f%%) escape=%u (widenable=%u) "
           "giveup=%u unsafe=%u time=%.2fs\n",
           start_idx, end_idx, span, n_zero, stepped, n_closed,
           stepped > 0 ? (100.0 * (double)n_closed / (double)stepped) : 100.0,
           n_escape, n_widen_ok, n_giveup, n_unsafe, now_sec() - t0);

    qsort(reasons, (size_t)n_reasons, sizeof(ReasonKey), cmp_reason_desc);
    if (n_reasons > 0) {
        printf("=== Ranked giveup / unsafe reasons (%d) ===\n", n_reasons);
        for (int r = 0; r < n_reasons && r < 25; r++) {
            if (reasons[r].kind == 0) {
                printf("  GIVEUP count=%-5u pc=$%04X op=$%02X reason=%s\n",
                       reasons[r].count, reasons[r].pc, reasons[r].op,
                       giveup_reason_name((GiveUpReason)reasons[r].reason));
            } else {
                printf("  UNSAFE count=%-5u pc=$%04X op=$%02X reason=%s sub=%s\n",
                       reasons[r].count, reasons[r].pc, reasons[r].op,
                       unsafe_reason_name((UnsafeReason)reasons[r].reason),
                       side_cond_name((SideCondError)reasons[r].sub));
            }
        }
    }

    AddrCount ac[GAP_RAM_SIZE];
    int nac = 0;
    for (int a = 0; a < GAP_RAM_SIZE; a++) {
        if (addr_esc[a] > 0) { ac[nac].addr = (uint16_t)a; ac[nac].count = addr_esc[a]; nac++; }
    }
    qsort(ac, (size_t)nac, sizeof(AddrCount), cmp_addr_desc);
    if (nac > 0) {
        printf("ESCAPE_BYTES: distinct=%d top=", nac);
        for (int i = 0; i < nac && i < 15; i++) {
            printf("%s%04X:%u", i ? "," : "", ac[i].addr, ac[i].count);
        }
        printf("\n");
    }
    static const char *rnames[8] = {"A", "X", "Y", "S", "P", "sh0", "sh1", "strobe"};
    if (n_escape > 0) {
        printf("ESCAPE_REGS:");
        for (int r = 0; r < 8; r++) if (reg_esc[r]) printf(" %s=%u", rnames[r], reg_esc[r]);
        printf("\n");
    }

    if (out_escapes) {
        FILE *ef = fopen(out_escapes, "w");
        if (ef) {
            fprintf(ef, "# abs-close report\n");
            fprintf(ef, "range=%u..%u total=%u zero=%u stepped=%u closed=%u escape=%u widenable=%u giveup=%u unsafe=%u\n",
                    start_idx, end_idx, span, n_zero, stepped, n_closed, n_escape, n_widen_ok, n_giveup, n_unsafe);
            fprintf(ef, "\n[reasons]\n");
            for (int r = 0; r < n_reasons; r++) {
                if (reasons[r].kind == 0) {
                    fprintf(ef, "GIVEUP %u $%04X $%02X %s\n", reasons[r].count, reasons[r].pc,
                            reasons[r].op, giveup_reason_name((GiveUpReason)reasons[r].reason));
                } else {
                    fprintf(ef, "UNSAFE %u $%04X $%02X %s %s\n", reasons[r].count, reasons[r].pc,
                            reasons[r].op, unsafe_reason_name((UnsafeReason)reasons[r].reason),
                            side_cond_name((SideCondError)reasons[r].sub));
                }
            }
            fprintf(ef, "\n[escape_addrs]\n");
            for (int i = 0; i < nac; i++) {
                fprintf(ef, "%04X %u\n", ac[i].addr, ac[i].count);
            }
            fprintf(ef, "\n[per_member]\n");
            for (uint32_t k = 0; k < span; k++) {
                uint32_t i = start_idx + k;
                const MemberCloseRes *cr = &ctx.results[k];
                static const char *onames[5] = {"ZERO", "CLOSED", "UNSAFE", "GIVEUP", "ESCAPE"};
                fprintf(ef, "id=%u node=%s h=%d samples=%llu outcome=%s exits=%u",
                        lm.arr[i].id, lm.arr[i].node_name, lm.arr[i].h,
                        (unsigned long long)lm.arr[i].samples, onames[cr->outcome], cr->n_exits);
                if (cr->outcome == OUT_GIVEUP) {
                    fprintf(ef, " pc=$%04X reason=%s", cr->gu_pc, giveup_reason_name(cr->gu_reason));
                } else if (cr->outcome == OUT_UNSAFE) {
                    fprintf(ef, " pc=$%04X reason=%s sub=%s", cr->un_pc,
                            unsafe_reason_name(cr->un_reason), side_cond_name(cr->sc_err));
                } else if (cr->outcome == OUT_ESCAPE) {
                    fprintf(ef, " best_target=%d esc_bytes=%u widenable=%d",
                            cr->best_target, cr->esc_bytes, cr->closed_by_widen);
                }
                fprintf(ef, "\n");
            }
            fclose(ef);
        }
    }

    if (export_cert) {
        /* Export widened members to RATABS01 binary certificate (CERT_CLOCK_AFTER_START)
         * so tools/lift/abs's standalone lift_abs_check can independently check closure! */
        uint32_t n_rec = 0;
        for (uint32_t i = 0; i < lm.n; i++) {
            if (lm.arr[i].h > 0 && lm.arr[i].kind != 0u) n_rec++;
        }
        AbsCertRecord *recs = (AbsCertRecord *)calloc((size_t)(n_rec + 1u), sizeof(AbsCertRecord));
        uint32_t pos = 0;
        uint32_t init_idx = 0;
        uint32_t bound_t = 0;
        /* Determine post-reset PC/state to find init_index cleanly */
        StepResult rres; step_result_init(&rres);
        StepDiag rdiag; step_diag_init(&rdiag);
        uint32_t prem_nmi = 0;
        bool has_rst = abs_run_reset(&nrom, 0x00u, &cfg, &rres, &rdiag, &prem_nmi);
        int found_init = 0;
        for (uint32_t i = 0; i < lm.n; i++) {
            if (lm.arr[i].h <= 0 || lm.arr[i].kind == 0u) continue;
            AbsCertRecord *rec = &recs[pos];
            rec->state = abs_st[i];
            state_zero_pad(&rec->state);
            rec->h = (uint32_t)lm.arr[i].h;
            rec->phase = (lm.arr[i].started == 0u) ? 0u : 1u;
            if (!found_init && rec->phase == 0u && has_rst && rres.n_exits > 0u &&
                state_subset(&rres.exits[0], &rec->state)) {
                init_idx = pos;
                bound_t = rec->h;
                found_init = 1;
            }
            pos++;
        }
        /* Append required Top member (h = 0, phase = 1) */
        state_set_top(&recs[pos].state);
        recs[pos].h = 0u;
        recs[pos].phase = 1u;
        pos++;
        step_result_free(&rres);

        AbsCertHeader hdr;
        memset(&hdr, 0, sizeof(hdr));
        memcpy(hdr.magic, ABS_CERT_MAGIC, ABS_CERT_MAGIC_LEN);
        hdr.version = ABS_CERT_VERSION;
        hdr.bound_T = bound_t;
        hdr.n_members = pos;
        hdr.init_index = init_idx;
        hdr.clock_mode = CERT_CLOCK_AFTER_START;
        hdr.ram_fill = 0x00u;
        memcpy(hdr.rom_sha1, nrom.sha1, 20);
        memcpy(hdr.prg_sha1, nrom.prg_sha1, 20);
        hdr.read_limit = cfg.read_limit;
        hdr.write_limit = cfg.write_limit;
        hdr.jump_limit = cfg.jump_limit;
        hdr.max_paths = cfg.max_paths;
        hdr.max_instrs = cfg.max_instrs;
        hdr.max_exits = cfg.max_exits;
        hdr.max_total_instrs = cfg.max_total_instrs;
        hdr.goal = lm.goal;
        char cerr[256];
        if (!cert_write_file(export_cert, &hdr, recs, cerr, sizeof(cerr))) {
            fprintf(stderr, "export-cert error: %s\n", cerr);
        } else {
            printf("EXPORT_CERT: path=%s bound_T=%u members=%u init_index=%u\n",
                   export_cert, hdr.bound_T, hdr.n_members, hdr.init_index);
        }
        free(recs);
    }

    pthread_mutex_destroy(&ctx.mu);
    free(ctx.results);
    free(next_abs);
    free(abs_st);
    free(lock_masks);
    free(lm.arr);
    return 0;
}
