/*
 * main.c — sym2: measure and attack per-step facts on the lifted machine L.
 *
 *   sym2 selftest ROM PAD..                 check sym_step against lift_step_fast, step by step
 *   sym2 measure  ROM CFG PAD..             replay runs; per-class advance, writers, area events
 *   sym2 fuzz     ROM CFG OUT [opts] PAD..  random/biased/hold/mutate walks from run snapshots
 *   sym2 beam     ROM CFG OUT [opts] PAD..  beam search maximising the advance of the position
 *   sym2 replay   ROM CFG PAD [--from S] [--to E]   per-step listing with write PCs
 *   sym2 contract ROM SPEC                  exhaustive local contract of one routine
 *   sym2 classes  ROM CFG KEY OUT [opts] -- PAD..  distinct abstract classes reached by walks
 *
 * CFG and SPEC are private files; the formats are in README.md. Nothing here names a game.
 */
#include "core.h"
#include "pad.h"

#include <errno.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>

/* ------------------------------------------------------------------ utilities */

static void die(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    vfprintf(stderr, fmt, ap);
    va_end(ap);
    fputc('\n', stderr);
    exit(2);
}

static double now_sec(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec * 1e-9;
}

static inline uint64_t mix64(uint64_t x) {
    x ^= x >> 33;
    x *= 0xff51afd7ed558ccdULL;
    x ^= x >> 33;
    x *= 0xc4ceb9fe1a85ec53ULL;
    x ^= x >> 33;
    return x;
}

static inline uint64_t rng_next(uint64_t *s) {
    uint64_t x = *s;
    x ^= x << 13;
    x ^= x >> 7;
    x ^= x << 17;
    *s = x;
    return x;
}

static const char *basename_of(const char *p) {
    const char *b = strrchr(p, '/');
    return b ? b + 1 : p;
}

static void pad_str(uint8_t v, char out[9]) {
    static const char c[8] = {'R', 'L', 'D', 'U', 'T', 'S', 'B', 'A'};
    for (int i = 0; i < 8; i++) out[i] = (v & (0x80u >> i)) ? c[i] : '.';
    out[8] = 0;
}

/* ------------------------------------------------------------------ config */

typedef struct {
    int pos_hi, pos_lo, sub;
    int nkey, key[8];
    int narea, area[16];
    int nwatch, watch[64];
    int ntrack, track[8];
} Cfg;

static int parse_hex(const char *s) {
    char *e;
    long v = strtol(s, &e, 16);
    if (e == s || *e || v < 0 || v > 0xFFFF) die("bad hex '%s'", s);
    return (int)v;
}

static int ram_address(const char *s) {
    int v = parse_hex(s);
    if (v >= LIFT_RAM_SIZE) die("RAM address outside 0000..07FF: %s", s);
    return v;
}

static void cfg_load(const char *path, Cfg *c) {
    memset(c, 0, sizeof(*c));
    c->pos_hi = c->pos_lo = c->sub = -1;
    FILE *f = fopen(path, "r");
    if (!f) die("cannot open config %s", path);
    char line[1024];
    while (fgets(line, sizeof line, f)) {
        char *tok[80];
        int n = 0;
        for (char *t = strtok(line, " \t\r\n"); t && n < 80; t = strtok(NULL, " \t\r\n")) {
            if (t[0] == '#') break;
            tok[n++] = t;
        }
        if (n == 0) continue;
        if (!strcmp(tok[0], "pos") && n == 3) {
            c->pos_hi = ram_address(tok[1]);
            c->pos_lo = ram_address(tok[2]);
        } else if (!strcmp(tok[0], "sub") && n == 2) {
            c->sub = ram_address(tok[1]);
        } else if (!strcmp(tok[0], "key")) {
            if (c->nkey + n - 1 > 8) die("at most 8 key bytes");
            for (int i = 1; i < n && c->nkey < 8; i++) c->key[c->nkey++] = ram_address(tok[i]);
        } else if (!strcmp(tok[0], "area")) {
            if (c->narea + n - 1 > 16) die("at most 16 area bytes");
            for (int i = 1; i < n && c->narea < 16; i++) c->area[c->narea++] = ram_address(tok[i]);
        } else if (!strcmp(tok[0], "watch")) {
            if (c->nwatch + n - 1 > 64) die("at most 64 watched bytes");
            for (int i = 1; i < n && c->nwatch < 64; i++) c->watch[c->nwatch++] = ram_address(tok[i]);
        } else if (!strcmp(tok[0], "track")) {
            if (c->ntrack + n - 1 > 8) die("at most 8 tracked bytes");
            for (int i = 1; i < n && c->ntrack < 8; i++) c->track[c->ntrack++] = ram_address(tok[i]);
        } else {
            die("config %s: unknown line '%s'", path, tok[0]);
        }
    }
    fclose(f);
    if (c->pos_hi < 0) die("config %s: no pos line", path);
}

static void cfg_hook(const Cfg *c, SymHook *h) {
    memset(h, 0, sizeof(*h));
    h->stop_pc = -1;
    bits_set(h->watch, (unsigned)c->pos_hi);
    bits_set(h->watch, (unsigned)c->pos_lo);
    if (c->sub >= 0) bits_set(h->watch, (unsigned)c->sub);
    for (int i = 0; i < c->narea; i++) bits_set(h->watch, (unsigned)c->area[i]);
    for (int i = 0; i < c->nwatch; i++) bits_set(h->watch, (unsigned)c->watch[i]);
    for (int i = 0; i < c->ntrack; i++) bits_set(h->watch, (unsigned)c->track[i]);
}

/* ------------------------------------------------------------------ runs */

typedef struct {
    char name[128];
    PadMovie pads;
} Run;

static LiftRom g_rom;
static LiftConfig g_lcfg;
static Cfg g_cfg;
static Run *g_runs;
static int g_nruns;

static void load_rom(const char *path) {
    char err[256];
    if (lift_load_rom(path, &g_rom, err, sizeof err) != 0) die("%s", err);
    g_lcfg = lift_default_config();
}

static void load_runs(int n, char **paths) {
    if (n <= 0) die("expected a step pad after the options");
    g_runs = (Run *)calloc((size_t)n, sizeof(Run));
    if (!g_runs) die("out of memory for runs");
    g_nruns = n;
    for (int i = 0; i < n; i++) {
        char err[256];
        snprintf(g_runs[i].name, sizeof g_runs[i].name, "%s", basename_of(paths[i]));
        if (strlen(basename_of(paths[i])) >= sizeof g_runs[i].name) die("pad basename too long");
        if (pad_load(paths[i], &g_runs[i].pads, err, sizeof err) != 0) die("%s", err);
        if (g_runs[i].pads.count == 0) die("empty step pad %s", paths[i]);
    }
}

static void init_state(LiftState *st) {
    if (lift_init(&g_rom, &g_lcfg, st, NULL) != LIFT_OK) die("lift_init failed");
}

/* ------------------------------------------------------------------ hash map */

typedef struct {
    uint64_t *keys;
    int32_t *vals;
    int cap, n;
} Map;

static void map_init(Map *m, int cap) {
    m->cap = cap;
    m->n = 0;
    m->keys = (uint64_t *)calloc((size_t)cap, 8);
    m->vals = (int32_t *)malloc((size_t)cap * 4);
    if (!m->keys || !m->vals) die("out of memory for table");
    for (int i = 0; i < cap; i++) m->vals[i] = -1;
}

static int map_get(const Map *m, uint64_t k) {
    uint64_t i = mix64(k) & (uint64_t)(m->cap - 1);
    for (;;) {
        if (m->vals[i] < 0) return -1;
        if (m->keys[i] == k) return m->vals[i];
        i = (i + 1) & (uint64_t)(m->cap - 1);
    }
}

static void map_grow(Map *m);

static void map_put(Map *m, uint64_t k, int v) {
    if ((m->n + 1) * 2 > m->cap) map_grow(m);
    uint64_t i = mix64(k) & (uint64_t)(m->cap - 1);
    while (m->vals[i] >= 0 && m->keys[i] != k) i = (i + 1) & (uint64_t)(m->cap - 1);
    if (m->vals[i] < 0) m->n++;
    m->keys[i] = k;
    m->vals[i] = v;
}

static void map_grow(Map *m) {
    Map n2;
    if (m->cap >= 1 << 29) die("too many table entries");
    map_init(&n2, m->cap * 2);
    for (int i = 0; i < m->cap; i++)
        if (m->vals[i] >= 0) map_put(&n2, m->keys[i], m->vals[i]);
    free(m->keys);
    free(m->vals);
    *m = n2;
}

/* ------------------------------------------------------------------ statistics */

typedef struct {
    int32_t run;   /* corpus run index, or -1 for a witness file */
    int32_t step;  /* step index in the run (pre-state is after `step` steps) */
    int32_t file;  /* witness file number, or -1 */
} Wit;

#define HIST_R 64
typedef struct {
    uint8_t keyv[8];
    uint8_t areach;
    uint64_t count;
    int dmin, dmax;
    Wit wmin, wmax;
    uint64_t hist[2 * HIST_R + 1];
    int tumin[8], tumax[8], tsmin[8], tsmax[8];
} ClassStat;

typedef struct {
    uint16_t pc, addr;
    uint64_t count;
    int dmin, dmax;
    int vmin, vmax; /* new value written */
    Wit wit;
} SiteStat;

#define SIG_MAX 8
typedef struct {
    int npc;
    uint16_t pcs[SIG_MAX];
    uint64_t count;
    int dmin, dmax;
    Wit wmax;
} SigStat;

typedef struct {
    uint16_t addr, pc;
    uint8_t oldv, newv;
    uint8_t keyv[8];
    uint64_t count;
    int pmin, pmax; /* pre-step position */
    Wit wmin;
} AreaEv;

typedef struct {
    Map cmap[2], smap, gmap, amap;
    ClassStat *cls;
    int ncls, capcls;
    SiteStat *site;
    int nsite, capsite;
    SigStat *sig;
    int nsig, capsig;
    AreaEv *aev;
    int naev, capaev;
    uint64_t steps, errors[16];
} Stats;

static void stats_init(Stats *s) {
    memset(s, 0, sizeof(*s));
    /* Eight key bytes can use all 64 bits. Partition by the area flag separately. */
    map_init(&s->cmap[0], 1024);
    map_init(&s->cmap[1], 128);
    map_init(&s->smap, 1024);
    map_init(&s->gmap, 1024);
    map_init(&s->amap, 1024);
}

#define GROW(arr, n, cap)                                                   \
    do {                                                                    \
        if ((n) == (cap)) {                                                 \
            (cap) = (cap) ? (cap) * 2 : 256;                                \
            (arr) = realloc((arr), (size_t)(cap) * sizeof(*(arr)));         \
        }                                                                   \
    } while (0)

static inline int get_pos(const LiftState *st) {
    return (st->ram[g_cfg.pos_hi] << 8) | st->ram[g_cfg.pos_lo];
}

/* Novelty events reported by observe() to the caller (who owns the inputs). */
typedef struct {
    int n;
    uint64_t key[8];
    char what[8][160];
} Novel;

/* The baseline (corpus) used to judge novelty; read-only during fuzzing. */
static Stats *g_base = NULL;
static int g_big = 1 << 30; /* report every (writers, delta) pair with delta above this */
static int g_obj_last = 0;  /* beam: rank by the last step's advance first */

