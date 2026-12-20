/*
 * novel_driver.c — Coverage-guided novelty and damage search for lifted machine L.
 *
 * Completely game-agnostic: all watched bytes, goal predicates, measures,
 * target address ranges, corpus runs, and seed points come from CLI options
 * or external parameter files.
 */

#include "novel_driver.h"
#include "detectors.h"
#include "lift.h"
#include "novelty.h"
#include "pad.h"

#include <ctype.h>
#include <errno.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>

static double n_now_sec(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec * 1e-9;
}

static uint64_t n_xorshift64(uint64_t *s) {
    uint64_t x = *s;
    if (x == 0) x = 0x9E3779B97F4A7C15ULL;
    x ^= x << 13;
    x ^= x >> 7;
    x ^= x << 17;
    *s = x;
    return x;
}

static int n_parse_hex16(const char *s, uint16_t *out) {
    if (!s || !*s) return -1;
    while (*s && isspace((unsigned char)*s)) s++;
    if (s[0] == '$') s++;
    else if (s[0] == '0' && (s[1] == 'x' || s[1] == 'X')) s += 2;
    char *end = NULL;
    unsigned long v = strtoul(s, &end, 16);
    if (!end || end == s) return -1;
    while (*end && isspace((unsigned char)*end)) end++;
    if (*end != '\0' || v > 0xFFFFul) return -1;
    *out = (uint16_t)v;
    return 0;
}

static void n_mkdir_p(const char *dir) {
    if (!dir || !*dir) return;
    char tmp[1024];
    snprintf(tmp, sizeof(tmp), "%s", dir);
    for (char *p = tmp + 1; *p; p++) {
        if (*p == '/') {
            *p = '\0';
            mkdir(tmp, 0755);
            *p = '/';
        }
    }
    mkdir(tmp, 0755);
}

static void fmt_pad_byte(uint8_t v, char out[8]) {
    static const char chars[8] = {'R', 'L', 'D', 'U', 'T', 'S', 'B', 'A'};
    static const uint8_t bits[8] = {0x80u, 0x40u, 0x20u, 0x10u, 0x08u, 0x04u, 0x02u, 0x01u};
    for (int i = 0; i < 8; i++) out[i] = (v & bits[i]) ? chars[i] : '.';
}

static void write_pad_witness(const char *path,
                              const PadMovie *base_mv, size_t base_len,
                              const uint8_t *tail1_p1, const uint8_t *tail1_p2, size_t tail1_len,
                              const uint8_t *tail2_p1, const uint8_t *tail2_p2, size_t tail2_len) {
    FILE *f = fopen(path, "w");
    if (!f) {
        fprintf(stderr, "warn: failed to save witness '%s': %s\n", path, strerror(errno));
        return;
    }
    char line[19];
    line[8] = '|';
    line[17] = '\n';
    line[18] = '\0';
    size_t pos = 0;
    if (base_mv && base_len > 0) {
        size_t n = base_len < base_mv->count ? base_len : base_mv->count;
        for (size_t i = 0; i < n; i++) {
            fmt_pad_byte(base_mv->frames[i].pad1, line);
            fmt_pad_byte(base_mv->frames[i].pad2, line + 9);
            fwrite(line, 1, 18, f);
            pos++;
        }
        while (pos < base_len) {
            fwrite("........|........\n", 1, 18, f);
            pos++;
        }
    }
    for (size_t i = 0; i < tail1_len; i++) {
        fmt_pad_byte(tail1_p1[i], line);
        fmt_pad_byte(tail1_p2[i], line + 9);
        fwrite(line, 1, 18, f);
    }
    for (size_t i = 0; i < tail2_len; i++) {
        fmt_pad_byte(tail2_p1[i], line);
        fmt_pad_byte(tail2_p2[i], line + 9);
        fwrite(line, 1, 18, f);
    }
    fclose(f);
}

/* ============================================================================
 * Seed & Queue structures
 * ============================================================================ */

typedef struct {
    LiftState st;
    int base_idx;      /* index into movies[], or -1 if power-on */
    size_t base_len;   /* number of prefix frames from movies[base_idx] */
    uint8_t *tail_p1;
    uint8_t *tail_p2;
    size_t tail_len;
    int priority;
    uint32_t picks;
    int is_seed;       /* never evict initial seeds */
} QueueEntry;

typedef struct {
    char path[512];
    size_t start_step;
    size_t end_step;
    size_t stride;
} SeedSpec;

#define MAX_CORPUS_PATHS 256
#define MAX_SEED_SPECS   512
#define MAX_GOALS        16
#define MAX_HORIZON      512

typedef struct {
    const LiftRom *rom;
    NovelCov *cov;
    const PadMovie *movies;
    int num_movies;

    GoalRule goals[MAX_GOALS];
    int num_goals;

    QueueEntry *queue;
    int queue_len;
    int queue_cap;
    pthread_mutex_t q_mu;

    int horizon;
    int p2_prob;
    int stop_on_oracle;
    int max_oracle_witnesses;
    int max_meas_witnesses;
    const char *out_dir;
    FILE *log_fp;

    uint64_t steps_budget;
    double seconds_budget;
    double start_time;
    uint64_t base_rng;

    _Atomic uint64_t total_steps;
    _Atomic uint64_t total_rollouts;
    _Atomic uint64_t queue_adds;
    _Atomic int stop_flag;

    pthread_mutex_t out_mu;
    int oracle_witnesses_saved;
    int meas_witnesses_saved;
    uint64_t seen_oracle_sigs[256];
    int num_seen_oracle_sigs;
} NovelCtx;

static int eval_goals(const NovelCtx *ctx, const LiftState *st) {
    for (int i = 0; i < ctx->num_goals; i++) {
        const GoalRule *g = &ctx->goals[i];
        int ok = 1;
        for (int k = 0; k < g->num_conds; k++) {
            const ByteCond *c = &g->conds[k];
            uint8_t v = st->ram[c->addr];
            if (c->op == CMP_EQ && v != c->val) { ok = 0; break; }
            if (c->op == CMP_NE && v == c->val) { ok = 0; break; }
            if (c->op == CMP_GE && v < c->val) { ok = 0; break; }
            if (c->op == CMP_LE && v > c->val) { ok = 0; break; }
        }
        if (ok) return i;
    }
    return -1;
}