static uint64_t class_key(const LiftState *pre, int areach) {
    uint64_t k = (uint64_t)areach;
    for (int i = 0; i < g_cfg.nkey; i++) k = (k << 8) | pre->ram[g_cfg.key[i]];
    return k ^ ((uint64_t)g_cfg.nkey << 60);
}

static void nov_add(Novel *nv, uint64_t key, const char *fmt, ...) {
    if (!nv || nv->n >= 8) return;
    nv->key[nv->n] = key;
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(nv->what[nv->n], sizeof nv->what[0], fmt, ap);
    va_end(ap);
    nv->n++;
}

static void keystr(const uint8_t *kv, char *out) {
    out[0] = 0;
    for (int i = 0; i < g_cfg.nkey; i++) {
        char b[16];
        snprintf(b, sizeof b, "%s%04X=%02X", i ? "," : "", g_cfg.key[i], kv[i]);
        strcat(out, b);
    }
}

/* Record one step. Returns the position delta. */
static int observe(Stats *s, const LiftState *pre, const LiftState *post, const SymHook *h, Wit w,
                   Novel *nv) {
    if (h && h->overflow) die("RAM write limit exceeded");
    s->steps++;
    int d = (int)(int16_t)(uint16_t)(get_pos(post) - get_pos(pre));
    int areach = 0;
    for (int i = 0; i < g_cfg.narea; i++)
        if (pre->ram[g_cfg.area[i]] != post->ram[g_cfg.area[i]]) areach = 1;
    uint64_t ck = class_key(pre, areach);
    int ci = map_get(&s->cmap[areach], ck);
    if (ci < 0) {
        GROW(s->cls, s->ncls, s->capcls);
        ci = s->ncls++;
        ClassStat *c = &s->cls[ci];
        memset(c, 0, sizeof(*c));
        for (int i = 0; i < g_cfg.nkey; i++) c->keyv[i] = pre->ram[g_cfg.key[i]];
        c->areach = (uint8_t)areach;
        c->dmin = 1 << 30;
        c->dmax = -(1 << 30);
        for (int i = 0; i < 8; i++) {
            c->tumin[i] = c->tsmin[i] = 1 << 30;
            c->tumax[i] = c->tsmax[i] = -(1 << 30);
        }
        map_put(&s->cmap[areach], ck, ci);
    }
    ClassStat *c = &s->cls[ci];
    c->count++;
    if (d > c->dmax) {
        c->dmax = d;
        c->wmax = w;
    }
    if (d < c->dmin) {
        c->dmin = d;
        c->wmin = w;
    }
    int hb = d < -HIST_R ? -HIST_R : d > HIST_R ? HIST_R : d;
    c->hist[hb + HIST_R]++;
    for (int i = 0; i < g_cfg.ntrack; i++) {
        int v = post->ram[g_cfg.track[i]];
        int sv = (int8_t)v;
        if (v < c->tumin[i]) c->tumin[i] = v;
        if (v > c->tumax[i]) c->tumax[i] = v;
        if (sv < c->tsmin[i]) c->tsmin[i] = sv;
        if (sv > c->tsmax[i]) c->tsmax[i] = sv;
    }
    if (g_base && nv) {
        int bi = map_get(&g_base->cmap[areach], ck);
        if (bi >= 0 && d > g_base->cls[bi].dmax) {
            char ks[128];
            keystr(c->keyv, ks);
            nov_add(nv, mix64(ck * 31 + 1 + (uint64_t)areach) ^ (uint64_t)(d + 100000), "advance class=%s areach=%d d=%d base_max=%d",
                    ks, areach, d, g_base->cls[bi].dmax);
        }
    }
    /* write sites and the signature of position writers */
    uint16_t pcs[SIG_MAX];
    int npc = 0;
    for (int i = 0; h && i < h->nev; i++) {
        const SymWrite *e = &h->ev[i];
        uint64_t sk = ((uint64_t)e->pc << 16) | e->addr;
        int si = map_get(&s->smap, sk);
        if (si < 0) {
            GROW(s->site, s->nsite, s->capsite);
            si = s->nsite++;
            SiteStat *t = &s->site[si];
            memset(t, 0, sizeof(*t));
            t->pc = e->pc;
            t->addr = e->addr;
            t->dmin = t->vmin = 1 << 30;
            t->dmax = t->vmax = -(1 << 30);
            t->wit = w;
            map_put(&s->smap, sk, si);
            if (g_base && nv && map_get(&g_base->smap, sk) < 0)
                nov_add(nv, mix64(sk * 31 + 2), "newsite pc=%04X addr=%04X old=%02X new=%02X d=%d", e->pc,
                        e->addr, e->old_val, e->new_val, d);
        }
        SiteStat *t = &s->site[si];
        t->count++;
        if (d < t->dmin) t->dmin = d;
        if (d > t->dmax) t->dmax = d;
        if (e->new_val < t->vmin) t->vmin = e->new_val;
        if (e->new_val > t->vmax) t->vmax = e->new_val;
        if (e->addr == g_cfg.pos_hi || e->addr == g_cfg.pos_lo) {
            int dup = 0;
            for (int j = 0; j < npc; j++) dup |= pcs[j] == e->pc;
            if (!dup && npc < SIG_MAX) {
                int j = npc++;
                while (j > 0 && pcs[j - 1] > e->pc) {
                    pcs[j] = pcs[j - 1];
                    j--;
                }
                pcs[j] = e->pc;
            }
        }
        int is_area = 0;
        for (int j = 0; j < g_cfg.narea; j++) is_area |= e->addr == g_cfg.area[j];
        if (is_area && e->old_val != e->new_val) {
            uint64_t ak = ((uint64_t)e->addr << 48) ^ ((uint64_t)e->pc << 32) ^ ((uint64_t)e->old_val << 24) ^
                          ((uint64_t)e->new_val << 16);
            for (int j = 0; j < g_cfg.nkey; j++) ak = mix64(ak + pre->ram[g_cfg.key[j]]);
            int ai = map_get(&s->amap, ak);
            if (ai < 0) {
                GROW(s->aev, s->naev, s->capaev);
                ai = s->naev++;
                AreaEv *a = &s->aev[ai];
                memset(a, 0, sizeof(*a));
                a->addr = e->addr;
                a->pc = e->pc;
                a->oldv = e->old_val;
                a->newv = e->new_val;
                for (int j = 0; j < g_cfg.nkey; j++) a->keyv[j] = pre->ram[g_cfg.key[j]];
                a->pmin = 1 << 30;
                a->pmax = -(1 << 30);
                map_put(&s->amap, ak, ai);
                if (g_base && nv && map_get(&g_base->amap, ak) < 0)
                    nov_add(nv, mix64(ak * 31 + 4), "newarea addr=%04X pc=%04X %02X->%02X prepos=%d", e->addr,
                            e->pc, e->old_val, e->new_val, get_pos(pre));
            }
            AreaEv *a = &s->aev[ai];
            a->count++;
            int p = get_pos(pre);
            if (p < a->pmin) {
                a->pmin = p;
                a->wmin = w;
            }
            if (p > a->pmax) a->pmax = p;
        }
    }
    if (npc > 0) {
        uint64_t gk = 0x5167;
        for (int j = 0; j < npc; j++) gk = mix64(gk * 65599 + pcs[j]);
        int gi = map_get(&s->gmap, gk);
        if (gi < 0) {
            GROW(s->sig, s->nsig, s->capsig);
            gi = s->nsig++;
            SigStat *g = &s->sig[gi];
            memset(g, 0, sizeof(*g));
            g->npc = npc;
            memcpy(g->pcs, pcs, sizeof pcs);
            g->dmin = 1 << 30;
            g->dmax = -(1 << 30);
            map_put(&s->gmap, gk, gi);
            if (g_base && nv && map_get(&g_base->gmap, gk) < 0) {
                char b[100] = "";
                for (int j = 0; j < npc; j++) {
                    char t[8];
                    snprintf(t, sizeof t, "%s%04X", j ? ";" : "", pcs[j]);
                    strcat(b, t);
                }
                nov_add(nv, mix64(gk * 31 + 3), "newsig pcs=%s d=%d", b, d);
            }
        }
        if (g_base && nv && d > g_big) {
            char b[100] = "";
            for (int j = 0; j < npc; j++) {
                char t[8];
                snprintf(t, sizeof t, "%s%04X", j ? ";" : "", pcs[j]);
                strcat(b, t);
            }
            char ks[128];
            keystr(c->keyv, ks);
            nov_add(nv, mix64(gk * 31 + 6) ^ (uint64_t)(d + 77777), "big d=%d pcs=%s class=%s areach=%d prepos=%d", d,
                    b, ks, areach, get_pos(pre));
        }
        SigStat *g = &s->sig[gi];
        g->count++;
        if (d < g->dmin) g->dmin = d;
        if (d > g->dmax) {
            g->dmax = d;
            g->wmax = w;
        }
    }
    return d;
}

static void stats_merge(Stats *dst, const Stats *src) {
    dst->steps += src->steps;
    for (int i = 0; i < 16; i++) dst->errors[i] += src->errors[i];
    for (int i = 0; i < src->ncls; i++) {
        const ClassStat *c = &src->cls[i];
        uint64_t ck = c->areach;
        for (int j = 0; j < g_cfg.nkey; j++) ck = (ck << 8) | c->keyv[j];
        ck ^= (uint64_t)g_cfg.nkey << 60;
        int di = map_get(&dst->cmap[c->areach], ck);
        if (di < 0) {
            GROW(dst->cls, dst->ncls, dst->capcls);
            di = dst->ncls++;
            dst->cls[di] = *c;
            map_put(&dst->cmap[c->areach], ck, di);
            continue;
        }
        ClassStat *d = &dst->cls[di];
        d->count += c->count;
        if (c->dmax > d->dmax) { d->dmax = c->dmax; d->wmax = c->wmax; }
        if (c->dmin < d->dmin) { d->dmin = c->dmin; d->wmin = c->wmin; }
        for (int j = 0; j <= 2 * HIST_R; j++) d->hist[j] += c->hist[j];
        for (int j = 0; j < 8; j++) {
            if (c->tumin[j] < d->tumin[j]) d->tumin[j] = c->tumin[j];
            if (c->tumax[j] > d->tumax[j]) d->tumax[j] = c->tumax[j];
            if (c->tsmin[j] < d->tsmin[j]) d->tsmin[j] = c->tsmin[j];
            if (c->tsmax[j] > d->tsmax[j]) d->tsmax[j] = c->tsmax[j];
        }
    }
    for (int i = 0; i < src->nsite; i++) {
        const SiteStat *t = &src->site[i];
        uint64_t sk = ((uint64_t)t->pc << 16) | t->addr;
        int di = map_get(&dst->smap, sk);
        if (di < 0) {
            GROW(dst->site, dst->nsite, dst->capsite);
            di = dst->nsite++;
            dst->site[di] = *t;
            map_put(&dst->smap, sk, di);
            continue;
        }
        SiteStat *d = &dst->site[di];
        d->count += t->count;
        if (t->dmin < d->dmin) d->dmin = t->dmin;
        if (t->dmax > d->dmax) d->dmax = t->dmax;
        if (t->vmin < d->vmin) d->vmin = t->vmin;
        if (t->vmax > d->vmax) d->vmax = t->vmax;
    }
    for (int i = 0; i < src->nsig; i++) {
        const SigStat *g = &src->sig[i];
        uint64_t gk = 0x5167;
        for (int j = 0; j < g->npc; j++) gk = mix64(gk * 65599 + g->pcs[j]);
        int di = map_get(&dst->gmap, gk);
        if (di < 0) {
            GROW(dst->sig, dst->nsig, dst->capsig);
            di = dst->nsig++;
            dst->sig[di] = *g;
            map_put(&dst->gmap, gk, di);
            continue;
        }
        SigStat *d = &dst->sig[di];
        d->count += g->count;
        if (g->dmin < d->dmin) d->dmin = g->dmin;
        if (g->dmax > d->dmax) { d->dmax = g->dmax; d->wmax = g->wmax; }
    }
    for (int i = 0; i < src->naev; i++) {
        const AreaEv *a = &src->aev[i];
        uint64_t ak = ((uint64_t)a->addr << 48) ^ ((uint64_t)a->pc << 32) ^ ((uint64_t)a->oldv << 24) ^
                      ((uint64_t)a->newv << 16);
        for (int j = 0; j < g_cfg.nkey; j++) ak = mix64(ak + a->keyv[j]);
        int di = map_get(&dst->amap, ak);
        if (di < 0) {
            GROW(dst->aev, dst->naev, dst->capaev);
            di = dst->naev++;
            dst->aev[di] = *a;
            map_put(&dst->amap, ak, di);
            continue;
        }
        AreaEv *d = &dst->aev[di];
        d->count += a->count;
        if (a->pmin < d->pmin) { d->pmin = a->pmin; d->wmin = a->wmin; }
        if (a->pmax > d->pmax) d->pmax = a->pmax;
    }
}

static void wit_str(Wit w, char *out, size_t n) {
    if (w.file >= 0) snprintf(out, n, "w%d@%d", w.file, w.step);
    else if (w.run >= 0 && w.run < g_nruns) snprintf(out, n, "%s@%d", g_runs[w.run].name, w.step);
    else snprintf(out, n, "-");
}

static void stats_print(FILE *f, const Stats *s) {
    char ws[160], ws2[160], ks[160];
    fprintf(f, "steps %llu\n", (unsigned long long)s->steps);
    for (int i = 0; i < 16; i++)
        if (s->errors[i]) fprintf(f, "error %s %llu\n", lift_error_name((LiftError)i), (unsigned long long)s->errors[i]);
    fprintf(f, "# class: key areach count dmin dmax argmin argmax | nonzero hist | tracked post ranges u[min,max] s[min,max]\n");
    for (int i = 0; i < s->ncls; i++) {
        const ClassStat *c = &s->cls[i];
        keystr(c->keyv, ks);
        wit_str(c->wmin, ws, sizeof ws);
        wit_str(c->wmax, ws2, sizeof ws2);
        fprintf(f, "class %s areach=%d n=%llu d=[%d,%d] min@%s max@%s |", ks, c->areach,
                (unsigned long long)c->count, c->dmin, c->dmax, ws, ws2);
        for (int j = 0; j <= 2 * HIST_R; j++)
            if (c->hist[j]) fprintf(f, " %d:%llu", j - HIST_R, (unsigned long long)c->hist[j]);
        fprintf(f, " |");
        for (int j = 0; j < g_cfg.ntrack; j++)
            fprintf(f, " %04X u[%d,%d] s[%d,%d]", g_cfg.track[j], c->tumin[j], c->tumax[j], c->tsmin[j], c->tsmax[j]);
        fprintf(f, "\n");
    }
    fprintf(f, "# site: pc addr count step-delta[min,max] value[min,max] first\n");
    for (int i = 0; i < s->nsite; i++) {
        const SiteStat *t = &s->site[i];
        wit_str(t->wit, ws, sizeof ws);
        fprintf(f, "site %04X %04X n=%llu d=[%d,%d] v=[%d,%d] first@%s\n", t->pc, t->addr,
                (unsigned long long)t->count, t->dmin, t->dmax, t->vmin, t->vmax, ws);
    }
    fprintf(f, "# sig: position writers in one step, count, step-delta[min,max] argmax\n");
    for (int i = 0; i < s->nsig; i++) {
        const SigStat *g = &s->sig[i];
        wit_str(g->wmax, ws, sizeof ws);
        fprintf(f, "sig ");
        for (int j = 0; j < g->npc; j++) fprintf(f, "%s%04X", j ? ";" : "", g->pcs[j]);
        fprintf(f, " n=%llu d=[%d,%d] max@%s\n", (unsigned long long)g->count, g->dmin, g->dmax, ws);
    }
    fprintf(f, "# area: addr pc old->new pre-key count pre-pos[min,max] argmin\n");
    for (int i = 0; i < s->naev; i++) {
        const AreaEv *a = &s->aev[i];
        keystr(a->keyv, ks);
        wit_str(a->wmin, ws, sizeof ws);
        fprintf(f, "area %04X pc=%04X %02X->%02X %s n=%llu pos=[%d,%d] min@%s\n", a->addr, a->pc, a->oldv, a->newv,
                ks, (unsigned long long)a->count, a->pmin, a->pmax, ws);
    }
}

/* ------------------------------------------------------------------ selftest / measure / replay */

static int cmd_selftest(int argc, char **argv) {
    if (argc < 2) die("usage: sym2 selftest ROM PAD..");
    load_rom(argv[0]);
    load_runs(argc - 1, argv + 1);
    SymHook h;
    memset(&h, 0, sizeof h);
    h.stop_pc = -1;
    for (int i = 0; i < 32; i++) h.watch[i] = ~0ULL;
    int bad = 0;
    for (int r = 0; r < g_nruns; r++) {
        LiftState a, b;
        init_state(&a);
        b = a;
        size_t n = g_runs[r].pads.count;
        size_t k;
        for (k = 0; k < n; k++) {
            const PadFrame *p = &g_runs[r].pads.frames[k];
            LiftState pre = a;
            LiftError e1 = sym_step(&g_rom, &g_lcfg, &a, p->pad1, p->pad2, &h);
            LiftError e2 = lift_step_fast(&g_rom, &b, p->pad1, p->pad2);
            if (e1 != e2 || !lift_state_eq(&a, &b)) {
                printf("MISMATCH %s step %zu e1=%d e2=%d\n", g_runs[r].name, k, e1, e2);
                bad = 1;
                break;
            }
            /* every RAM change must be explained by a recorded write */
            uint64_t seen[32] = {0};
            for (int j = 0; j < h.nev; j++) bits_set(seen, h.ev[j].addr);
            for (int j = 0; j < LIFT_RAM_SIZE && !h.overflow; j++) {
                if (pre.ram[j] != a.ram[j] && !bits_has(seen, (unsigned)j)) {
                    printf("UNATTRIBUTED %s step %zu addr %04X\n", g_runs[r].name, k, j);
                    bad = 1;
                    break;
                }
            }
            if (h.overflow || e1 != LIFT_OK) {
                fprintf(stderr, "step %zu: %s\n", k, h.overflow ? "write buffer full" : lift_error_name(e1));
                bad = 1;
            }
            if (bad) break;
        }
        printf("%s: %zu steps %s\n", g_runs[r].name, k, bad ? "FAIL" : "ok");
        if (bad) return 1;
    }
    return 0;
}

static int cmd_measure(int argc, char **argv) {
    if (argc < 3) die("usage: sym2 measure ROM CFG [--big N] PAD..");
    load_rom(argv[0]);
    cfg_load(argv[1], &g_cfg);
    int big = 1 << 30, a0 = 2;
    if (argc > 4 && !strcmp(argv[2], "--big")) {
        big = atoi(argv[3]);
        a0 = 4;
    }
    load_runs(argc - a0, argv + a0);
    Stats s;
    stats_init(&s);
    SymHook h;
    cfg_hook(&g_cfg, &h);
    for (int r = 0; r < g_nruns; r++) {
        LiftState st;
        init_state(&st);
        for (size_t k = 0; k < g_runs[r].pads.count; k++) {
            const PadFrame *p = &g_runs[r].pads.frames[k];
            LiftState pre = st;
            LiftError e = sym_step(&g_rom, &g_lcfg, &st, p->pad1, p->pad2, &h);
            if (e != LIFT_OK) {
                s.errors[e]++;
                break;
            }
            Wit w = {r, (int32_t)k, -1};
            int d = observe(&s, &pre, &st, &h, w, NULL);
            if (d > big) {
                printf("big %s@%zu d=%d key=", g_runs[r].name, k, d);
                for (int i = 0; i < g_cfg.nkey; i++) printf("%s%02X", i ? "," : "", pre.ram[g_cfg.key[i]]);
                printf(" pos=%d w=", get_pos(&pre));
                for (int i = 0; i < h.nev; i++)
                    if (h.ev[i].addr == g_cfg.pos_hi || h.ev[i].addr == g_cfg.pos_lo)
                        printf("%04X>%04X:%02X>%02X;", h.ev[i].pc, h.ev[i].addr, h.ev[i].old_val, h.ev[i].new_val);
                printf("\n");
            }
        }
    }
    stats_print(stdout, &s);
    for (int i = 0; i < 16; i++) if (s.errors[i]) return 1;
    return 0;
}

static int cmd_replay(int argc, char **argv) {
    if (argc < 3) die("usage: sym2 replay ROM CFG PAD [--from S] [--to E] [--peek A,B,..]");
    load_rom(argv[0]);
    cfg_load(argv[1], &g_cfg);
    load_runs(1, argv + 2);
    long from = 0, to = -1;
    int npeek = 0, peek[32];
    for (int i = 3; i < argc; i++) {
        if (!strcmp(argv[i], "--from") && i + 1 < argc) from = atol(argv[++i]);
        else if (!strcmp(argv[i], "--to") && i + 1 < argc) to = atol(argv[++i]);
        else if (!strcmp(argv[i], "--peek") && i + 1 < argc) {
            for (char *t = strtok(argv[++i], ","); t && npeek < 32; t = strtok(NULL, ",")) peek[npeek++] = ram_address(t);
        } else die("replay: bad arg %s", argv[i]);
    }
    SymHook h;
    cfg_hook(&g_cfg, &h);
    LiftState st;
    init_state(&st);
    size_t n = g_runs[0].pads.count;
    if (to < 0 || (size_t)to >= n) to = (long)n - 1;
    for (long k = 0; k <= to; k++) {
        const PadFrame *p = &g_runs[0].pads.frames[k];
        LiftState pre = st;
        LiftError e = sym_step(&g_rom, &g_lcfg, &st, p->pad1, p->pad2, &h);
        if (k < from && e == LIFT_OK) continue;
        char ps[9];
        pad_str(p->pad1, ps);
        int d = (int)(int16_t)(uint16_t)(get_pos(&st) - get_pos(&pre));
        printf("%ld %s pos=%d d=%d key=", k, ps, get_pos(&st), d);
        for (int i = 0; i < g_cfg.nkey; i++) printf("%s%02X", i ? "," : "", st.ram[g_cfg.key[i]]);
        printf(" area=");
        for (int i = 0; i < g_cfg.narea; i++) printf("%s%02X", i ? "," : "", st.ram[g_cfg.area[i]]);
        if (npeek) {
            printf(" peek=");
            for (int i = 0; i < npeek; i++) printf("%s%02X", i ? "," : "", st.ram[peek[i]]);
        }
        printf(" w=");
        for (int i = 0; i < h.nev; i++)
            printf("%s%04X>%04X:%02X", i ? ";" : "", h.ev[i].pc, h.ev[i].addr, h.ev[i].new_val);
        printf("\n");
        if (e != LIFT_OK) {
            printf("error %s\n", lift_error_name(e));
            return 1;
        }
    }
    return 0;
}