static int queue_add_entry(NovelCtx *ctx, const LiftState *st,
                           int base_idx, size_t base_len,
                           const uint8_t *t1_p1, const uint8_t *t1_p2, size_t t1_len,
                           const uint8_t *t2_p1, const uint8_t *t2_p2, size_t t2_len,
                           int priority, int is_seed) {
    pthread_mutex_lock(&ctx->q_mu);
    int slot = -1;
    if (ctx->queue_len < ctx->queue_cap) {
        slot = ctx->queue_len++;
    } else {
        /* Evict lowest-value non-seed entry */
        int worst_i = -1;
        int worst_score = 0x7FFFFFFF;
        for (int i = 0; i < ctx->queue_len; i++) {
            if (ctx->queue[i].is_seed) continue;
            int sc = ctx->queue[i].priority - (int)(ctx->queue[i].picks * 4u);
            if (sc < worst_score) {
                worst_score = sc;
                worst_i = i;
            }
        }
        if (worst_i >= 0 && priority > worst_score) {
            free(ctx->queue[worst_i].tail_p1);
            free(ctx->queue[worst_i].tail_p2);
            slot = worst_i;
        }
    }
    if (slot < 0) {
        pthread_mutex_unlock(&ctx->q_mu);
        return 0;
    }

    size_t nlen = t1_len + t2_len;
    uint8_t *np1 = NULL, *np2 = NULL;
    if (nlen > 0) {
        np1 = (uint8_t *)malloc(nlen);
        np2 = (uint8_t *)malloc(nlen);
        if (!np1 || !np2) {
            free(np1); free(np2);
            pthread_mutex_unlock(&ctx->q_mu);
            return 0;
        }
        if (t1_len > 0) {
            memcpy(np1, t1_p1, t1_len);
            memcpy(np2, t1_p2, t1_len);
        }
        if (t2_len > 0) {
            memcpy(np1 + t1_len, t2_p1, t2_len);
            memcpy(np2 + t1_len, t2_p2, t2_len);
        }
    }

    QueueEntry *e = &ctx->queue[slot];
    e->st = *st;
    e->base_idx = base_idx;
    e->base_len = base_len;
    e->tail_p1 = np1;
    e->tail_p2 = np2;
    e->tail_len = nlen;
    e->priority = priority;
    e->picks = 0;
    e->is_seed = is_seed;
    atomic_fetch_add_explicit(&ctx->queue_adds, 1u, memory_order_relaxed);
    pthread_mutex_unlock(&ctx->q_mu);
    return 1;
}

/* Copy a parent snapshot from the queue under lock */
static int queue_pick_parent(NovelCtx *ctx, uint64_t *rng,
                             LiftState *st_out, int *base_idx_out, size_t *base_len_out,
                             uint8_t **tail_p1_out, uint8_t **tail_p2_out, size_t *tail_len_out) {
    pthread_mutex_lock(&ctx->q_mu);
    if (ctx->queue_len <= 0) {
        pthread_mutex_unlock(&ctx->q_mu);
        return 0;
    }
    int pick = 0;
    uint64_t r = n_xorshift64(rng) % 100u;
    if (r < 50u) {
        /* Tournament of 6 favoring high priority & low picks */
        int best_i = (int)(n_xorshift64(rng) % (uint64_t)ctx->queue_len);
        int best_sc = ctx->queue[best_i].priority - (int)(ctx->queue[best_i].picks * 2u);
        for (int k = 0; k < 5; k++) {
            int j = (int)(n_xorshift64(rng) % (uint64_t)ctx->queue_len);
            int sc = ctx->queue[j].priority - (int)(ctx->queue[j].picks * 2u);
            if (sc > best_sc) { best_sc = sc; best_i = j; }
        }
        pick = best_i;
    } else if (r < 85u && ctx->queue_len > 8) {
        /* Recent entries bias */
        int span = ctx->queue_len < 64 ? ctx->queue_len : 64;
        pick = ctx->queue_len - 1 - (int)(n_xorshift64(rng) % (uint64_t)span);
    } else {
        pick = (int)(n_xorshift64(rng) % (uint64_t)ctx->queue_len);
    }

    QueueEntry *e = &ctx->queue[pick];
    e->picks++;
    *st_out = e->st;
    *base_idx_out = e->base_idx;
    *base_len_out = e->base_len;
    *tail_len_out = e->tail_len;
    *tail_p1_out = NULL;
    *tail_p2_out = NULL;
    if (e->tail_len > 0) {
        *tail_p1_out = (uint8_t *)malloc(e->tail_len);
        *tail_p2_out = (uint8_t *)malloc(e->tail_len);
        if (*tail_p1_out && *tail_p2_out) {
            memcpy(*tail_p1_out, e->tail_p1, e->tail_len);
            memcpy(*tail_p2_out, e->tail_p2, e->tail_len);
        } else {
            free(*tail_p1_out); free(*tail_p2_out);
            *tail_p1_out = NULL; *tail_p2_out = NULL;
            *tail_len_out = 0;
        }
    }
    pthread_mutex_unlock(&ctx->q_mu);
    return 1;
}