/* Expand a walk file (header `# prefix NAME STEP`) into a full step pad using the named corpus run. */
static int cmd_materialize(int argc, char **argv) {
    if (argc < 3) die("usage: sym2 materialize WALK OUT PAD..");
    load_runs(argc - 2, argv + 2);
    FILE *f = fopen(argv[0], "r");
    if (!f) die("cannot open %s", argv[0]);
    FILE *o = fopen(argv[1], "w");
    if (!o) die("cannot write %s", argv[1]);
    char line[512], name[256];
    int step = -1, done = 0;
    while (fgets(line, sizeof line, f)) {
        if (!strncmp(line, "# prefix ", 9)) {
            char *at = strrchr(line + 9, ' ');
            if (done || !at || (size_t)(at - line - 9) >= sizeof name || sscanf(at + 1, "%d", &step) != 1)
                die("invalid prefix line");
            *at = 0;
            strcpy(name, line + 9);
            int r = 0;
            while (r < g_nruns && strcmp(g_runs[r].name, name)) r++;
            if (r == g_nruns) die("prefix run %s not given", name);
            for (int j = r + 1; j < g_nruns; j++)
                if (!strcmp(g_runs[j].name, name)) die("ambiguous prefix run %s", name);
            if (step < 0 || (size_t)step > g_runs[r].pads.count) die("prefix length out of range");
            char a[9], b[9];
            for (int i = 0; i < step && (size_t)i < g_runs[r].pads.count; i++) {
                pad_str(g_runs[r].pads.frames[i].pad1, a);
                pad_str(g_runs[r].pads.frames[i].pad2, b);
                fprintf(o, "%s|%s\n", a, b);
            }
            done = 1;
            continue;
        }
        if (!done && line[0] != '#' && line[0] != '\n') die("missing prefix before walk");
        fputs(line, o);
    }
    if (!done || ferror(f)) die("could not read prefix from %s", argv[0]);
    fclose(f);
    if (ferror(o) || fclose(o)) die("cannot finish %s", argv[1]);
    return 0;
}

/* RAM after power-on (record 0) and after every step (records 1..n), 2048 bytes each. */
static int cmd_ramtrace(int argc, char **argv) {
    if (argc < 3) die("usage: sym2 ramtrace ROM PAD OUT");
    load_rom(argv[0]);
    load_runs(1, argv + 1);
    FILE *f = fopen(argv[2], "wb");
    if (!f) die("cannot write %s", argv[2]);
    LiftState st;
    init_state(&st);
    if (fwrite(st.ram, 1, LIFT_RAM_SIZE, f) != LIFT_RAM_SIZE) die("cannot write %s", argv[2]);
    size_t k = 0;
    for (; k < g_runs[0].pads.count; k++) {
        const PadFrame *p = &g_runs[0].pads.frames[k];
        LiftError e = lift_step_fast(&g_rom, &st, p->pad1, p->pad2);
        if (e != LIFT_OK) {
            fprintf(stderr, "step %zu: %s\n", k, lift_error_name(e));
            break;
        }
        if (fwrite(st.ram, 1, LIFT_RAM_SIZE, f) != LIFT_RAM_SIZE) die("cannot write %s", argv[2]);
    }
    if (fclose(f) != 0) die("cannot finish %s", argv[2]);
    fprintf(stderr, "%zu steps\n", k);
    return k == g_runs[0].pads.count ? 0 : 1;
}

/* ------------------------------------------------------------------ attack (fuzz / beam) */

typedef struct {
    int run;
    int step;
    LiftState st;
} Snap;

static Snap *g_snaps;
static int g_nsnaps;
static Map g_seen;            /* novelty keys already written */
static pthread_mutex_t g_lock = PTHREAD_MUTEX_INITIALIZER;
static int g_nwit = 0, g_maxwit = 400;
static const char *g_out;
static FILE *g_index;

/* Snapshot filter: only states whose key bytes match (VALUE or * per key). */
static int g_filt[8];

static int snap_ok(const LiftState *st) {
    for (int i = 0; i < g_cfg.nkey; i++)
        if (g_filt[i] >= 0 && st->ram[g_cfg.key[i]] != g_filt[i]) return 0;
    return 1;
}

static void parse_filter(const char *s) {
    for (int i = 0; i < 8; i++) g_filt[i] = -1;
    char buf[256];
    snprintf(buf, sizeof buf, "%s", s);
    int i = 0;
    for (char *t = strtok(buf, ","); t && i < 8; t = strtok(NULL, ","), i++) g_filt[i] = (*t == '*') ? -1 : parse_hex(t);
}

static Stats g_base_stats;

static void build_baseline_and_snaps(int every, long maxsnaps) {
    stats_init(&g_base_stats);
    SymHook h;
    cfg_hook(&g_cfg, &h);
    long cap = 1024;
    g_snaps = (Snap *)malloc((size_t)cap * sizeof(Snap));
    if (!g_snaps) die("out of memory for snapshots");
    g_nsnaps = 0;
    for (int r = 0; r < g_nruns; r++) {
        LiftState st;
        init_state(&st);
        for (size_t k = 0; k < g_runs[r].pads.count; k++) {
            if ((long)k % every == 0 && snap_ok(&st) && g_nsnaps < maxsnaps) {
                if (g_nsnaps == cap) {
                    cap *= 2;
                    g_snaps = (Snap *)realloc(g_snaps, (size_t)cap * sizeof(Snap));
                    if (!g_snaps) die("out of memory for snapshots");
                }
                g_snaps[g_nsnaps].run = r;
                g_snaps[g_nsnaps].step = (int)k;
                g_snaps[g_nsnaps].st = st;
                g_nsnaps++;
            }
            const PadFrame *p = &g_runs[r].pads.frames[k];
            LiftState pre = st;
            if (sym_step(&g_rom, &g_lcfg, &st, p->pad1, p->pad2, &h) != LIFT_OK || h.overflow)
                die("incomplete baseline %s at step %zu", g_runs[r].name, k);
            Wit w = {r, (int32_t)k, -1};
            observe(&g_base_stats, &pre, &st, &h, w, NULL);
        }
    }
    g_base = &g_base_stats;
}

/* Write a witness: corpus prefix [0, step) then the walk inputs. Returns its file number. */
static int emit_witness(const Novel *nv, int k, int run, int step, const uint8_t *w1, const uint8_t *w2, int len,
                        int extra_step) {
    pthread_mutex_lock(&g_lock);
    if (map_get(&g_seen, nv->key[k]) >= 0 || g_nwit >= g_maxwit) {
        pthread_mutex_unlock(&g_lock);
        return -1;
    }
    int id = g_nwit++;
    map_put(&g_seen, nv->key[k], id);
    char path[1024];
    snprintf(path, sizeof path, "%s/w%04d.walk.pad", g_out, id);
    FILE *f = fopen(path, "w");
    if (!f) die("cannot write %s", path);
    {
        /* Walk only; `sym2 materialize` prepends the corpus prefix named on the second line. */
        fprintf(f, "# sym2 witness %d: %s\n# prefix %s %d\n", id, nv->what[k], g_runs[run].name, step);
        char a[9], b[9];
        for (int i = 0; i < len; i++) {
            pad_str(w1[i], a);
            pad_str(w2[i], b);
            fprintf(f, "%s|%s\n", a, b);
        }
        if (ferror(f) || fclose(f)) die("cannot finish %s", path);
    }
    fprintf(g_index, "w%04d\tstep=%d\t%s\tprefix=%s@%d\twalk=%d\n", id, extra_step, nv->what[k], g_runs[run].name, step, len);
    fflush(g_index);
    pthread_mutex_unlock(&g_lock);
    return id;
}

typedef struct {
    int tid;
    uint64_t seed;
    long walks;
    int len;
    int style; /* -1: mix */
    Stats stats;
} FuzzArg;

static uint8_t gen_input(int style, uint64_t *rng, uint8_t *held, int *hold_left, const Snap *sn, int j,
                         uint8_t prev) {
    uint64_t r = rng_next(rng);
    switch (style) {
        case 0: { /* uniform; Start rarely */
            uint8_t v = (uint8_t)r;
            if ((r >> 8) % 64) v &= (uint8_t)~0x08u;
            return v;
        }
        case 1: { /* biased: hold right, run, jump at random */
            if (*hold_left <= 0) {
                uint8_t v = 0;
                if ((r >> 8) % 100 < 85) v |= 0x80;          /* R */
                else if ((r >> 8) % 100 < 92) v |= 0x40;     /* L */
                else v |= 0xC0;                              /* L+R */
                if ((r >> 16) % 100 < 80) v |= 0x02;         /* B */
                if ((r >> 24) % 100 < 45) v |= 0x01;         /* A */
                if ((r >> 32) % 100 < 6) v |= 0x20;          /* D */
                if ((r >> 40) % 100 < 4) v |= 0x10;          /* U */
                *held = v;
                *hold_left = 1 + (int)((r >> 48) % 24);
            }
            (*hold_left)--;
            return *held;
        }
        case 2: { /* hold a random combination of the six play buttons */
            if (*hold_left <= 0) {
                *held = (uint8_t)(r & 0xF3u);
                *hold_left = 1 + (int)((r >> 8) % 40);
            }
            (*hold_left)--;
            return *held;
        }
        default: { /* mutate the published continuation */
            const PadMovie *m = &g_runs[sn->run].pads;
            size_t at = (size_t)sn->step + (size_t)j;
            uint8_t v = at < m->count ? m->frames[at].pad1 : prev;
            if ((r >> 8) % 8 == 0) v ^= (uint8_t)(1u << ((r >> 16) % 8));
            if ((r >> 24) % 64 == 0) v = (uint8_t)(r >> 32) & 0xF3u;
            return v;
        }
    }
}

static void *fuzz_thread(void *p) {
    FuzzArg *fa = (FuzzArg *)p;
    stats_init(&fa->stats);
    SymHook h;
    cfg_hook(&g_cfg, &h);
    uint64_t rng = fa->seed * 0x9E3779B97F4A7C15ULL + 12345;
    uint8_t *w1 = (uint8_t *)malloc((size_t)fa->len);
    uint8_t *w2 = (uint8_t *)malloc((size_t)fa->len);
    for (long wk = 0; wk < fa->walks; wk++) {
        const Snap *sn = &g_snaps[rng_next(&rng) % (uint64_t)g_nsnaps];
        LiftState st = sn->st;
        int style = fa->style >= 0 ? fa->style : (int)(rng_next(&rng) % 4);
        uint8_t held = 0;
        int hold_left = 0;
        uint8_t prev = 0;
        for (int j = 0; j < fa->len; j++) {
            uint8_t p1 = gen_input(style, &rng, &held, &hold_left, sn, j, prev);
            uint8_t p2 = (rng_next(&rng) % 512 == 0) ? (uint8_t)rng_next(&rng) : 0;
            prev = p1;
            w1[j] = p1;
            w2[j] = p2;
            LiftState pre = st;
            LiftError e = sym_step(&g_rom, &g_lcfg, &st, p1, p2, &h);
            Novel nv;
            nv.n = 0;
            if (e != LIFT_OK) {
                fa->stats.errors[e]++;
                nov_add(&nv, mix64(0xE0000 + (uint64_t)e), "error %s", lift_error_name(e));
                emit_witness(&nv, 0, sn->run, sn->step, w1, w2, j + 1, sn->step + j);
                break;
            }
            Wit w = {sn->run, sn->step + j, -1};
            observe(&fa->stats, &pre, &st, &h, w, &nv);
            for (int k = 0; k < nv.n; k++) {
                int id = emit_witness(&nv, k, sn->run, sn->step, w1, w2, j + 1, sn->step + j);
                (void)id;
            }
        }
    }
    free(w1);
    free(w2);
    return NULL;
}

static int attack_common_args(int argc, char **argv, int *i_out, int *threads, long *walks, int *len, int *style,
                              uint64_t *seed, int *every, int *width) {
    int i = 3;
    for (; i < argc; i++) {
        if (i + 1 == argc) die("missing argument or step pad after %s", argv[i]);
        if (!strcmp(argv[i], "--threads")) *threads = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--walks")) *walks = atol(argv[++i]);
        else if (!strcmp(argv[i], "--len")) *len = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--style")) *style = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--seed")) *seed = strtoull(argv[++i], NULL, 0);
        else if (!strcmp(argv[i], "--every")) *every = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--width")) *width = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--filter")) parse_filter(argv[++i]);
        else if (!strcmp(argv[i], "--maxwit")) g_maxwit = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--big")) g_big = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--last")) g_obj_last = 1;
        else if (!strcmp(argv[i], "--")) { i++; break; }
        else die("bad arg %s", argv[i]);
    }
    if (*threads < 1 || *threads > 256 || *len < 1 || *len > 65000 || *every < 1 ||
        *style < -1 || *style > 3 || *width < 0 || *walks < 0 || g_maxwit < 0)
        die("invalid thread count, length, stride, style, width, walk count or witness limit");
    *i_out = i;
    return 0;
}

static void open_out(const char *dir) {
    g_out = dir;
    if (!*dir || strlen(dir) > 990) die("invalid output directory");
    char path[1200];
    strcpy(path, dir);
    for (char *q = path + 1; ; q++) {
        if (*q != '/' && *q != 0) continue;
        char part = *q;
        *q = 0;
        if (mkdir(path, 0777) && errno != EEXIST) die("cannot make directory %s", path);
        if (!part) break;
        *q = part;
    }
    snprintf(path, sizeof path, "%s/witnesses.tsv", dir);
    g_index = fopen(path, "a");
    if (!g_index) die("cannot open %s", path);
    map_init(&g_seen, 4096);
}

static void write_stats(const char *name, const Stats *s) {
    char path[1200];
    snprintf(path, sizeof path, "%s/%s", g_out, name);
    FILE *f = fopen(path, "w");
    if (!f) die("cannot write %s", path);
    stats_print(f, s);
    fclose(f);
}

static int cmd_fuzz(int argc, char **argv) {
    if (argc < 4) die("usage: sym2 fuzz ROM CFG OUT [--threads T --walks N --len L --style S --seed X --every K --filter k1,k2,..] -- PAD..");
    for (int i = 0; i < 8; i++) g_filt[i] = -1;
    load_rom(argv[0]);
    cfg_load(argv[1], &g_cfg);
    int threads = 8, len = 300, style = -1, every = 16, width = 0, i0;
    long walks = 1000;
    uint64_t seed = 1;
    attack_common_args(argc, argv, &i0, &threads, &walks, &len, &style, &seed, &every, &width);
    load_runs(argc - i0, argv + i0);
    open_out(argv[2]);
    double t0 = now_sec();
    build_baseline_and_snaps(every, 200000);
    fprintf(stderr, "baseline %llu steps, %d snapshots, %.1fs\n", (unsigned long long)g_base_stats.steps, g_nsnaps,
            now_sec() - t0);
    if (g_nsnaps == 0) die("no snapshots match the filter");
    write_stats("baseline.txt", &g_base_stats);
    if (walks < 1) die("expected a positive number of walks");
    if (walks < threads) threads = (int)walks;
    FuzzArg *fa = (FuzzArg *)calloc((size_t)threads, sizeof(FuzzArg));
    pthread_t *th = (pthread_t *)calloc((size_t)threads, sizeof(pthread_t));
    if (!th || !fa) die("out of memory for workers");
    t0 = now_sec();
    for (int t = 0; t < threads; t++) {
        fa[t].tid = t;
        fa[t].seed = seed * 1000 + (uint64_t)t + 1;
        fa[t].walks = walks / threads + (t < walks % threads);
        fa[t].len = len;
        fa[t].style = style;
        if (pthread_create(&th[t], NULL, fuzz_thread, &fa[t])) die("cannot start worker %d", t);
    }
    Stats all;
    stats_init(&all);
    for (int t = 0; t < threads; t++) {
        pthread_join(th[t], NULL);
        stats_merge(&all, &fa[t].stats);
    }
    double dt = now_sec() - t0;
    fprintf(stderr, "fuzz %llu steps in %.1fs (%.0f/s), %d witnesses\n", (unsigned long long)all.steps, dt,
            (double)all.steps / dt, g_nwit);
    write_stats("fuzz.txt", &all);
    return 0;
}

/* Beam search: from each snapshot, keep the WIDTH states with the greatest position+subpixel
 * advance, over LEN steps, trying the 64 combinations of R L D U B A each step. */
typedef struct {
    int parent;
    uint8_t in;
} Link;

typedef struct {
    int64_t score;
    int slot;
} Rank;

typedef struct {
    LiftState *states;
    Rank *order;
    int count;
} Layer;

typedef struct {
    int tid, nthreads, width, len;
    Stats stats;
} BeamArg;

static int64_t beam_score(const LiftState *st) {
    int64_t p = (int64_t)get_pos(st) * 256;
    if (g_cfg.sub >= 0) p += st->ram[g_cfg.sub];
    return p;
}

static Layer layer(int width) {
    Layer a = {calloc((size_t)width, sizeof(LiftState)), calloc((size_t)width, sizeof(Rank)), 0};
    if (!a.states || !a.order) die("out of memory for beam");
    return a;
}

/* A stable insertion moves ranks only. Reuse the worst slot when the layer fills. */
static void keep(Layer *next, Link *row, int width, int64_t score, const LiftState *st, int parent, uint8_t in) {
    Rank *order = next->order;
    int end = next->count;
    if (end == width && score <= order[end - 1].score) return;
    int slot = end;
    if (end == width) slot = order[--end].slot;
    else next->count++;
    int lo = 0, hi = end;
    while (lo < hi) {
        int mid = lo + (hi - lo) / 2;
        if (order[mid].score >= score) lo = mid + 1;
        else hi = mid;
    }
    memmove(order + lo + 1, order + lo, (size_t)(end - lo) * sizeof(Rank));
    order[lo] = (Rank){score, slot};
    next->states[slot] = *st;
    row[slot] = (Link){parent, in};
}

static void *beam_thread(void *p) {
    BeamArg *ba = (BeamArg *)p;
    stats_init(&ba->stats);
    SymHook h;
    cfg_hook(&g_cfg, &h);
    int W = ba->width, H = ba->len;
    Layer current = layer(W), next = layer(W);
    Link *history = calloc((size_t)H, (size_t)W * sizeof(Link));
    uint8_t *w1 = malloc((size_t)H), *w2 = calloc((size_t)H, 1);
    if (!history || !w1 || !w2) die("out of memory for beam history");
    for (int si = ba->tid; si < g_nsnaps; si += ba->nthreads) {
        const Snap *sn = &g_snaps[si];
        current.states[0] = sn->st;
        current.order[0] = (Rank){0, 0};
        current.count = 1;
        int64_t base = beam_score(&sn->st);
        for (int d = 0; d < H && current.count; d++) {
            next.count = 0;
            for (int i = 0; i < current.count; i++) {
                int a = current.order[i].slot;
                const LiftState *pre = &current.states[a];
                for (int b = 0; b < 64; b++) {
                    uint8_t in = (uint8_t)(((b & 0x3C) << 2) | (b & 3));
                    LiftState st = *pre;
                    if (sym_step(&g_rom, &g_lcfg, &st, in, 0, &h) != LIFT_OK) continue;
                    Novel nv;
                    nv.n = 0;
                    Wit w = {sn->run, sn->step + d, -1};
                    int delta = observe(&ba->stats, pre, &st, &h, w, &nv);
                    if (nv.n) {
                        int x = a;
                        for (int dd = d; dd > 0; dd--) {
                            Link link = history[(size_t)(dd - 1) * W + x];
                            w1[dd - 1] = link.in;
                            x = link.parent;
                        }
                        w1[d] = in;
                        for (int k = 0; k < nv.n; k++)
                            emit_witness(&nv, k, sn->run, sn->step, w1, w2, d + 1, sn->step + d);
                    }
                    int64_t sc = beam_score(&st) - base;
                    if (g_obj_last) sc += (int64_t)delta * 100000000;
                    keep(&next, history + (size_t)d * W, W, sc, &st, a, in);
                }
            }
            Layer swap = current;
            current = next;
            next = swap;
        }
    }
    free(current.order);
    free(current.states);
    free(next.order);
    free(next.states);
    free(history);
    free(w1);
    free(w2);
    return NULL;
}

static int cmd_beam(int argc, char **argv) {
    if (argc < 4) die("usage: sym2 beam ROM CFG OUT [--threads T --width W --len H --every K --filter ..] -- PAD..");
    for (int i = 0; i < 8; i++) g_filt[i] = -1;
    load_rom(argv[0]);
    cfg_load(argv[1], &g_cfg);
    int threads = 8, len = 24, style = -1, every = 500, width = 32, i0;
    long walks = 0;
    uint64_t seed = 1;
    attack_common_args(argc, argv, &i0, &threads, &walks, &len, &style, &seed, &every, &width);
    load_runs(argc - i0, argv + i0);
    open_out(argv[2]);
    build_baseline_and_snaps(every, 100000);
    if (width < 1) die("expected a positive beam width");
    if (g_nsnaps == 0) die("no snapshots match the filter");
    if (threads > g_nsnaps) threads = g_nsnaps;
    fprintf(stderr, "baseline %llu steps, %d snapshots\n", (unsigned long long)g_base_stats.steps, g_nsnaps);
    write_stats("baseline.txt", &g_base_stats);
    BeamArg *ba = (BeamArg *)calloc((size_t)threads, sizeof(BeamArg));
    pthread_t *th = (pthread_t *)calloc((size_t)threads, sizeof(pthread_t));
    if (!th || !ba) die("out of memory for workers");
    double t0 = now_sec();
    for (int t = 0; t < threads; t++) {
        ba[t].tid = t;
        ba[t].nthreads = threads;
        ba[t].width = width;
        ba[t].len = len;
        if (pthread_create(&th[t], NULL, beam_thread, &ba[t])) die("cannot start worker %d", t);
    }
    Stats all;
    stats_init(&all);
    for (int t = 0; t < threads; t++) {
        pthread_join(th[t], NULL);
        stats_merge(&all, &ba[t].stats);
    }
    double dt = now_sec() - t0;
    fprintf(stderr, "beam %llu steps in %.1fs, %d witnesses\n", (unsigned long long)all.steps, dt, g_nwit);
    write_stats("beam.txt", &all);
    return 0;
}

/* ------------------------------------------------------------------ contract */