/* Generate H frames of mutated inputs using 4 strategies: hold, flip, splice, adversarial */
static void gen_mutated_inputs(const NovelCtx *ctx, uint64_t *rng,
                               int base_idx, size_t base_len, size_t tail_len,
                               uint8_t *p1, uint8_t *p2, int H) {
    static const uint8_t COMMON_P1[16] = {
        0x00, 0x80, 0x40, 0x81, 0x82, 0x83, 0x41, 0x42,
        0x43, 0x20, 0x10, 0x01, 0x02, 0xC0, 0xC3, 0x30
    };
    uint64_t mode = n_xorshift64(rng) & 3u;
    int use_p2 = ((int)(n_xorshift64(rng) % 100u) < ctx->p2_prob);

    if (mode == 1 && base_idx >= 0 && base_idx < ctx->num_movies) {
        /* Flip / mutate continuation of base movie */
        const PadMovie *mv = &ctx->movies[base_idx];
        size_t start = base_len + tail_len;
        if (start < mv->count) {
            for (int i = 0; i < H; i++) {
                size_t idx = start + (size_t)i;
                if (idx < mv->count) {
                    p1[i] = mv->frames[idx].pad1;
                    p2[i] = mv->frames[idx].pad2;
                } else {
                    p1[i] = 0; p2[i] = 0;
                }
            }
            int muts = 1 + (int)(n_xorshift64(rng) % 8u);
            for (int m = 0; m < muts; m++) {
                int pos = (int)(n_xorshift64(rng) % (uint64_t)H);
                int dur = 1 + (int)(n_xorshift64(rng) % 16u);
                uint8_t mask = (uint8_t)(n_xorshift64(rng) & 0xFFu);
                int kind = (int)(n_xorshift64(rng) % 3u);
                for (int k = 0; k < dur && pos + k < H; k++) {
                    if (kind == 0) p1[pos + k] ^= mask;
                    else if (kind == 1) p1[pos + k] = COMMON_P1[mask & 15u];
                    else p1[pos + k] = mask;
                    if (use_p2 && (n_xorshift64(rng) & 1u)) {
                        p2[pos + k] ^= (uint8_t)(n_xorshift64(rng) & 0xFFu);
                    }
                }
            }
            return;
        }
        mode = 0;
    }

    if (mode == 2 && ctx->num_movies > 0) {
        /* Splice slice from another corpus movie (optionally prefixed by base) */
        int m_idx = (int)(n_xorshift64(rng) % (uint64_t)ctx->num_movies);
        const PadMovie *mv = &ctx->movies[m_idx];
        if (mv->count > 0) {
            size_t off = (size_t)(n_xorshift64(rng) % (uint64_t)mv->count);
            for (int i = 0; i < H; i++) {
                size_t idx = (off + (size_t)i) % mv->count;
                p1[i] = mv->frames[idx].pad1;
                p2[i] = use_p2 ? (uint8_t)(mv->frames[idx].pad2 ^ (uint8_t)(n_xorshift64(rng) & 0xFFu))
                               : mv->frames[idx].pad2;
            }
            /* Apply 1..3 small mutations on top */
            int muts = 1 + (int)(n_xorshift64(rng) % 3u);
            for (int m = 0; m < muts; m++) {
                int pos = (int)(n_xorshift64(rng) % (uint64_t)H);
                int dur = 1 + (int)(n_xorshift64(rng) % 8u);
                uint8_t v = (uint8_t)(n_xorshift64(rng) & 0xFFu);
                for (int k = 0; k < dur && pos + k < H; k++) p1[pos + k] ^= v;
            }
            return;
        }
        mode = 0;
    }

    if (mode == 0) {
        /* Hold bursts (mixing realistic & illegal opposing-direction holds) */
        int i = 0;
        while (i < H) {
            int dur = 1 + (int)(n_xorshift64(rng) % 20u);
            uint64_t r = n_xorshift64(rng);
            uint8_t b1 = (r & 3u) == 0 ? (uint8_t)((r >> 8) & 0xFFu) : COMMON_P1[(r >> 8) & 15u];
            uint8_t b2 = use_p2 ? (uint8_t)((r >> 16) & 0xFFu) : 0u;
            for (int k = 0; k < dur && i < H; k++, i++) {
                p1[i] = b1;
                p2[i] = b2;
            }
        }
        return;
    }

    /* Mode 3: Adversarial / high-entropy (L+R, U+D, Start/Select, rapid toggles, P2) */
    int i = 0;
    while (i < H) {
        int dur = 1 + (int)(n_xorshift64(rng) % 6u);
        uint64_t r = n_xorshift64(rng);
        uint8_t b1 = (uint8_t)(r & 0xFFu);
        if ((r & 0x300u) == 0) b1 |= 0xC0u; /* L+R */
        else if ((r & 0x300u) == 0x100u) b1 |= 0x30u; /* U+D */
        uint8_t b2 = use_p2 ? (uint8_t)((r >> 16) & 0xFFu) : 0u;
        for (int k = 0; k < dur && i < H; k++, i++) {
            p1[i] = b1;
            p2[i] = b2;
        }
    }
}

typedef struct {
    NovelCtx *ctx;
    int tid;
} NovelWorkerArg;

static void record_oracle_hit(NovelCtx *ctx, const NovelStepResult *sres,
                              int base_idx, size_t base_len,
                              const uint8_t *t1_p1, const uint8_t *t1_p2, size_t t1_len,
                              const uint8_t *t2_p1, const uint8_t *t2_p2, size_t t2_len) {
    uint64_t sig = ((uint64_t)sres->oracle << 48) ^
                   ((uint64_t)sres->oracle_pc << 32) ^
                   ((uint64_t)sres->oracle_addr << 16) ^
                   (uint64_t)sres->oracle_op;
    pthread_mutex_lock(&ctx->out_mu);
    int dup = 0;
    for (int i = 0; i < ctx->num_seen_oracle_sigs; i++) {
        if (ctx->seen_oracle_sigs[i] == sig) { dup = 1; break; }
    }
    if (!dup && ctx->num_seen_oracle_sigs < 256) {
        ctx->seen_oracle_sigs[ctx->num_seen_oracle_sigs++] = sig;
        char wpath[1024] = "";
        if (ctx->out_dir && ctx->oracle_witnesses_saved < ctx->max_oracle_witnesses) {
            ctx->oracle_witnesses_saved++;
            snprintf(wpath, sizeof(wpath), "%s/oracle_%04d_%s_%04X_%04X.step.pad",
                     ctx->out_dir, ctx->oracle_witnesses_saved,
                     novel_oracle_name(sres->oracle), sres->oracle_pc, sres->oracle_addr);
            const PadMovie *bmv = (base_idx >= 0 && base_idx < ctx->num_movies) ? &ctx->movies[base_idx] : NULL;
            write_pad_witness(wpath, bmv, base_len, t1_p1, t1_p2, t1_len, t2_p1, t2_p2, t2_len);
        }
        size_t total_step = base_len + t1_len + t2_len;
        char line[1024];
        snprintf(line, sizeof(line),
                 "ORACLE_HIT kind=%s step=%zu pc=$%04X addr=$%04X op=$%02X val=$%02X sp=$%02X witness=%s\n",
                 novel_oracle_name(sres->oracle), total_step > 0 ? total_step - 1 : 0,
                 sres->oracle_pc, sres->oracle_addr, sres->oracle_op,
                 sres->oracle_val, sres->oracle_sp, wpath[0] ? wpath : "(none)");
        fputs(line, stdout);
        fflush(stdout);
        if (ctx->log_fp) { fputs(line, ctx->log_fp); fflush(ctx->log_fp); }
    }
    if (ctx->stop_on_oracle) {
        atomic_store_explicit(&ctx->stop_flag, 1, memory_order_relaxed);
    }
    pthread_mutex_unlock(&ctx->out_mu);
}