/* ------------------------------------------------------------------ classes
 *
 * sym2 classes ROM CFG KEY OUT [--threads T --walks N --len L --style S --seed X --filter v,..
 *                               --first --loo --cuts PC,..] -- PAD..
 *
 * Counts the distinct abstract classes that random walks reach at frame ends. The start states
 * are the steps of the runs whose CFG key bytes match --filter (with --first, only the first such
 * step of each run). KEY is a private file:
 *   group NAME           start a group of key bytes
 *   b ADDR MASK          one RAM byte, masked (hex)
 *   r LO HI MASK         a range of RAM bytes, each masked
 *   z ADDR               one RAM byte, reduced to a zero test (0 or not)
 *   t ADDR T1 [T2 ..]    one RAM byte, reduced to its bracket: how many of the (hex) thresholds
 *                        T1 < T2 < .. it reaches (unsigned compare, at most 8 thresholds)
 *   col HI LO SHIFT      the column of a record: (256*ram[HI] + ram[LO]) >> SHIFT
 *   watch ADDR           report the values written to ADDR during the walks and the writing PCs
 *   variant NAME G..     also count the classes of the key without the named groups
 * A class is the tuple of reduced key bytes. Each group is hashed separately, so the count can be
 * repeated with any group left out (--loo) on the same sample.
 * --cuts PC,..: inside every frame, also record the class of the state at each listed PC (the
 * first time the frame reaches it); each cut is counted separately, and a `total` line sums the
 * frame-end and cut counts.
 * --live: also report, for each key byte, in how many frames it was read before being written
 * (live at the frame's start). A byte that is never live at a frame start is dead at frame ends.
 * --cover OUT ADDR=VAL,..: in the frames whose start state has these RAM values, record every PC
 * executed and, per store PC, the lowest and highest address written; written to OUT as
 * `pc XXXX` and `w PC LO HI` lines (frames counted on a `frames` line), and per executed PC the
 * lowest and highest X, Y and S seen there as `r PC XLO XHI YLO YHI SLO SHI`.
 */
#define KG_MAX 32
#define KB_MAX 4096
typedef struct {
    char name[32];
    int start, count;
} KGroup;
static KGroup g_kg[KG_MAX];
static int g_nkg;
static uint16_t g_kaddr[KB_MAX];
static uint8_t g_kmask[KB_MAX];
static uint8_t g_kthr[KB_MAX][8];   /* thresholds of a bracket byte (z, t) */
static uint8_t g_knthr[KB_MAX];     /* 0: masked byte */
static int g_nkb;
static int g_col_hi = -1, g_col_lo = -1, g_col_shift = 0;
static int g_kwatch[16], g_nkwatch;
#define KV_MAX 32
static char g_kvname[KV_MAX][48];
static int g_kvdrop[KV_MAX][KG_MAX];
static int g_nkv;

static void key_load(const char *path) {
    FILE *f = fopen(path, "r");
    if (!f) die("cannot open %s", path);
    char line[512];
    while (fgets(line, sizeof line, f)) {
        char *h = strchr(line, '#');
        if (h) *h = 0;
        char w[5][64];
        int n = sscanf(line, "%63s %63s %63s %63s %63s", w[0], w[1], w[2], w[3], w[4]);
        if (n <= 0) continue;
        if (!strcmp(w[0], "group") && n >= 2) {
            if (g_nkg == KG_MAX) die("too many groups");
            snprintf(g_kg[g_nkg].name, sizeof g_kg[g_nkg].name, "%s", w[1]);
            g_kg[g_nkg].start = g_nkb;
            g_kg[g_nkg].count = 0;
            g_nkg++;
        } else if (!strcmp(w[0], "b") && n >= 3) {
            if (!g_nkg || g_nkb >= KB_MAX) die("key byte outside a group or too many");
            g_kaddr[g_nkb] = (uint16_t)(ram_address(w[1]));
            g_kmask[g_nkb++] = (uint8_t)parse_hex(w[2]);
            g_kg[g_nkg - 1].count++;
        } else if (!strcmp(w[0], "r") && n >= 4) {
            int lo = ram_address(w[1]), hi = ram_address(w[2]), m = parse_hex(w[3]);
            if (hi < lo) die("empty key range");
            for (int a = lo; a <= hi; a++) {
                if (!g_nkg || g_nkb >= KB_MAX) die("key byte outside a group or too many");
                g_kaddr[g_nkb] = (uint16_t)(a & 0x7FF);
                g_kmask[g_nkb++] = (uint8_t)m;
                g_kg[g_nkg - 1].count++;
            }
        } else if ((!strcmp(w[0], "z") && n >= 2) || (!strcmp(w[0], "t") && n >= 3)) {
            if (!g_nkg || g_nkb >= KB_MAX) die("key byte outside a group or too many");
            int k = g_nkb++;
            g_kaddr[k] = (uint16_t)(ram_address(w[1]));
            g_kmask[k] = 0xFF;
            if (w[0][0] == 'z') {
                g_kthr[k][0] = 1;
                g_knthr[k] = 1;
            } else {
                char *rest = strstr(line, w[1]) + strlen(w[1]);
                for (char *t = strtok(rest, " \t\r\n"); t; t = strtok(NULL, " \t\r\n")) {
                    if (g_knthr[k] == 8) die("t: at most 8 thresholds");
                    g_kthr[k][g_knthr[k]++] = (uint8_t)parse_hex(t);
                }
            }
            g_kg[g_nkg - 1].count++;
        } else if (!strcmp(w[0], "col") && n >= 4) {
            g_col_hi = ram_address(w[1]);
            g_col_lo = ram_address(w[2]);
            g_col_shift = atoi(w[3]);
            if (g_col_shift < 0 || g_col_shift > 16) die("column shift outside 0..16");
        } else if (!strcmp(w[0], "watch") && n >= 2) {
            if (g_nkwatch >= 16) die("at most 16 key watch bytes");
            g_kwatch[g_nkwatch++] = ram_address(w[1]);
        } else if (!strcmp(w[0], "variant") && n >= 2) {
            if (g_nkv == KV_MAX) die("too many variants");
            snprintf(g_kvname[g_nkv], sizeof g_kvname[g_nkv], "%s", w[1]);
            char *rest = strstr(line, w[1]) + strlen(w[1]);
            for (char *t = strtok(rest, " \t\r\n"); t; t = strtok(NULL, " \t\r\n")) {
                int found = 0;
                for (int g = 0; g < g_nkg; g++)
                    if (!strcmp(g_kg[g].name, t)) g_kvdrop[g_nkv][g] = 1, found = 1;
                if (!found) die("variant %s: unknown group %s (define groups first)", w[1], t);
            }
            g_nkv++;
        } else {
            die("bad key line: %s", line);
        }
    }
    fclose(f);
    if (!g_nkg) die("key file has no group");
}

typedef struct {
    uint64_t hash;
    uint32_t walk;
    uint16_t frame;
    uint16_t col;
} ClassRec;

/* A slot is one way of combining the group hashes: the full key, a variant, or a --loo key. */
#define KS_MAX (1 + KV_MAX + 2 * KG_MAX)
static char g_sname[KS_MAX][64];
static uint8_t g_suse[KS_MAX][KG_MAX];
static int g_nslot;
#define KC_MAX 8
static int g_cut[KC_MAX], g_ncut;
static int g_live;
static const char *g_cover_out;
static int g_ccond_addr[8], g_ccond_val[8], g_nccond;

typedef struct {
    int tid;
    uint64_t seed;
    long walk0, walks;
    int len, style;
    long n;              /* records written */
    uint32_t *walk;
    uint16_t *frame, *col;
    uint8_t *cut;        /* 0: frame end; k: the k-th --cuts PC */
    uint64_t *sh;        /* n * g_nslot slot hashes */
    long errors;
    long cut_reached[KC_MAX], cut_tried[KC_MAX];
    long *live;          /* per key byte: frames in which it was live at the start (--live) */
    long frames;
    uint8_t *cover;      /* --cover: PC bitmap, per-PC write range, frames covered */
    uint16_t *wlo, *whi;
    uint8_t *xy;
    long cframes;
    int wmin[16], wmax[16];
    uint16_t wpc[16][32];
    int nwpc[16];
} ClassArg;

static uint8_t key_value(const LiftState *st, int i) {
    uint8_t v = st->ram[g_kaddr[i]];
    if (!g_knthr[i]) return (uint8_t)(v & g_kmask[i]);
    uint8_t b = 0;
    for (int t = 0; t < g_knthr[i]; t++) b += v >= g_kthr[i][t];
    return b;
}

static void class_record(ClassArg *ca, const LiftState *st, long walk, int frame, int cut) {
    long k = ca->n++;
    ca->walk[k] = (uint32_t)walk;
    ca->frame[k] = (uint16_t)frame;
    ca->cut[k] = (uint8_t)cut;
    int c = 0;
    if (g_col_hi >= 0) c = ((st->ram[g_col_hi] << 8) | st->ram[g_col_lo]) >> g_col_shift;
    ca->col[k] = (uint16_t)c;
    uint64_t gm[KG_MAX];
    for (int g = 0; g < g_nkg; g++) {
        uint64_t h = 0x243F6A8885A308D3ULL + (uint64_t)g;
        for (int i = g_kg[g].start; i < g_kg[g].start + g_kg[g].count; i++)
            h = mix64(h ^ ((uint64_t)key_value(st, i) | ((uint64_t)i << 8)));
        gm[g] = mix64(h ^ (0x9E3779B97F4A7C15ULL * (uint64_t)(g + 1)));
    }
    for (int s = 0; s < g_nslot; s++) {
        uint64_t h = 0;
        for (int g = 0; g < g_nkg; g++)
            if (g_suse[s][g]) h += gm[g];
        ca->sh[k * g_nslot + s] = h;
    }
}

static void class_watch(ClassArg *ca, const SymHook *h) {
    for (int e = 0; e < h->nev; e++) {
        for (int w = 0; w < g_nkwatch; w++) {
            if (h->ev[e].addr != (uint16_t)g_kwatch[w]) continue;
            int v = h->ev[e].new_val;
            if (v < ca->wmin[w]) ca->wmin[w] = v;
            if (v > ca->wmax[w]) ca->wmax[w] = v;
            int seen = 0;
            for (int i = 0; i < ca->nwpc[w]; i++) seen |= ca->wpc[w][i] == h->ev[e].pc;
            if (!seen && ca->nwpc[w] < 32) ca->wpc[w][ca->nwpc[w]++] = h->ev[e].pc;
        }
    }
}

/* Record the class at each cut of the frame that starts in `st` (re-run from the frame start). */
static void class_cuts(ClassArg *ca, const LiftState *st, uint8_t p1, SymHook *h, long walk, int frame) {
    for (int c = 0; c < g_ncut; c++) {
        LiftState mid = *st;
        h->stop_pc = g_cut[c];
        LiftError e = sym_step(&g_rom, &g_lcfg, &mid, p1, 0, h);
        ca->cut_tried[c]++;
        if (e == LIFT_OK && h->stopped) {
            ca->cut_reached[c]++;
            class_record(ca, &mid, walk, frame, c + 1);
        }
    }
    h->stop_pc = -1;
}

static void *class_thread(void *p) {
    ClassArg *ca = (ClassArg *)p;
    SymHook h;
    memset(&h, 0, sizeof h);
    h.stop_pc = -1;
    for (int w = 0; w < g_nkwatch; w++) {
        bits_set(h.watch, (unsigned)g_kwatch[w]);
        ca->wmin[w] = 256;
        ca->wmax[w] = -1;
    }
    h.track_live = g_live;
    SymHook hv;          /* coverage frames */
    memset(&hv, 0, sizeof hv);
    hv.stop_pc = -1;
    hv.cover = ca->cover;
    hv.wlo = ca->wlo;
    hv.whi = ca->whi;
    hv.xy = ca->xy;
    SymHook hc;
    memset(&hc, 0, sizeof hc);
    hc.stop_pc = -1;
    uint64_t rng = ca->seed * 0x9E3779B97F4A7C15ULL + 777;
    for (long wk = 0; wk < ca->walks; wk++) {
        const Snap *sn = &g_snaps[rng_next(&rng) % (uint64_t)g_nsnaps];
        LiftState st = sn->st;
        int style = ca->style >= 0 ? ca->style : (int)(rng_next(&rng) % 3) * 3 / 2; /* 0, 1 or 3 */
        uint8_t held = 0, prev = 0;
        int hold_left = 0;
        class_record(ca, &st, ca->walk0 + wk, 0, 0);
        for (int j = 0; j < ca->len; j++) {
            uint8_t p1 = gen_input(style, &rng, &held, &hold_left, sn, j, prev);
            prev = p1;
            if (g_ncut) class_cuts(ca, &st, p1, &hc, ca->walk0 + wk, j + 1);
            if (g_live) {
                memset(h.written, 0, sizeof h.written);
                memset(h.live_in, 0, sizeof h.live_in);
            }
            int cov = g_cover_out != NULL;
            for (int q = 0; cov && q < g_nccond; q++) cov = st.ram[g_ccond_addr[q]] == g_ccond_val[q];
            LiftError e;
            if (cov && !g_nkwatch && !g_live) {
                e = sym_step(&g_rom, &g_lcfg, &st, p1, 0, &hv);
                ca->cframes++;
            } else {
                e = (g_nkwatch || g_live) ? sym_step(&g_rom, &g_lcfg, &st, p1, 0, &h)
                                          : lift_step_fast(&g_rom, &st, p1, 0);
            }
            if (e != LIFT_OK) {
                ca->errors++;
                break;
            }
            if (g_nkwatch) class_watch(ca, &h);
            if (g_live) {
                ca->frames++;
                for (int i = 0; i < g_nkb; i++) ca->live[i] += bits_has(h.live_in, g_kaddr[i]);
            }
            class_record(ca, &st, ca->walk0 + wk, j + 1, 0);
        }
    }
    return NULL;
}

static int cmp_rec(const void *a, const void *b) {
    const ClassRec *x = (const ClassRec *)a, *y = (const ClassRec *)b;
    if (x->hash != y->hash) return x->hash < y->hash ? -1 : 1;
    if (x->frame != y->frame) return x->frame < y->frame ? -1 : 1;
    if (x->walk != y->walk) return x->walk < y->walk ? -1 : 1;
    return (int)x->col - (int)y->col;
}

static int cmp_rec_col(const void *a, const void *b) {
    const ClassRec *x = (const ClassRec *)a, *y = (const ClassRec *)b;
    if (x->col != y->col) return (int)x->col - (int)y->col;
    if (x->hash != y->hash) return x->hash < y->hash ? -1 : 1;
    return 0;
}

static int cmp_long(const void *a, const void *b) {
    long x = *(const long *)a, y = *(const long *)b;
    return x < y ? -1 : x > y;
}

/* Count the classes of slot `slot` among the records of cut `cut`; `full` adds growth and
 * per-column tables. Returns the number of distinct classes. */
static long class_count(FILE *out, const char *name, const ClassArg *ca, int nth, int slot, int cut, long walks,
                        int len, int full) {
    long n = 0;
    for (int t = 0; t < nth; t++)
        for (long i = 0; i < ca[t].n; i++) n += ca[t].cut[i] == cut;
    ClassRec *r = (ClassRec *)malloc((size_t)(n ? n : 1) * sizeof(ClassRec));
    if (!r) die("out of memory");
    long k = 0;
    for (int t = 0; t < nth; t++) {
        for (long i = 0; i < ca[t].n; i++) {
            if (ca[t].cut[i] != cut) continue;
            r[k].hash = ca[t].sh[i * g_nslot + slot];
            r[k].walk = ca[t].walk[i];
            r[k].frame = ca[t].frame[i];
            r[k].col = ca[t].col[i];
            k++;
        }
    }
    qsort(r, (size_t)n, sizeof *r, cmp_rec);
    long *perframe = (long *)calloc((size_t)len + 1, sizeof(long));
    long *firstframe = (long *)calloc((size_t)len + 1, sizeof(long));
    int nchk = 0;
    long chk[24];
    for (long w = walks; w >= 1 && nchk < 24; w /= 2) chk[nchk++] = w;
    long *firstwalk = (long *)malloc((size_t)(n ? n : 1) * sizeof(long));
    long *tmpw = (long *)malloc((size_t)(n ? n : 1) * sizeof(long));
    if (!firstwalk || !tmpw) die("out of memory");
    long distinct = 0, q1 = 0, q2 = 0;
    for (long i = 0; i < n;) {
        long j = i;
        uint32_t mw = r[i].walk;
        while (j < n && r[j].hash == r[i].hash) {
            if (j == i || r[j].frame != r[j - 1].frame) perframe[r[j].frame]++;
            if (r[j].walk < mw) mw = r[j].walk;
            tmpw[j - i] = r[j].walk;
            j++;
        }
        /* incidence: in how many walks the class occurs */
        qsort(tmpw, (size_t)(j - i), sizeof(long), cmp_long);
        long inc = 0;
        for (long q = 0; q < j - i; q++)
            if (q == 0 || tmpw[q] != tmpw[q - 1]) inc++;
        if (inc == 1) q1++;
        else if (inc == 2) q2++;
        firstframe[r[i].frame]++;
        firstwalk[distinct++] = mw;
        i = j;
    }
    free(tmpw);
    double chao2 = q2 > 0 ? (double)distinct + (double)q1 * (double)q1 / (2.0 * (double)q2) * (double)(walks - 1) / (double)walks
                          : (double)distinct + (double)q1 * (double)(q1 - 1) / 2.0;
    long pfmax = 0;
    int pfarg = 0;
    for (int f = 0; f <= len; f++)
        if (perframe[f] > pfmax) pfmax = perframe[f], pfarg = f;
    char full_name[96];
    if (cut) snprintf(full_name, sizeof full_name, "%s@%04X", name, g_cut[cut - 1]);
    else snprintf(full_name, sizeof full_name, "%s", name);
    fprintf(out, "variant %s records %ld distinct %ld maxframe %ld@%d in1walk %ld in2walks %ld chao2 %.0f\n", full_name,
            n, distinct, pfmax, pfarg, q1, q2, chao2);
    if (full) {
        qsort(firstwalk, (size_t)distinct, sizeof(long), cmp_long);
        fprintf(out, "  growth_walks");
        for (int c = nchk - 1; c >= 0; c--) {
            long lo = 0, hi = distinct;
            while (lo < hi) {
                long m = (lo + hi) / 2;
                if (firstwalk[m] < chk[c]) lo = m + 1;
                else hi = m;
            }
            fprintf(out, " %ld:%ld", chk[c], lo);
        }
        fprintf(out, "\n  growth_frames");
        long cum = 0;
        for (int f = 0; f <= len; f++) {
            cum += firstframe[f];
            if (f % 40 == 0 || f == len) fprintf(out, " %d:%ld", f, cum);
        }
        fprintf(out, "\n  perframe");
        for (int f = 0; f <= len; f += 20) fprintf(out, " %d:%ld", f, perframe[f]);
        fprintf(out, "\n");
        if (g_col_hi >= 0) {
            qsort(r, (size_t)n, sizeof *r, cmp_rec_col);
            long ncol = 0, pairs = 0, cmax = 0;
            int cmaxat = 0;
            long *cc = (long *)calloc(65536, sizeof(long));
            for (long i = 0; i < n; i++)
                if (i == 0 || r[i].col != r[i - 1].col || r[i].hash != r[i - 1].hash) cc[r[i].col]++, pairs++;
            for (int c = 0; c < 65536; c++) {
                if (!cc[c]) continue;
                ncol++;
                if (cc[c] > cmax) cmax = cc[c], cmaxat = c;
            }
            fprintf(out, "  columns %ld class-column pairs %ld max %ld@col%d\n  percol", ncol, pairs, cmax, cmaxat);
            for (int c = 0; c < 65536; c++)
                if (cc[c]) fprintf(out, " %d:%ld", c, cc[c]);
            fprintf(out, "\n");
            free(cc);
        }
    }
    fflush(out);
    free(firstwalk);
    free(perframe);
    free(firstframe);
    free(r);
    return distinct;
}

static void add_slot(const char *name, const int *use) {
    if (g_nslot == KS_MAX) die("too many slots");
    snprintf(g_sname[g_nslot], sizeof g_sname[g_nslot], "%s", name);
    for (int g = 0; g < g_nkg; g++) g_suse[g_nslot][g] = (uint8_t)use[g];
    g_nslot++;
}

static void parse_cuts(const char *s) {
    char buf[256];
    snprintf(buf, sizeof buf, "%s", s);
    for (char *t = strtok(buf, ","); t; t = strtok(NULL, ",")) {
        if (g_ncut == KC_MAX) die("at most %d cuts", KC_MAX);
        g_cut[g_ncut++] = parse_hex(t) & 0xFFFF;
    }
}