static void record_measure_hits(NovelCtx *ctx, const NovelStepResult *sres,
                                int base_idx, size_t base_len,
                                const uint8_t *t1_p1, const uint8_t *t1_p2, size_t t1_len,
                                const uint8_t *t2_p1, const uint8_t *t2_p2, size_t t2_len) {
    for (int i = 0; i < sres->num_events; i++) {
        const NovelEvent *ev = &sres->events[i];
        if (ev->kind != NOVEL_MEAS_MAX && ev->kind != NOVEL_MEAS_VAL &&
            ev->kind != NOVEL_MEAS_WRITE_HI) {
            continue;
        }
        pthread_mutex_lock(&ctx->out_mu);
        char wpath[1024] = "";
        if (ctx->out_dir && ctx->meas_witnesses_saved < ctx->max_meas_witnesses) {
            ctx->meas_witnesses_saved++;
            if (ev->kind == NOVEL_MEAS_MAX) {
                snprintf(wpath, sizeof(wpath), "%s/meas_max_%04X_%02X.step.pad",
                         ctx->out_dir, ev->addr, ev->val);
            } else if (ev->kind == NOVEL_MEAS_VAL) {
                snprintf(wpath, sizeof(wpath), "%s/meas_val_%04X_%02X.step.pad",
                         ctx->out_dir, ev->addr, ev->val);
            } else {
                const char *nm = (ev->aux < (uint16_t)ctx->cov->num_meas_whi)
                                     ? ctx->cov->meas_whi[ev->aux].name : "whi";
                snprintf(wpath, sizeof(wpath), "%s/meas_whi_%s_%04X.step.pad",
                         ctx->out_dir, nm, ev->addr);
            }
            const PadMovie *bmv = (base_idx >= 0 && base_idx < ctx->num_movies) ? &ctx->movies[base_idx] : NULL;
            write_pad_witness(wpath, bmv, base_len, t1_p1, t1_p2, t1_len, t2_p1, t2_p2, t2_len);
        }
        size_t total_step = base_len + t1_len + t2_len;
        char line[1024];
        snprintf(line, sizeof(line),
                 "MEASURE_HIT kind=%s step=%zu pc=$%04X addr=$%04X val=$%02X aux=%u witness=%s\n",
                 novel_event_name(ev->kind), total_step > 0 ? total_step - 1 : 0,
                 ev->pc, ev->addr, ev->val, ev->aux, wpath[0] ? wpath : "(none)");
        fputs(line, stdout);
        fflush(stdout);
        if (ctx->log_fp) { fputs(line, ctx->log_fp); fflush(ctx->log_fp); }
        pthread_mutex_unlock(&ctx->out_mu);
    }
}

static void *novel_worker(void *arg) {
    NovelWorkerArg *wa = (NovelWorkerArg *)arg;
    NovelCtx *ctx = wa->ctx;
    uint64_t rng = ctx->base_rng ^ ((uint64_t)(wa->tid + 1) * 0xD1B54A32D192ED03ULL);
    if (rng == 0) rng = 0x123456789ABCDEFULL;

    uint8_t p1[MAX_HORIZON];
    uint8_t p2[MAX_HORIZON];
    uint64_t local_steps = 0;

    while (!atomic_load_explicit(&ctx->stop_flag, memory_order_relaxed)) {
        if (ctx->steps_budget > 0 &&
            atomic_load_explicit(&ctx->total_steps, memory_order_relaxed) >= ctx->steps_budget) {
            break;
        }
        if (ctx->seconds_budget > 0.0 && (local_steps & 1023u) == 0u) {
            if (n_now_sec() - ctx->start_time >= ctx->seconds_budget) {
                atomic_store_explicit(&ctx->stop_flag, 1, memory_order_relaxed);
                break;
            }
        }

        LiftState st;
        int base_idx = -1;
        size_t base_len = 0, tail_len = 0;
        uint8_t *tail_p1 = NULL, *tail_p2 = NULL;
        if (!queue_pick_parent(ctx, &rng, &st, &base_idx, &base_len,
                               &tail_p1, &tail_p2, &tail_len)) {
            break;
        }

        int H = ctx->horizon;
        gen_mutated_inputs(ctx, &rng, base_idx, base_len, tail_len, p1, p2, H);

        int best_prox = 0;
        int added_this_ep = 0;

        for (int h = 0; h < H; h++) {
            if (atomic_load_explicit(&ctx->stop_flag, memory_order_relaxed)) break;
            NovelStepResult sres;
            LiftError e = novel_step(ctx->rom, &st, p1[h], p2[h], ctx->cov, 0, &sres);
            local_steps++;
            atomic_fetch_add_explicit(&ctx->total_steps, 1u, memory_order_relaxed);

            if (sres.oracle == ORACLE_NONE && ctx->num_goals > 0) {
                int gi = eval_goals(ctx, &st);
                if (gi >= 0) {
                    atomic_fetch_add_explicit(&ctx->cov->oracle_counts[ORACLE_GOAL], 1u, memory_order_relaxed);
                    sres.oracle = ORACLE_GOAL;
                    sres.oracle_pc = st.pc;
                    sres.oracle_addr = ctx->goals[gi].conds[0].addr;
                    sres.oracle_val = ctx->goals[gi].conds[0].val;
                    sres.oracle_sp = st.s;
                }
            }

            if (__builtin_expect(sres.oracle != ORACLE_NONE, 0)) {
                record_oracle_hit(ctx, &sres, base_idx, base_len,
                                  tail_p1, tail_p2, tail_len,
                                  p1, p2, (size_t)(h + 1));
                if (ctx->stop_on_oracle) break;
            }

            if (__builtin_expect(sres.num_events > 0, 0)) {
                record_measure_hits(ctx, &sres, base_idx, base_len,
                                    tail_p1, tail_p2, tail_len,
                                    p1, p2, (size_t)(h + 1));
            }

            int should_enqueue = 0;
            int prio = sres.novelty_score + sres.proximity_score;
            if (sres.novelty_score > 0 && added_this_ep < 3) {
                should_enqueue = 1;
            } else if (sres.proximity_score > best_prox && sres.proximity_score >= 64 && added_this_ep < 2) {
                best_prox = sres.proximity_score;
                should_enqueue = 1;
            }

            if (should_enqueue && e == LIFT_OK) {
                queue_add_entry(ctx, &st, base_idx, base_len,
                                tail_p1, tail_p2, tail_len,
                                p1, p2, (size_t)(h + 1),
                                prio, 0);
                added_this_ep++;
            }

            if (e != LIFT_OK) break;
        }

        atomic_fetch_add_explicit(&ctx->total_rollouts, 1u, memory_order_relaxed);
        free(tail_p1);
        free(tail_p2);
    }
    return NULL;
}

static void print_measures(const NovelCov *cov, const char *prefix, FILE *fp) {
    for (int i = 0; i < cov->num_meas_max; i++) {
        uint8_t mv = atomic_load(&cov->meas_max[i].max_val);
        uint16_t pc = atomic_load(&cov->meas_max[i].best_pc);
        char gbuf[32] = "";
        if (cov->meas_max[i].has_gate) {
            snprintf(gbuf, sizeof(gbuf), "@$%04X=%02X", cov->meas_max[i].gate_addr, cov->meas_max[i].gate_val);
        }
        fprintf(fp, "%s measure_max addr=$%04X%s max=$%02X (%u) pc=$%04X\n",
                prefix, cov->meas_max[i].addr, gbuf, mv, (unsigned)mv, pc);
    }
    for (int i = 0; i < cov->num_meas_vals; i++) {
        int cnt = 0;
        char gbuf[32] = "";
        if (cov->meas_vals[i].has_gate) {
            snprintf(gbuf, sizeof(gbuf), "@$%04X=%02X", cov->meas_vals[i].gate_addr, cov->meas_vals[i].gate_val);
        }
        fprintf(fp, "%s measure_values addr=$%04X%s values=[", prefix, cov->meas_vals[i].addr, gbuf);
        for (int v = 0; v < 256; v++) {
            uint64_t w = atomic_load(&cov->meas_vals[i].seen_bits[v >> 6]);
            if (w & (1ULL << (v & 63))) {
                uint16_t pc = atomic_load(&cov->meas_vals[i].writer_pc[v]);
                if (cnt > 0) fprintf(fp, " ");
                fprintf(fp, "%02X@%04X", v, pc);
                cnt++;
            }
        }
        fprintf(fp, "] count=%d\n", cnt);
    }
    for (int i = 0; i < cov->num_meas_whi; i++) {
        uint16_t hi = atomic_load(&cov->meas_whi[i].max_addr);
        uint16_t pc = atomic_load(&cov->meas_whi[i].best_pc);
        uint8_t val = atomic_load(&cov->meas_whi[i].best_val);
        char gbuf[32] = "";
        if (cov->meas_whi[i].has_gate) {
            snprintf(gbuf, sizeof(gbuf), "@$%04X=%02X", cov->meas_whi[i].gate_addr, cov->meas_whi[i].gate_val);
        }
        if (hi == 0xFFFFu) {
            fprintf(fp, "%s measure_write_hi name=%s%s max_addr=UNSEEN\n",
                    prefix, cov->meas_whi[i].name, gbuf);
        } else {
            fprintf(fp, "%s measure_write_hi name=%s%s max_addr=$%04X val=$%02X pc=$%04X\n",
                    prefix, cov->meas_whi[i].name, gbuf, hi, val, pc);
        }
    }
}

static int parse_seed_range_arg(const char *arg, SeedSpec *out) {
    /* Format: PATH:STEP  or  PATH:START:END:STRIDE */
    const char *c1 = strchr(arg, ':');
    if (!c1) return -1;
    size_t plen = (size_t)(c1 - arg);
    if (plen == 0 || plen >= sizeof(out->path)) return -1;
    memcpy(out->path, arg, plen);
    out->path[plen] = '\0';

    const char *c2 = strchr(c1 + 1, ':');
    if (!c2) {
        size_t s = (size_t)strtoull(c1 + 1, NULL, 10);
        out->start_step = s;
        out->end_step = s;
        out->stride = 1;
        return 0;
    }
    const char *c3 = strchr(c2 + 1, ':');
    out->start_step = (size_t)strtoull(c1 + 1, NULL, 10);
    out->end_step = (size_t)strtoull(c2 + 1, NULL, 10);
    out->stride = c3 ? (size_t)strtoull(c3 + 1, NULL, 10) : 1;
    if (out->stride == 0) out->stride = 1;
    return 0;
}