static int cmd_classes(int argc, char **argv) {
    if (argc < 5) die("usage: sym2 classes ROM CFG KEY OUT [--threads T --walks N --len L --style S --seed X --filter v,.. --first --loo --cuts PC,.. --live --cover OUT A=V,..] -- PAD..");
    for (int i = 0; i < 8; i++) g_filt[i] = -1;
    load_rom(argv[0]);
    cfg_load(argv[1], &g_cfg);
    key_load(argv[2]);
    int threads = 8, len = 520, style = -1, first = 0, loo = 0, i = 4;
    long walks = 1024;
    uint64_t seed = 1;
    for (; i < argc; i++) {
        if (i + 1 == argc) die("missing argument or step pad after %s", argv[i]);
        if (!strcmp(argv[i], "--threads")) threads = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--walks")) walks = atol(argv[++i]);
        else if (!strcmp(argv[i], "--len")) len = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--style")) style = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--seed")) seed = strtoull(argv[++i], NULL, 0);
        else if (!strcmp(argv[i], "--filter")) parse_filter(argv[++i]);
        else if (!strcmp(argv[i], "--first")) first = 1;
        else if (!strcmp(argv[i], "--loo")) loo = 1;
        else if (!strcmp(argv[i], "--cuts")) parse_cuts(argv[++i]);
        else if (!strcmp(argv[i], "--live")) g_live = 1;
        else if (!strcmp(argv[i], "--cover")) {
            if (i + 2 >= argc) die("--cover needs a destination and conditions");
            g_cover_out = argv[++i];
            char buf[256];
            snprintf(buf, sizeof buf, "%s", argv[++i]);
            for (char *t = strtok(buf, ","); t; t = strtok(NULL, ",")) {
                char *eq = strchr(t, '=');
                if (!eq || g_nccond == 8) die("--cover: bad condition %s", t);
                *eq = 0;
                g_ccond_addr[g_nccond] = ram_address(t);
                g_ccond_val[g_nccond++] = parse_hex(eq + 1) & 0xFF;
            }
        }
        else if (!strcmp(argv[i], "--")) { i++; break; }
        else die("bad arg %s", argv[i]);
    }
    if (len < 1 || len > 65000 || threads < 1 || threads > 256 ||
        walks < 1 || walks > UINT32_MAX || style < -1 || style > 3)
        die("invalid length, thread count, walk count or style");
    if (threads > walks) threads = (int)walks;
    /* slots: full, the variants, then --loo's without:G and only:G */
    int use[KG_MAX];
    for (int g = 0; g < g_nkg; g++) use[g] = 1;
    add_slot("full", use);
    for (int v = 0; v < g_nkv; v++) {
        for (int g = 0; g < g_nkg; g++) use[g] = !g_kvdrop[v][g];
        add_slot(g_kvname[v], use);
    }
    int nfull = g_nslot;
    if (loo) {
        char nm[64];
        for (int g = 0; g < g_nkg; g++) {
            for (int q = 0; q < g_nkg; q++) use[q] = q != g;
            snprintf(nm, sizeof nm, "without:%s", g_kg[g].name);
            add_slot(nm, use);
        }
        for (int g = 0; g < g_nkg; g++) {
            for (int q = 0; q < g_nkg; q++) use[q] = q == g;
            snprintf(nm, sizeof nm, "only:%s", g_kg[g].name);
            add_slot(nm, use);
        }
    }
    load_runs(argc - i, argv + i);
    /* start states */
    long cap = 256;
    g_snaps = (Snap *)malloc((size_t)cap * sizeof(Snap));
    if (!g_snaps) die("out of memory for snapshots");
    g_nsnaps = 0;
    for (int r = 0; r < g_nruns; r++) {
        LiftState st;
        init_state(&st);
        for (size_t k = 0; k < g_runs[r].pads.count; k++) {
            if (snap_ok(&st)) {
                if (g_nsnaps == cap) {
                    g_snaps = (Snap *)realloc(g_snaps, (size_t)(cap *= 2) * sizeof(Snap));
                    if (!g_snaps) die("out of memory for snapshots");
                }
                g_snaps[g_nsnaps].run = r;
                g_snaps[g_nsnaps].step = (int)k;
                g_snaps[g_nsnaps].st = st;
                g_nsnaps++;
                if (first) break;
            }
            const PadFrame *p = &g_runs[r].pads.frames[k];
            if (lift_step_fast(&g_rom, &st, p->pad1, p->pad2) != LIFT_OK)
                die("incomplete input %s at step %zu", g_runs[r].name, k);
        }
    }
    if (g_nsnaps == 0) die("no start state matches the filter");
    FILE *out = stdout;
    if (strcmp(argv[3], "-")) {
        out = fopen(argv[3], "w");
        if (!out) die("cannot write %s", argv[3]);
    }
    fprintf(out, "classes: %d start states, %ld walks x %d frames, style %d, %d groups, %d key bytes, %d cuts\n",
            g_nsnaps, walks, len, style, g_nkg, g_nkb, g_ncut);
    for (int s = 0; s < g_nsnaps && s < 64; s++)
        fprintf(out, "  start %s@%d\n", g_runs[g_snaps[s].run].name, g_snaps[s].step);
    ClassArg *ca = (ClassArg *)calloc((size_t)threads, sizeof(ClassArg));
    pthread_t *th = (pthread_t *)calloc((size_t)threads, sizeof(pthread_t));
    double t0 = now_sec();
    if (!ca || !th) die("out of memory for class workers");
    long per = walks / threads, rem = walks % threads, w0 = 0;
    for (int t = 0; t < threads; t++) {
        ca[t].tid = t;
        ca[t].seed = seed * 1000 + (uint64_t)t + 1;
        ca[t].walk0 = w0;
        ca[t].walks = per + (t < rem);
        w0 += ca[t].walks;
        ca[t].len = len;
        ca[t].style = style;
        size_t nrec = (size_t)ca[t].walks * (size_t)(len + 1) * (size_t)(1 + g_ncut);
        ca[t].walk = (uint32_t *)malloc(nrec * sizeof(uint32_t));
        ca[t].frame = (uint16_t *)malloc(nrec * sizeof(uint16_t));
        ca[t].col = (uint16_t *)malloc(nrec * sizeof(uint16_t));
        ca[t].cut = (uint8_t *)malloc(nrec);
        ca[t].sh = (uint64_t *)malloc(nrec * (size_t)g_nslot * sizeof(uint64_t));
        ca[t].live = (long *)calloc((size_t)g_nkb + 1, sizeof(long));
        if (g_cover_out) {
            ca[t].cover = (uint8_t *)calloc(8192, 1);
            ca[t].wlo = (uint16_t *)malloc(65536 * sizeof(uint16_t));
            ca[t].whi = (uint16_t *)calloc(65536, sizeof(uint16_t));
            if (!ca[t].cover || !ca[t].wlo || !ca[t].whi) die("out of memory for coverage");
            for (int q = 0; q < 65536; q++) ca[t].wlo[q] = 0xFFFF;
            ca[t].xy = (uint8_t *)malloc(65536 * 6);
            if (!ca[t].xy) die("out of memory for registers");
            for (int q = 0; q < 65536; q++) {
                ca[t].xy[6 * q] = ca[t].xy[6 * q + 2] = ca[t].xy[6 * q + 4] = 0xFF;
                ca[t].xy[6 * q + 1] = ca[t].xy[6 * q + 3] = ca[t].xy[6 * q + 5] = 0;
            }
        }
        if (!ca[t].walk || !ca[t].frame || !ca[t].col || !ca[t].cut || !ca[t].sh || !ca[t].live) die("out of memory");
        if (pthread_create(&th[t], NULL, class_thread, &ca[t])) die("cannot start worker %d", t);
    }
    long errors = 0, nrec = 0;
    for (int t = 0; t < threads; t++) {
        pthread_join(th[t], NULL);
        errors += ca[t].errors;
        nrec += ca[t].n;
    }
    fprintf(out, "walked %ld records in %.1fs, %ld interpreter errors\n", nrec, now_sec() - t0, errors);
    if (g_cover_out) {
        FILE *cf = fopen(g_cover_out, "w");
        if (!cf) die("cannot write %s", g_cover_out);
        long cfr = 0;
        for (int t = 0; t < threads; t++) cfr += ca[t].cframes;
        fprintf(cf, "frames %ld\n", cfr);
        for (int pc = 0; pc < 65536; pc++) {
            int hit = 0, lo = 0xFFFF, hi = -1;
            for (int t = 0; t < threads; t++) {
                hit |= (ca[t].cover[pc >> 3] >> (pc & 7)) & 1;
                if (ca[t].wlo[pc] < lo) lo = ca[t].wlo[pc];
                if (ca[t].wlo[pc] != 0xFFFF && ca[t].whi[pc] > hi) hi = ca[t].whi[pc];
            }
            if (hit) {
                int xl = 255, xh = 0, yl = 255, yh = 0, sl = 255, sh = 0;
                for (int t = 0; t < threads; t++) {
                    const uint8_t *r = ca[t].xy + 6 * pc;
                    if (r[0] < xl) xl = r[0];
                    if (r[1] > xh) xh = r[1];
                    if (r[2] < yl) yl = r[2];
                    if (r[3] > yh) yh = r[3];
                    if (r[4] < sl) sl = r[4];
                    if (r[5] > sh) sh = r[5];
                }
                fprintf(cf, "pc %04X\n", pc);
                if (xl <= xh) fprintf(cf, "r %04X %02X %02X %02X %02X %02X %02X\n", pc, xl, xh, yl, yh, sl, sh);
            }
            if (hi >= 0) fprintf(cf, "w %04X %04X %04X\n", pc, lo, hi);
        }
        fclose(cf);
        fprintf(out, "cover: %ld frames recorded in %s\n", cfr, g_cover_out);
    }
    if (g_live) {
        long fr = 0;
        for (int t = 0; t < threads; t++) fr += ca[t].frames;
        for (int k = 0; k < g_nkb; k++) {
            int dup = 0;
            for (int q = 0; q < k; q++) dup |= g_kaddr[q] == g_kaddr[k];
            if (dup) continue;
            long lv = 0;
            for (int t = 0; t < threads; t++) lv += ca[t].live[k];
            fprintf(out, "live %04X %ld of %ld frames\n", g_kaddr[k], lv, fr);
        }
    }
    for (int c = 0; c < g_ncut; c++) {
        long rc = 0, tc = 0;
        for (int t = 0; t < threads; t++) rc += ca[t].cut_reached[c], tc += ca[t].cut_tried[c];
        fprintf(out, "cut %04X reached in %ld of %ld frames\n", g_cut[c], rc, tc);
    }
    for (int w = 0; w < g_nkwatch; w++) {
        int mn = 256, mx = -1;
        fprintf(out, "watch %04X pcs", g_kwatch[w]);
        uint16_t pcs[64];
        int np = 0;
        for (int t = 0; t < threads; t++) {
            if (ca[t].wmin[w] < mn) mn = ca[t].wmin[w];
            if (ca[t].wmax[w] > mx) mx = ca[t].wmax[w];
            for (int q = 0; q < ca[t].nwpc[w]; q++) {
                int seen = 0;
                for (int z = 0; z < np; z++) seen |= pcs[z] == ca[t].wpc[w][q];
                if (!seen && np < 64) pcs[np++] = ca[t].wpc[w][q];
            }
        }
        for (int z = 0; z < np; z++) fprintf(out, " %04X", pcs[z]);
        if (mx < 0) fprintf(out, " written-values none\n");
        else fprintf(out, " written-values [%02X,%02X]\n", mn, mx);
    }
    for (int s = 0; s < g_nslot; s++) {
        long tot = 0;
        for (int c = 0; c <= g_ncut; c++) tot += class_count(out, g_sname[s], ca, threads, s, c, walks, len, s < nfull);
        if (g_ncut) fprintf(out, "total %s distinct %ld (frame end and %d cuts)\n", g_sname[s], tot, g_ncut);
    }
    if (out != stdout) fclose(out);
    return 0;
}

int cmd_contract(int argc, char **argv);

int main(int argc, char **argv) {
    if (argc < 2) {
        fprintf(stderr, "usage: sym2 (selftest|measure|replay|fuzz|beam|contract|classes|ramtrace|materialize) ...\n");
        return 2;
    }
    sym_init_tables();
    const char *c = argv[1];
    if (!strcmp(c, "selftest")) return cmd_selftest(argc - 2, argv + 2);
    if (!strcmp(c, "measure")) return cmd_measure(argc - 2, argv + 2);
    if (!strcmp(c, "replay")) return cmd_replay(argc - 2, argv + 2);
    if (!strcmp(c, "ramtrace")) return cmd_ramtrace(argc - 2, argv + 2);
    if (!strcmp(c, "materialize")) return cmd_materialize(argc - 2, argv + 2);
    if (!strcmp(c, "fuzz")) return cmd_fuzz(argc - 2, argv + 2);
    if (!strcmp(c, "beam")) return cmd_beam(argc - 2, argv + 2);
    if (!strcmp(c, "contract")) return cmd_contract(argc - 2, argv + 2);
    if (!strcmp(c, "classes")) return cmd_classes(argc - 2, argv + 2);
    fprintf(stderr, "unknown command %s\n", c);
    return 2;
}

/* exported for contract.c */
const LiftRom *sym2_rom(void) { return &g_rom; }
const LiftConfig *sym2_lcfg(void) { return &g_lcfg; }
void sym2_load_rom(const char *p) { load_rom(p); }