int cmd_novel(int argc, char **argv) {
    const char *rom_path = NULL;
    const char *out_dir = NULL;
    char *corpus_paths[MAX_CORPUS_PATHS];
    int num_corpus = 0;
    SeedSpec seed_specs[MAX_SEED_SPECS];
    int num_seed_specs = 0;

    int seed_all_stride = 0;
    int seed_poweron = 0;
    int corpus_only = 0;
    int verbose_corpus = 0;
    int threads = 4;
    int horizon = 80;
    int max_queue = 2048;
    int p2_prob = 35;
    int stop_on_oracle = 0;
    int max_oracle_w = 64;
    int max_meas_w = 128;
    uint64_t steps_budget = 0;
    double seconds_budget = 0.0;
    uint64_t rng_seed = 0xCAFEBABE12345678ULL;

    NovelCov *cov = (NovelCov *)calloc(1, sizeof(NovelCov));
    if (!cov) { fprintf(stderr, "oom allocating NovelCov\n"); return 1; }
    novel_cov_init(cov);

    GoalRule goals[MAX_GOALS];
    int num_goals = 0;

    char err[256];
    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--rom") == 0 && i + 1 < argc) {
            rom_path = argv[++i];
        } else if (strcmp(argv[i], "--out-dir") == 0 && i + 1 < argc) {
            out_dir = argv[++i];
        } else if (strcmp(argv[i], "--corpus") == 0 && i + 1 < argc) {
            if (num_corpus < MAX_CORPUS_PATHS) corpus_paths[num_corpus++] = argv[++i];
            else i++;
        } else if (strcmp(argv[i], "--corpus-list") == 0 && i + 1 < argc) {
            FILE *f = fopen(argv[++i], "r");
            if (!f) { fprintf(stderr, "cannot open corpus list '%s'\n", argv[i]); free(cov); return 1; }
            char line[512];
            while (fgets(line, sizeof(line), f)) {
                char *p = line;
                while (*p && isspace((unsigned char)*p)) p++;
                char *e = p + strlen(p);
                while (e > p && isspace((unsigned char)e[-1])) *--e = '\0';
                if (!*p || *p == '#') continue;
                if (num_corpus < MAX_CORPUS_PATHS) corpus_paths[num_corpus++] = strdup(p);
            }
            fclose(f);
        } else if (strcmp(argv[i], "--seed") == 0 && i + 1 < argc) {
            if (num_seed_specs < MAX_SEED_SPECS) {
                if (parse_seed_range_arg(argv[++i], &seed_specs[num_seed_specs]) != 0) {
                    fprintf(stderr, "bad --seed '%s'\n", argv[i]); free(cov); return 2;
                }
                num_seed_specs++;
            } else i++;
        } else if (strcmp(argv[i], "--seed-all-corpus") == 0 && i + 1 < argc) {
            seed_all_stride = atoi(argv[++i]);
        } else if (strcmp(argv[i], "--seed-poweron") == 0) {
            seed_poweron = 1;
        } else if (strcmp(argv[i], "--corpus-only") == 0) {
            corpus_only = 1;
        } else if (strcmp(argv[i], "--verbose-corpus") == 0) {
            verbose_corpus = 1;
        } else if (strcmp(argv[i], "--threads") == 0 && i + 1 < argc) {
            threads = atoi(argv[++i]);
        } else if (strcmp(argv[i], "--horizon") == 0 && i + 1 < argc) {
            horizon = atoi(argv[++i]);
        } else if (strcmp(argv[i], "--max-queue") == 0 && i + 1 < argc) {
            max_queue = atoi(argv[++i]);
        } else if (strcmp(argv[i], "--p2-prob") == 0 && i + 1 < argc) {
            p2_prob = atoi(argv[++i]);
        } else if (strcmp(argv[i], "--steps") == 0 && i + 1 < argc) {
            steps_budget = strtoull(argv[++i], NULL, 10);
        } else if (strcmp(argv[i], "--seconds") == 0 && i + 1 < argc) {
            seconds_budget = atof(argv[++i]);
        } else if (strcmp(argv[i], "--rng-seed") == 0 && i + 1 < argc) {
            rng_seed = strtoull(argv[++i], NULL, 10);
        } else if (strcmp(argv[i], "--stop-on-oracle") == 0) {
            stop_on_oracle = 1;
        } else if (strcmp(argv[i], "--strict-rts") == 0) {
            cov->strict_rts = 1;
        } else if (strcmp(argv[i], "--strict-page1") == 0) {
            cov->strict_page1 = 1;
        } else if (strcmp(argv[i], "--dispatch-rts-pc") == 0 && i + 1 < argc) {
            uint16_t pc = 0;
            if (n_parse_hex16(argv[++i], &pc) != 0) { fprintf(stderr, "bad pc\n"); free(cov); return 2; }
            novel_add_dispatch_rts_pc(cov, pc);
        } else if (strcmp(argv[i], "--watch-novel") == 0 && i + 1 < argc) {
            char copy[512];
            snprintf(copy, sizeof(copy), "%s", argv[++i]);
            char *p = copy;
            while (*p) {
                char *c = strchr(p, ',');
                if (c) *c = '\0';
                uint16_t a = 0;
                if (n_parse_hex16(p, &a) != 0) { fprintf(stderr, "bad --watch-novel '%s'\n", p); free(cov); return 2; }
                novel_add_watch_byte(cov, a);
                if (!c) break;
                p = c + 1;
            }
        } else if (strcmp(argv[i], "--watch-novel-file") == 0 && i + 1 < argc) {
            if (novel_load_watch_file(cov, argv[++i], err, sizeof(err)) != 0) {
                fprintf(stderr, "%s\n", err); free(cov); return 2;
            }
        } else if (strcmp(argv[i], "--watch-goal") == 0 && i + 1 < argc) {
            if (num_goals < MAX_GOALS) {
                DetectorConfig tmpd;
                det_config_init(&tmpd);
                if (det_add_goal_spec(&tmpd, argv[++i], err, sizeof(err)) != 0) {
                    fprintf(stderr, "%s\n", err); free(cov); return 2;
                }
                goals[num_goals++] = tmpd.goals[0];
            } else i++;
        } else if (strcmp(argv[i], "--measure-max") == 0 && i + 1 < argc) {
            if (novel_add_measure_max(cov, argv[++i], err, sizeof(err)) != 0) {
                fprintf(stderr, "%s\n", err); free(cov); return 2;
            }
        } else if (strcmp(argv[i], "--measure-values") == 0 && i + 1 < argc) {
            if (novel_add_measure_values(cov, argv[++i], err, sizeof(err)) != 0) {
                fprintf(stderr, "%s\n", err); free(cov); return 2;
            }
        } else if (strcmp(argv[i], "--measure-write-hi") == 0 && i + 1 < argc) {
            if (novel_add_measure_write_hi(cov, argv[++i], err, sizeof(err)) != 0) {
                fprintf(stderr, "%s\n", err); free(cov); return 2;
            }
        } else if (strcmp(argv[i], "--target-range") == 0 && i + 1 < argc) {
            char copy[64];
            snprintf(copy, sizeof(copy), "%s", argv[++i]);
            char *c = strchr(copy, ':');
            if (!c) { fprintf(stderr, "bad --target-range (expected LO:HI)\n"); free(cov); return 2; }
            *c = '\0';
            uint16_t lo = 0, hi = 0;
            if (n_parse_hex16(copy, &lo) != 0 || n_parse_hex16(c + 1, &hi) != 0) {
                fprintf(stderr, "bad hex in --target-range\n"); free(cov); return 2;
            }
            novel_add_target_range(cov, lo, hi);
        } else if (strcmp(argv[i], "--max-oracle-witnesses") == 0 && i + 1 < argc) {
            max_oracle_w = atoi(argv[++i]);
        } else if (strcmp(argv[i], "--max-meas-witnesses") == 0 && i + 1 < argc) {
            max_meas_w = atoi(argv[++i]);
        } else {
            fprintf(stderr, "unknown option '%s'\n", argv[i]);
            free(cov);
            return 2;
        }
    }

    if (!rom_path) {
        fprintf(stderr, "novel: --rom is required\n");
        free(cov);
        return 2;
    }
    if (threads < 1) threads = 1;
    if (threads > 8) threads = 8;
    if (horizon < 1) horizon = 1;
    if (horizon > MAX_HORIZON) horizon = MAX_HORIZON;
    if (max_queue < 16) max_queue = 16;

    LiftRom lrom;
    if (lift_load_rom(rom_path, &lrom, err, sizeof(err)) != 0) {
        fprintf(stderr, "lift_load_rom: %s\n", err);
        free(cov);
        return 1;
    }

    /* Load all corpus movies + any extra seed movie paths not already in corpus */
    int total_movies = num_corpus;
    char *all_paths[MAX_CORPUS_PATHS + MAX_SEED_SPECS];
    for (int i = 0; i < num_corpus; i++) all_paths[i] = corpus_paths[i];
    int seed_movie_idx[MAX_SEED_SPECS];
    for (int i = 0; i < num_seed_specs; i++) {
        int found = -1;
        for (int j = 0; j < total_movies; j++) {
            if (strcmp(all_paths[j], seed_specs[i].path) == 0) { found = j; break; }
        }
        if (found < 0) {
            found = total_movies;
            all_paths[total_movies++] = seed_specs[i].path;
        }
        seed_movie_idx[i] = found;
    }

    PadMovie *movies = (PadMovie *)calloc((size_t)(total_movies > 0 ? total_movies : 1), sizeof(PadMovie));
    for (int i = 0; i < total_movies; i++) {
        if (pad_load(all_paths[i], &movies[i], err, sizeof(err)) != 0) {
            fprintf(stderr, "pad_load '%s': %s\n", all_paths[i], err);
            free(cov);
            return 1;
        }
    }

    /* Phase 1: Replay corpus movies to build coverage baseline */
    double t0 = n_now_sec();
    uint64_t corpus_steps = 0;
    LiftConfig lcfg = lift_default_config();

    for (int m = 0; m < num_corpus; m++) {
        LiftState st;
        if (lift_init(&lrom, &lcfg, &st, NULL) != LIFT_OK) {
            fprintf(stderr, "lift_init failed\n");
            free(cov);
            return 1;
        }
        for (size_t s = 0; s < movies[m].count; s++) {
            NovelStepResult sres;
            LiftError e = novel_step(&lrom, &st, movies[m].frames[s].pad1, movies[m].frames[s].pad2,
                                     cov, 1, &sres);
            corpus_steps++;
            if (e != LIFT_OK) break;
        }
    }

    novel_cov_freeze_corpus(cov);
    double t_corpus = n_now_sec() - t0;

    /* Count corpus indexed writers, RTS dispatch sites, and page-1 non-push pairs */
    int corpus_idx_pcs = 0, corpus_rts_sites = 0, corpus_page1_pairs = 0;
    for (int i = 0; i < 32768; i++) {
        if (cov->corpus_idx_min[i] != 0xFFFFu) corpus_idx_pcs++;
        if (cov->corpus_dispatch_rts[i]) corpus_rts_sites++;
    }
    for (uint32_t i = 0; i < NOVEL_PAIR_CAP; i++) {
        uint32_t k = cov->corpus_pairs[i];
        if (k != 0u) {
            uint16_t a = (uint16_t)(k & 0x7FFu);
            if ((a & 0x700u) == 0x100u) corpus_page1_pairs++;
        }
    }

    printf("corpus_done: runs=%d steps=%llu elapsed=%.3fs pairs=%llu idx_writers=%d "
           "disp_targets=%llu disp_indices=%llu rts_dispatch_sites=%d page1_nonpush_pairs=%d\n",
           num_corpus, (unsigned long long)corpus_steps, t_corpus,
           (unsigned long long)cov->corpus_pair_count, corpus_idx_pcs,
           (unsigned long long)cov->corpus_disp_count,
           (unsigned long long)cov->corpus_didx_count,
           corpus_rts_sites, corpus_page1_pairs);
    print_measures(cov, "corpus", stdout);
    if (verbose_corpus) {
        uint16_t p1_lo[32768], p1_hi[32768];
        for (int i = 0; i < 32768; i++) { p1_lo[i] = 0xFFFFu; p1_hi[i] = 0u; }
        for (uint32_t i = 0; i < NOVEL_PAIR_CAP; i++) {
            uint32_t k = cov->corpus_pairs[i];
            if (k != 0u) {
                uint16_t a = (uint16_t)(k & 0x7FFu);
                if ((a & 0x700u) == 0x100u) {
                    uint16_t pcoff = (uint16_t)((k >> 11) & 0x7FFFu);
                    if (a < p1_lo[pcoff]) p1_lo[pcoff] = a;
                    if (a > p1_hi[pcoff]) p1_hi[pcoff] = a;
                }
            }
        }
        printf("corpus_page1_writers:");
        for (int i = 0; i < 32768; i++) {
            if (p1_lo[i] != 0xFFFFu) {
                printf(" $%04X:[$%04X..$%04X]", (unsigned)(0x8000u + i), p1_lo[i], p1_hi[i]);
            }
        }
        printf("\n");
    }
    fflush(stdout);

    if (corpus_only) {
        for (int i = 0; i < total_movies; i++) pad_free(&movies[i]);
        free(movies);
        free(cov);
        return 0;
    }

    if (out_dir) n_mkdir_p(out_dir);
    FILE *log_fp = NULL;
    if (out_dir) {
        char lpath[1024];
        snprintf(lpath, sizeof(lpath), "%s/novel_hits.log", out_dir);
        log_fp = fopen(lpath, "w");
    }

    NovelCtx ctx;
    memset(&ctx, 0, sizeof(ctx));
    ctx.rom = &lrom;
    ctx.cov = cov;
    ctx.movies = movies;
    ctx.num_movies = total_movies;
    for (int i = 0; i < num_goals; i++) ctx.goals[i] = goals[i];
    ctx.num_goals = num_goals;
    ctx.queue = (QueueEntry *)calloc((size_t)max_queue, sizeof(QueueEntry));
    ctx.queue_cap = max_queue;
    pthread_mutex_init(&ctx.q_mu, NULL);
    pthread_mutex_init(&ctx.out_mu, NULL);
    ctx.horizon = horizon;
    ctx.p2_prob = p2_prob;
    ctx.stop_on_oracle = stop_on_oracle;
    ctx.max_oracle_witnesses = max_oracle_w;
    ctx.max_meas_witnesses = max_meas_w;
    ctx.out_dir = out_dir;
    ctx.log_fp = log_fp;
    ctx.steps_budget = steps_budget;
    ctx.seconds_budget = seconds_budget;
    ctx.base_rng = rng_seed;

    /* Phase 2: Populate initial seed queue */
    if (seed_poweron || (num_seed_specs == 0 && seed_all_stride <= 0)) {
        LiftState st;
        if (lift_init(&lrom, &lcfg, &st, NULL) == LIFT_OK) {
            queue_add_entry(&ctx, &st, -1, 0, NULL, NULL, 0, NULL, NULL, 0, 10, 1);
        }
    }

    if (seed_all_stride > 0) {
        for (int m = 0; m < num_corpus; m++) {
            LiftState st;
            if (lift_init(&lrom, &lcfg, &st, NULL) != LIFT_OK) continue;
            for (size_t s = 0; s < movies[m].count; s++) {
                if ((s % (size_t)seed_all_stride) == 0 && ctx.queue_len < max_queue - 64) {
                    queue_add_entry(&ctx, &st, m, s, NULL, NULL, 0, NULL, NULL, 0, 10, 1);
                }
                if (lift_step(&lrom, &lcfg, &st, movies[m].frames[s].pad1, movies[m].frames[s].pad2, NULL) != LIFT_OK) {
                    break;
                }
            }
        }
    }

    /* Group seed specs per movie to replay each needed movie only once */
    for (int m = 0; m < total_movies; m++) {
        size_t max_needed = 0;
        int any = 0;
        for (int i = 0; i < num_seed_specs; i++) {
            if (seed_movie_idx[i] == m) {
                any = 1;
                if (seed_specs[i].end_step > max_needed) max_needed = seed_specs[i].end_step;
            }
        }
        if (!any) continue;
        LiftState st;
        if (lift_init(&lrom, &lcfg, &st, NULL) != LIFT_OK) continue;
        size_t limit = max_needed < movies[m].count ? max_needed : movies[m].count;
        for (size_t s = 0; s <= limit; s++) {
            int want = 0;
            for (int i = 0; i < num_seed_specs; i++) {
                if (seed_movie_idx[i] == m &&
                    s >= seed_specs[i].start_step && s <= seed_specs[i].end_step &&
                    ((s - seed_specs[i].start_step) % seed_specs[i].stride) == 0) {
                    want = 1;
                    break;
                }
            }
            if (want) {
                queue_add_entry(&ctx, &st, m, s, NULL, NULL, 0, NULL, NULL, 0, 50, 1);
            }
            if (s < movies[m].count) {
                if (lift_step(&lrom, &lcfg, &st, movies[m].frames[s].pad1, movies[m].frames[s].pad2, NULL) != LIFT_OK) {
                    break;
                }
            }
        }
    }

    printf("novel: starting threads=%d seeds=%d horizon=%d max_queue=%d budget_steps=%llu budget_sec=%.1f\n",
           threads, ctx.queue_len, horizon, max_queue,
           (unsigned long long)steps_budget, seconds_budget);
    fflush(stdout);

    ctx.start_time = n_now_sec();
    pthread_t th[8];
    NovelWorkerArg wargs[8];
    for (int t = 0; t < threads; t++) {
        wargs[t].ctx = &ctx;
        wargs[t].tid = t;
        pthread_create(&th[t], NULL, novel_worker, &wargs[t]);
    }
    for (int t = 0; t < threads; t++) {
        pthread_join(th[t], NULL);
    }

    double elapsed = n_now_sec() - ctx.start_time;
    uint64_t tot_steps = atomic_load(&ctx.total_steps);
    uint64_t tot_rolls = atomic_load(&ctx.total_rollouts);

    printf("novel_done: steps=%llu rollouts=%llu elapsed=%.3fs rate=%.1f steps/sec "
           "queue=%d queue_adds=%llu new_pairs=%llu range_exts=%llu disp_targets=%llu disp_indices=%llu\n",
           (unsigned long long)tot_steps, (unsigned long long)tot_rolls,
           elapsed, elapsed > 0.0 ? (double)tot_steps / elapsed : 0.0,
           ctx.queue_len, (unsigned long long)atomic_load(&ctx.queue_adds),
           (unsigned long long)atomic_load(&cov->novel_pair_added),
           (unsigned long long)atomic_load(&cov->novel_range_ext),
           (unsigned long long)atomic_load(&cov->novel_disp_target),
           (unsigned long long)atomic_load(&cov->novel_disp_index));

    printf("oracle_counts:");
    for (int k = 1; k < ORACLE_COUNT; k++) {
        printf(" %s=%llu", novel_oracle_name((NovelOracleKind)k),
               (unsigned long long)atomic_load(&cov->oracle_counts[k]));
    }
    printf("\n");
    print_measures(cov, "final", stdout);
    fflush(stdout);

    if (out_dir) {
        char spath[1024];
        snprintf(spath, sizeof(spath), "%s/novel_summary.txt", out_dir);
        FILE *sf = fopen(spath, "w");
        if (sf) {
            fprintf(sf, "steps=%llu rollouts=%llu elapsed=%.3fs queue=%d new_pairs=%llu range_exts=%llu disp_targets=%llu disp_indices=%llu\n",
                    (unsigned long long)tot_steps, (unsigned long long)tot_rolls, elapsed,
                    ctx.queue_len,
                    (unsigned long long)atomic_load(&cov->novel_pair_added),
                    (unsigned long long)atomic_load(&cov->novel_range_ext),
                    (unsigned long long)atomic_load(&cov->novel_disp_target),
                    (unsigned long long)atomic_load(&cov->novel_disp_index));
            fprintf(sf, "oracle_counts:");
            for (int k = 1; k < ORACLE_COUNT; k++) {
                fprintf(sf, " %s=%llu", novel_oracle_name((NovelOracleKind)k),
                        (unsigned long long)atomic_load(&cov->oracle_counts[k]));
            }
            fprintf(sf, "\n");
            print_measures(cov, "final", sf);
            fclose(sf);
        }
    }

    if (log_fp) fclose(log_fp);
    for (int i = 0; i < ctx.queue_len; i++) {
        free(ctx.queue[i].tail_p1);
        free(ctx.queue[i].tail_p2);
    }
    free(ctx.queue);
    pthread_mutex_destroy(&ctx.q_mu);
    pthread_mutex_destroy(&ctx.out_mu);
    for (int i = 0; i < total_movies; i++) pad_free(&movies[i]);
    free(movies);
    free(cov);
    return 0;
}
