/*
 * phi_check.c — Potential evaluation, large-scale property (a)/(b) transition
 *               verification, and adversarial beam-search falsification.
 *
 * Game-agnostic: all state predicates, coordinates, and bounds come from the
 * .phi parameter file (phi.h).
 */

#define _POSIX_C_SOURCE 200809L

#include "phi_check.h"
#include "io.h"
#include "lifted.h"
#include "phi.h"

#include <dirent.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>

static char *dup_str(const char *s) {
    size_t n = strlen(s) + 1;
    char *p = (char *)malloc(n);
    if (p) memcpy(p, s, n);
    return p;
}

static double now_sec(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec * 1e-9;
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

/* Format unique write PCs for watched RAM addresses that changed on a violating step. */
static void trace_violation_pcs(const GapRom *rom, const PhiSpec *spec,
                                const GapState *before, uint8_t p1, uint8_t p2,
                                char *out, size_t outlen) {
    GapWatch w;
    memset(&w, 0, sizeof(w));
    memcpy(w.mask, spec->watch_mask, sizeof(w.mask));
    GapWriteEvent ev[1024];
    w.events = ev;
    w.cap = 1024;
    GapState tmp = *before;
    gap_step(rom, &tmp, p1, p2, &w, 500000u);

    uint16_t pcs[64];
    uint16_t addrs[64];
    int np = 0;
    for (size_t i = 0; i < w.count; i++) {
        if (ev[i].old_val == ev[i].new_val) continue;
        int dup = 0;
        for (int j = 0; j < np; j++) {
            if (pcs[j] == ev[i].pc && addrs[j] == ev[i].addr) { dup = 1; break; }
        }
        if (!dup && np < 64) {
            pcs[np] = ev[i].pc;
            addrs[np] = ev[i].addr;
            np++;
        }
    }
    size_t pos = 0;
    out[0] = '\0';
    for (int i = 0; i < np && i < 12; i++) {
        int n = snprintf(out + pos, outlen - pos, "%s%04X->%04X",
                         i ? ";" : "", pcs[i], addrs[i]);
        if (n < 0 || pos + (size_t)n >= outlen) break;
        pos += (size_t)n;
    }
    if (np == 0) snprintf(out, outlen, "none");
}

/* ==================== phi-eval ==================== */

int cmd_phi_eval(int argc, char **argv) {
    if (argc < 1) {
        fprintf(stderr, "usage: lift-gap phi-eval ROM --phi FILE --pad FILE [--start-bit HEX] [--print-nodes] [--max-viol N]\n");
        return 2;
    }
    const char *rom_path = argv[0];
    const char *phi_path = NULL;
    const char *pad_path = NULL;
    uint8_t start_bit = 0x08u;
    int print_nodes = 0;
    int max_viol = 20;

    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--phi") == 0 && i + 1 < argc) phi_path = argv[++i];
        else if (strcmp(argv[i], "--pad") == 0 && i + 1 < argc) pad_path = argv[++i];
        else if (strcmp(argv[i], "--start-bit") == 0 && i + 1 < argc) start_bit = (uint8_t)strtoul(argv[++i], NULL, 16);
        else if (strcmp(argv[i], "--print-nodes") == 0) print_nodes = 1;
        else if (strcmp(argv[i], "--max-viol") == 0 && i + 1 < argc) max_viol = atoi(argv[++i]);
        else { fprintf(stderr, "unknown option '%s'\n", argv[i]); return 2; }
    }
    if (!phi_path) { fprintf(stderr, "phi-eval requires --phi\n"); return 2; }

    char err[256];
    PhiSpec *spec = (PhiSpec *)calloc(1, sizeof(*spec));
    if (!spec) { fprintf(stderr, "out of memory\n"); return 1; }
    if (phi_load(phi_path, spec, err, sizeof(err)) != 0) {
        fprintf(stderr, "phi error: %s\n", err);
        free(spec);
        return 1;
    }

    if (print_nodes) {
        printf("=== Nodes (%d) ===\n", spec->n_nodes);
        for (int i = 0; i < spec->n_nodes; i++) {
            printf("  [%3d] %-24s entry_phi=%6d edges=%d\n",
                   i, spec->nodes[i].name, spec->nodes[i].entry_phi, spec->nodes[i].n_edges);
        }
    }

    uint8_t gmask[GAP_RAM_SIZE];
    phi_global_read_mask(spec, gmask);
    int gbytes = 0, gbits = 0, gmasks_seen[256];
    memset(gmasks_seen, 0, sizeof(gmasks_seen));
    for (int a = 0; a < GAP_RAM_SIZE; a++) {
        if (gmask[a]) {
            gbytes++;
            gbits += __builtin_popcount((unsigned)gmask[a]);
            gmasks_seen[gmask[a]] = 1;
        }
    }
    int ndmasks = 0;
    for (int m = 1; m < 256; m++) if (gmasks_seen[m]) ndmasks++;

    if (!pad_path) {
        phi_free(spec);
        free(spec);
        return 0;
    }

    GapRom rom;
    if (gap_load_rom(rom_path, &rom, err, sizeof(err)) != 0) {
        fprintf(stderr, "rom error: %s\n", err);
        phi_free(spec);
        free(spec);
        return 1;
    }
    GapPadMovie mv = {NULL, 0};
    if (gap_pad_load(pad_path, &mv, err, sizeof(err)) != 0) {
        fprintf(stderr, "pad error: %s\n", err);
        phi_free(spec);
        free(spec);
        return 1;
    }

    GapState st;
    if (gap_init(&rom, &st, 500000u) != GAP_OK) {
        fprintf(stderr, "gap_init failed\n");
        gap_pad_free(&mv);
        phi_free(spec);
        free(spec);
        return 1;
    }

    int start_step = -1;
    int32_t phi_start = -1;
    int end_step = -1;
    size_t end_checks = 0, end_viols = 0, step_viols = 0;
    int prev_node = -999;

    for (size_t s = 0; s < mv.count; s++) {
        int n0 = -2;
        int32_t p0 = phi_eval(spec, st.ram, &n0);
        if (phi_is_end(spec, st.ram)) {
            end_checks++;
            if (p0 != 0) end_viols++;
            if (end_step < 0) end_step = (int)s;
        }
        if (start_step < 0 && (mv.frames[s].p1 & start_bit) != 0) {
            start_step = (int)s;
            phi_start = p0;
        }
        if (print_nodes && n0 != prev_node) {
            printf("  step=%5zu node=%-24s phi=%6d\n", s, node_name_safe(spec, n0), p0);
            prev_node = n0;
        }

        GapState before = st;
        GapError ge = gap_step_fast(&rom, &st, mv.frames[s].p1, mv.frames[s].p2);
        if (ge != GAP_OK) {
            fprintf(stderr, "step error %d at step %zu\n", (int)ge, s);
            break;
        }
        int n1 = -2;
        int32_t p1 = phi_eval(spec, st.ram, &n1);
        if (phi_is_end(spec, st.ram)) {
            end_checks++;
            if (p1 != 0) end_viols++;
            if (end_step < 0) end_step = (int)(s + 1);
        }
        if (p0 > 1 + p1) {
            step_viols++;
            if ((int)step_viols <= max_viol) {
                char pcs[256];
                trace_violation_pcs(&rom, spec, &before, mv.frames[s].p1, mv.frames[s].p2, pcs, sizeof(pcs));
                printf("VIOL step=%zu p1=%02X p2=%02X phi:%d->%d (drop=%d) %s->%s pcs=[%s]\n",
                       s, mv.frames[s].p1, mv.frames[s].p2, p0, p1, p0 - p1,
                       node_name_safe(spec, n0), node_name_safe(spec, n1), pcs);
            }
        }
    }

    printf("phi-eval: steps=%zu start_step=%d phi_start=%d end_step=%d clock=%d end_checks=%zu end_viols=%zu step_viols=%zu nodes=%d bytes_read=%d bits_read=%d distinct_masks=%d\n",
           mv.count, start_step, phi_start, end_step,
           (start_step >= 0 && end_step >= 0) ? (end_step - start_step) : -1,
           end_checks, end_viols, step_viols, spec->n_nodes, gbytes, gbits, ndmasks);

    gap_pad_free(&mv);
    phi_free(spec);
    free(spec);
    return (end_viols == 0 && step_viols == 0) ? 0 : 1;
}

/* ==================== phi-check ==================== */

#define MAX_VIOL_CLASSES 512

typedef struct {
    int n0, n1;
    char pcs[160];
    uint64_t count;
    int32_t max_drop;
    char sample_tag[64];
    size_t sample_step;
    uint8_t sample_p1, sample_p2;
    int32_t sample_p0, sample_p1v;
} ViolClass;

typedef struct {
    GapState st;
    char run_name[32];
    size_t step;
} SeedState;

typedef struct {
    const GapRom *rom;
    const PhiSpec *spec;
    const SeedState *seeds;
    size_t n_seeds;

    int mode; /* 0 = all256+p2, 1 = random walks, 2 = beam attacks */
    int check_p2;
    size_t all256_count;
    size_t walks_per_thread;
    int walk_len;
    size_t beam_starts;
    int beam_width;
    int beam_horizon;
    int max_log_viols;
    uint64_t rng_seed;

    /* Shared counters / violation log */
    pthread_mutex_t mu;
    size_t next_idx;
    uint64_t total_transitions;
    uint64_t total_end_checks;
    uint64_t total_end_viols;
    uint64_t total_step_viols;
    uint64_t total_errors;
    ViolClass vclasses[MAX_VIOL_CLASSES];
    int n_vclasses;
    FILE *logf;
    uint64_t logged_viols;
} CheckCtx;

static void record_violation(CheckCtx *ctx, const char *tag, size_t step,
                             const GapState *before, uint8_t p1, uint8_t p2,
                             int32_t phi0, int32_t phi1, int n0, int n1) {
    char pcs[160];
    trace_violation_pcs(ctx->rom, ctx->spec, before, p1, p2, pcs, sizeof(pcs));
    int32_t drop = phi0 - phi1;

    pthread_mutex_lock(&ctx->mu);
    ctx->total_step_viols++;
    int found = -1;
    for (int i = 0; i < ctx->n_vclasses; i++) {
        if (ctx->vclasses[i].n0 == n0 && ctx->vclasses[i].n1 == n1 &&
            strcmp(ctx->vclasses[i].pcs, pcs) == 0) {
            found = i;
            break;
        }
    }
    if (found >= 0) {
        ctx->vclasses[found].count++;
        if (drop > ctx->vclasses[found].max_drop) {
            ctx->vclasses[found].max_drop = drop;
            ctx->vclasses[found].sample_p0 = phi0;
            ctx->vclasses[found].sample_p1v = phi1;
            ctx->vclasses[found].sample_p1 = p1;
            ctx->vclasses[found].sample_p2 = p2;
            ctx->vclasses[found].sample_step = step;
            snprintf(ctx->vclasses[found].sample_tag, sizeof(ctx->vclasses[found].sample_tag), "%s", tag);
        }
    } else if (ctx->n_vclasses < MAX_VIOL_CLASSES) {
        ViolClass *vc = &ctx->vclasses[ctx->n_vclasses++];
        vc->n0 = n0; vc->n1 = n1;
        snprintf(vc->pcs, sizeof(vc->pcs), "%s", pcs);
        vc->count = 1;
        vc->max_drop = drop;
        snprintf(vc->sample_tag, sizeof(vc->sample_tag), "%s", tag);
        vc->sample_step = step;
        vc->sample_p1 = p1; vc->sample_p2 = p2;
        vc->sample_p0 = phi0; vc->sample_p1v = phi1;
    }
    if (ctx->logf && ctx->logged_viols < (uint64_t)ctx->max_log_viols) {
        ctx->logged_viols++;
        fprintf(ctx->logf, "VIOL src=%s step=%zu p1=%02X p2=%02X phi:%d->%d drop=%d %s->%s pcs=[%s]\n",
                tag, step, p1, p2, phi0, phi1, drop,
                node_name_safe(ctx->spec, n0), node_name_safe(ctx->spec, n1), pcs);
    }
    pthread_mutex_unlock(&ctx->mu);
}

static inline void check_one_trans(CheckCtx *ctx, const char *tag, size_t step,
                                   const GapState *before, int32_t phi0, int n0,
                                   uint8_t p1, uint8_t p2, GapState *after_out,
                                   int32_t *phi1_out, int *n1_out,
                                   uint64_t *loc_tr, uint64_t *loc_ec, uint64_t *loc_ev, uint64_t *loc_err) {
    GapState nxt = *before;
    GapError ge = gap_step_fast(ctx->rom, &nxt, p1, p2);
    (*loc_tr)++;
    if (ge != GAP_OK) {
        (*loc_err)++;
        if (after_out) *after_out = nxt;
        if (phi1_out) *phi1_out = phi0;
        if (n1_out) *n1_out = n0;
        return;
    }
    int n1 = -2;
    int32_t phi1 = phi_eval(ctx->spec, nxt.ram, &n1);
    if (phi_is_end(ctx->spec, nxt.ram)) {
        (*loc_ec)++;
        if (phi1 != 0) (*loc_ev)++;
    }
    if (phi0 > 1 + phi1) {
        record_violation(ctx, tag, step, before, p1, p2, phi0, phi1, n0, n1);
    }
    if (after_out) *after_out = nxt;
    if (phi1_out) *phi1_out = phi1;
    if (n1_out) *n1_out = n1;
}

/* Interesting P1 inputs for beam search (all 16 movement/action combos + L+R + Start/Select + random) */
static const uint8_t BEAM_INPUTS[20] = {
    0x00, 0x80, 0x81, 0x82, 0x83, /* none, R, R+A, R+B, R+B+A */
    0x40, 0x41, 0x42, 0x43,       /* L, L+A, L+B, L+B+A */
    0xC0, 0xC1, 0xC2, 0xC3,       /* L+R, L+R+A, L+R+B, L+R+B+A */
    0x20, 0xA0, 0x60, 0x10,       /* D, R+D, L+D, U */
    0x90, 0x08, 0x09              /* R+U, Start, A+Start */
};

typedef struct {
    GapState st;
    int32_t phi;
    int node;
    int32_t score; /* phi_root - phi - depth (higher = closer to violation!) */
    uint64_t hash;
} BeamItem;

static int cmp_beam_desc(const void *a, const void *b) {
    const BeamItem *x = (const BeamItem *)a;
    const BeamItem *y = (const BeamItem *)b;
    if (y->score != x->score) return (y->score > x->score) ? 1 : -1;
    return (x->hash < y->hash) ? -1 : (x->hash > y->hash ? 1 : 0);
}

typedef struct {
    CheckCtx *ctx;
    int tid;
} WorkerArg;

static void *worker_fn(void *arg) {
    WorkerArg *wa = (WorkerArg *)arg;
    CheckCtx *ctx = wa->ctx;
    uint64_t rng = 0x9E3779B97F4A7C15ULL ^ ctx->rng_seed ^ ((uint64_t)(wa->tid + 1) * 0xBF58476D1CE4E5B9ULL);
    if (rng == 0) rng = 0x9E3779B97F4A7C15ULL;
    uint64_t loc_tr = 0, loc_ec = 0, loc_ev = 0, loc_err = 0;

    if (ctx->mode == 0) {
        /* Exhaustive 256-input P1 sweep (+ optional P2 / joint) */
        for (;;) {
            pthread_mutex_lock(&ctx->mu);
            size_t idx = ctx->next_idx++;
            pthread_mutex_unlock(&ctx->mu);
            if (idx >= ctx->all256_count) break;
            size_t si = (idx * ctx->n_seeds) / ctx->all256_count;
            const SeedState *sd = &ctx->seeds[si];
            int n0 = -2;
            int32_t phi0 = phi_eval(ctx->spec, sd->st.ram, &n0);
            char tag[64];
            snprintf(tag, sizeof(tag), "all256:%s", sd->run_name);
            for (int p1 = 0; p1 < 256; p1++) {
                check_one_trans(ctx, tag, sd->step, &sd->st, phi0, n0,
                                (uint8_t)p1, 0, NULL, NULL, NULL,
                                &loc_tr, &loc_ec, &loc_ev, &loc_err);
            }
            if (ctx->check_p2) {
                /* Sample 32 P2 values + 32 joint (P1, P2) pairs */
                for (int k = 0; k < 32; k++) {
                    uint8_t p2 = (uint8_t)((k * 8) ^ (k & 7));
                    check_one_trans(ctx, "p2", sd->step, &sd->st, phi0, n0,
                                    0, p2, NULL, NULL, NULL,
                                    &loc_tr, &loc_ec, &loc_ev, &loc_err);
                    uint64_t r = xorshift64(&rng);
                    check_one_trans(ctx, "both", sd->step, &sd->st, phi0, n0,
                                    (uint8_t)(r & 0xFFu), (uint8_t)((r >> 8) & 0xFFu),
                                    NULL, NULL, NULL, &loc_tr, &loc_ec, &loc_ev, &loc_err);
                }
            }
            if (loc_tr >= 250000ULL) {
                pthread_mutex_lock(&ctx->mu);
                ctx->total_transitions += loc_tr;
                ctx->total_end_checks += loc_ec;
                ctx->total_end_viols += loc_ev;
                ctx->total_errors += loc_err;
                pthread_mutex_unlock(&ctx->mu);
                loc_tr = loc_ec = loc_ev = loc_err = 0;
            }
        }
    } else if (ctx->mode == 1) {
        /* Random walks from diverse seeds (mixing biased movement, L+R, arbitrary P1/P2, pause/unpause) */
        for (size_t w = 0; w < ctx->walks_per_thread; w++) {
            size_t si = (size_t)(xorshift64(&rng) % ctx->n_seeds);
            const SeedState *sd = &ctx->seeds[si];
            GapState cur = sd->st;
            int n0 = -2;
            int32_t phi0 = phi_eval(ctx->spec, cur.ram, &n0);
            int style = (int)(w & 3u); /* 0=uniform P1/P2, 1=biased right/jump/L+R, 2=held bursts, 3=uniform P1 P2=0 */
            uint8_t held_p1 = 0;
            int hold_rem = 0;
            char tag[64];
            snprintf(tag, sizeof(tag), "rand:%s", sd->run_name);

            for (int step = 0; step < ctx->walk_len; step++) {
                uint64_t r = xorshift64(&rng);
                uint8_t p1, p2 = 0;
                if (style == 0) {
                    p1 = (uint8_t)(r & 0xFFu);
                    p2 = (uint8_t)((r >> 8) & 0xFFu);
                } else if (style == 1) {
                    p1 = BEAM_INPUTS[r % 20u];
                    if ((r & 0xFF00u) == 0) p2 = (uint8_t)((r >> 16) & 0xFFu);
                } else if (style == 2) {
                    if (hold_rem <= 0) {
                        held_p1 = ((r & 3u) == 0) ? (uint8_t)((r >> 8) & 0xFFu) : BEAM_INPUTS[(r >> 8) % 20u];
                        hold_rem = 1 + (int)((r >> 16) & 15u);
                    }
                    p1 = held_p1;
                    hold_rem--;
                } else {
                    p1 = (uint8_t)(r & 0xFFu);
                }
                GapState nxt;
                int n1;
                int32_t phi1;
                check_one_trans(ctx, tag, sd->step + (size_t)step, &cur, phi0, n0,
                                p1, p2, &nxt, &phi1, &n1,
                                &loc_tr, &loc_ec, &loc_ev, &loc_err);
                cur = nxt;
                phi0 = phi1;
                n0 = n1;
                if (loc_tr >= 500000ULL) {
                    pthread_mutex_lock(&ctx->mu);
                    ctx->total_transitions += loc_tr;
                    ctx->total_end_checks += loc_ec;
                    ctx->total_end_viols += loc_ev;
                    ctx->total_errors += loc_err;
                    pthread_mutex_unlock(&ctx->mu);
                    loc_tr = loc_ec = loc_ev = loc_err = 0;
                }
            }
        }
    } else if (ctx->mode == 2) {
        /* Adversarial beam search maximizing (phi_root - phi - depth) */
        int W = ctx->beam_width;
        int H = ctx->beam_horizon;
        BeamItem *cur_beam = (BeamItem *)malloc((size_t)W * sizeof(BeamItem));
        BeamItem *cand = (BeamItem *)malloc((size_t)W * 20u * sizeof(BeamItem));
        for (;;) {
            pthread_mutex_lock(&ctx->mu);
            size_t idx = ctx->next_idx++;
            pthread_mutex_unlock(&ctx->mu);
            if (idx >= ctx->beam_starts) break;
            size_t si = (idx * ctx->n_seeds) / ctx->beam_starts;
            const SeedState *sd = &ctx->seeds[si];
            char tag[64];
            snprintf(tag, sizeof(tag), "beam:%s", sd->run_name);

            int n_root = -2;
            int32_t phi_root = phi_eval(ctx->spec, sd->st.ram, &n_root);
            cur_beam[0].st = sd->st;
            cur_beam[0].phi = phi_root;
            cur_beam[0].node = n_root;
            cur_beam[0].score = 0;
            cur_beam[0].hash = gap_state_hash(&sd->st);
            int cur_n = 1;

            for (int d = 0; d < H; d++) {
                int nc = 0;
                for (int bi = 0; bi < cur_n; bi++) {
                    for (int ii = 0; ii < 20; ii++) {
                        uint8_t p1 = BEAM_INPUTS[ii];
                        GapState nxt;
                        int n1;
                        int32_t phi1;
                        check_one_trans(ctx, tag, sd->step + (size_t)d,
                                        &cur_beam[bi].st, cur_beam[bi].phi, cur_beam[bi].node,
                                        p1, 0, &nxt, &phi1, &n1,
                                        &loc_tr, &loc_ec, &loc_ev, &loc_err);
                        cand[nc].st = nxt;
                        cand[nc].phi = phi1;
                        cand[nc].node = n1;
                        cand[nc].score = phi_root - phi1 - (d + 1);
                        cand[nc].hash = gap_state_hash(&nxt);
                        nc++;
                    }
                }
                qsort(cand, (size_t)nc, sizeof(BeamItem), cmp_beam_desc);
                cur_n = 0;
                for (int ci = 0; ci < nc && cur_n < W; ci++) {
                    int dup = 0;
                    for (int k = 0; k < cur_n; k++) {
                        if (cur_beam[k].hash == cand[ci].hash) { dup = 1; break; }
                    }
                    if (!dup) cur_beam[cur_n++] = cand[ci];
                }
            }
            if (loc_tr >= 250000ULL) {
                pthread_mutex_lock(&ctx->mu);
                ctx->total_transitions += loc_tr;
                ctx->total_end_checks += loc_ec;
                ctx->total_end_viols += loc_ev;
                ctx->total_errors += loc_err;
                pthread_mutex_unlock(&ctx->mu);
                loc_tr = loc_ec = loc_ev = loc_err = 0;
            }
        }
        free(cur_beam);
        free(cand);
    }

    pthread_mutex_lock(&ctx->mu);
    ctx->total_transitions += loc_tr;
    ctx->total_end_checks += loc_ec;
    ctx->total_end_viols += loc_ev;
    ctx->total_errors += loc_err;
    pthread_mutex_unlock(&ctx->mu);
    return NULL;
}

static int cmp_str(const void *a, const void *b) {
    return strcmp(*(const char *const *)a, *(const char *const *)b);
}

static int run_phase(CheckCtx *ctx, int threads) {
    pthread_t th[16];
    WorkerArg args[16];
    if (threads < 1) threads = 1;
    if (threads > 16) threads = 16;
    ctx->next_idx = 0;
    for (int i = 0; i < threads; i++) {
        args[i].ctx = ctx;
        args[i].tid = i;
        pthread_create(&th[i], NULL, worker_fn, &args[i]);
    }
    for (int i = 0; i < threads; i++) pthread_join(th[i], NULL);
    return 0;
}

int cmd_phi_check(int argc, char **argv) {
    if (argc < 1) {
        fprintf(stderr, "usage: lift-gap phi-check ROM --phi FILE --pads FILE_OR_DIR "
                        "[--threads 4] [--seed-stride 50] [--all256 N] [--no-p2] "
                        "[--walks N] [--walk-len L] [--beam-starts K] [--beam-width W] "
                        "[--beam-horizon H] [--log FILE] [--max-log N]\n");
        return 2;
    }
    const char *rom_path = argv[0];
    const char *phi_path = NULL;
    const char *pads_path = NULL;
    const char *log_path = NULL;
    int threads = 4;
    size_t seed_stride = 50;
    size_t all256_n = 0;
    int check_p2 = 1;
    size_t total_walks = 0;
    int walk_len = 256;
    size_t beam_starts = 0;
    int beam_width = 16;
    int beam_horizon = 24;
    int max_log = 200;
    uint64_t rng_seed = 0;

    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--phi") == 0 && i + 1 < argc) phi_path = argv[++i];
        else if (strcmp(argv[i], "--pads") == 0 && i + 1 < argc) pads_path = argv[++i];
        else if (strcmp(argv[i], "--threads") == 0 && i + 1 < argc) threads = atoi(argv[++i]);
        else if (strcmp(argv[i], "--seed-stride") == 0 && i + 1 < argc) seed_stride = (size_t)strtoull(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--all256") == 0 && i + 1 < argc) all256_n = (size_t)strtoull(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--no-p2") == 0) check_p2 = 0;
        else if (strcmp(argv[i], "--walks") == 0 && i + 1 < argc) total_walks = (size_t)strtoull(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--walk-len") == 0 && i + 1 < argc) walk_len = atoi(argv[++i]);
        else if (strcmp(argv[i], "--beam-starts") == 0 && i + 1 < argc) beam_starts = (size_t)strtoull(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--beam-width") == 0 && i + 1 < argc) beam_width = atoi(argv[++i]);
        else if (strcmp(argv[i], "--beam-horizon") == 0 && i + 1 < argc) beam_horizon = atoi(argv[++i]);
        else if (strcmp(argv[i], "--log") == 0 && i + 1 < argc) log_path = argv[++i];
        else if (strcmp(argv[i], "--max-log") == 0 && i + 1 < argc) max_log = atoi(argv[++i]);
        else if (strcmp(argv[i], "--rng-seed") == 0 && i + 1 < argc) rng_seed = (uint64_t)strtoull(argv[++i], NULL, 0);
        else { fprintf(stderr, "unknown option '%s'\n", argv[i]); return 2; }
    }
    if (!phi_path || !pads_path) {
        fprintf(stderr, "phi-check requires --phi and --pads\n");
        return 2;
    }

    char err[256];
    GapRom rom;
    if (gap_load_rom(rom_path, &rom, err, sizeof(err)) != 0) {
        fprintf(stderr, "rom error: %s\n", err);
        return 1;
    }
    PhiSpec *spec = (PhiSpec *)calloc(1, sizeof(*spec));
    if (!spec) { fprintf(stderr, "out of memory\n"); return 1; }
    if (phi_load(phi_path, spec, err, sizeof(err)) != 0) {
        fprintf(stderr, "phi error: %s\n", err);
        free(spec);
        return 1;
    }

    /* Collect pad files */
    char *files[256];
    int nf = 0;
    struct stat sb;
    if (stat(pads_path, &sb) != 0) {
        fprintf(stderr, "cannot stat '%s'\n", pads_path);
        phi_free(spec);
        free(spec);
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

    CheckCtx *ctx = (CheckCtx *)calloc(1, sizeof(*ctx));
    if (!ctx) {
        for (int fi = 0; fi < nf; fi++) free(files[fi]);
        phi_free(spec);
        free(spec);
        return 1;
    }
    ctx->rom = &rom;
    ctx->spec = spec;
    ctx->check_p2 = check_p2;
    ctx->max_log_viols = max_log;
    ctx->rng_seed = rng_seed;
    pthread_mutex_init(&ctx->mu, NULL);
    if (log_path) ctx->logf = fopen(log_path, "w");

    /* Phase 1: Replay all pad files and collect seed reservoir */
    double t0 = now_sec();
    size_t seed_cap = 32768;
    SeedState *seeds = (SeedState *)malloc(seed_cap * sizeof(SeedState));
    size_t n_seeds = 0;
    if (seed_stride == 0) seed_stride = 1;

    for (int fi = 0; fi < nf; fi++) {
        GapPadMovie mv = {NULL, 0};
        if (gap_pad_load(files[fi], &mv, err, sizeof(err)) != 0) {
            fprintf(stderr, "warn: %s: %s\n", files[fi], err);
            continue;
        }
        const char *bname = strrchr(files[fi], '/');
        bname = bname ? bname + 1 : files[fi];

        GapState st;
        if (gap_init(&rom, &st, 500000u) != GAP_OK) { gap_pad_free(&mv); continue; }
        int prev_n = -999;

        for (size_t s = 0; s < mv.count; s++) {
            int n0 = -2;
            int32_t phi0 = phi_eval(spec, st.ram, &n0);
            if (phi_is_end(spec, st.ram)) {
                ctx->total_end_checks++;
                if (phi0 != 0) ctx->total_end_viols++;
            }
            /* Always sample node-transition boundary states + strided states */
            if ((s % seed_stride == 0 || n0 != prev_n) && n_seeds < 65536) {
                if (n_seeds == seed_cap) {
                    seed_cap *= 2;
                    seeds = (SeedState *)realloc(seeds, seed_cap * sizeof(SeedState));
                }
                seeds[n_seeds].st = st;
                snprintf(seeds[n_seeds].run_name, sizeof(seeds[n_seeds].run_name), "%.31s", bname);
                seeds[n_seeds].step = s;
                n_seeds++;
            }
            prev_n = n0;

            GapState before = st;
            GapError ge = gap_step_fast(&rom, &st, mv.frames[s].p1, mv.frames[s].p2);
            ctx->total_transitions++;
            if (ge != GAP_OK) { ctx->total_errors++; break; }
            int n1 = -2;
            int32_t phi1 = phi_eval(spec, st.ram, &n1);
            if (phi_is_end(spec, st.ram)) {
                ctx->total_end_checks++;
                if (phi1 != 0) ctx->total_end_viols++;
            }
            if (phi0 > 1 + phi1) {
                record_violation(ctx, bname, s, &before, mv.frames[s].p1, mv.frames[s].p2,
                                 phi0, phi1, n0, n1);
            }
        }
        gap_pad_free(&mv);
    }

    double t1 = now_sec();
    printf("phase1(runs=%d): transitions=%llu seeds=%zu viols=%llu (%.2fs)\n",
           nf, (unsigned long long)ctx->total_transitions, n_seeds,
           (unsigned long long)ctx->total_step_viols, t1 - t0);
    fflush(stdout);

    ctx->seeds = seeds;
    ctx->n_seeds = n_seeds;

    if (all256_n > 0 && n_seeds > 0) {
        double ta = now_sec();
        uint64_t prev_tr = ctx->total_transitions;
        ctx->mode = 0;
        ctx->all256_count = all256_n;
        run_phase(ctx, threads);
        double tb = now_sec();
        printf("phase2(all256=%zu): +%llu transitions (total=%llu) viols=%llu (%.2fs, %.0f st/s)\n",
               all256_n, (unsigned long long)(ctx->total_transitions - prev_tr),
               (unsigned long long)ctx->total_transitions,
               (unsigned long long)ctx->total_step_viols,
               tb - ta, (double)(ctx->total_transitions - prev_tr) / (tb - ta + 1e-9));
        fflush(stdout);
    }

    if (beam_starts > 0 && n_seeds > 0) {
        double ta = now_sec();
        uint64_t prev_tr = ctx->total_transitions;
        ctx->mode = 2;
        ctx->beam_starts = beam_starts;
        ctx->beam_width = beam_width;
        ctx->beam_horizon = beam_horizon;
        run_phase(ctx, threads);
        double tb = now_sec();
        printf("phase3(beam=%zu W=%d H=%d): +%llu transitions (total=%llu) viols=%llu (%.2fs, %.0f st/s)\n",
               beam_starts, beam_width, beam_horizon,
               (unsigned long long)(ctx->total_transitions - prev_tr),
               (unsigned long long)ctx->total_transitions,
               (unsigned long long)ctx->total_step_viols,
               tb - ta, (double)(ctx->total_transitions - prev_tr) / (tb - ta + 1e-9));
        fflush(stdout);
    }

    if (total_walks > 0 && n_seeds > 0) {
        double ta = now_sec();
        uint64_t prev_tr = ctx->total_transitions;
        ctx->mode = 1;
        ctx->walks_per_thread = (total_walks + (size_t)threads - 1) / (size_t)threads;
        ctx->walk_len = walk_len;
        run_phase(ctx, threads);
        double tb = now_sec();
        printf("phase4(walks=%zu len=%d): +%llu transitions (total=%llu) viols=%llu (%.2fs, %.0f st/s)\n",
               total_walks, walk_len,
               (unsigned long long)(ctx->total_transitions - prev_tr),
               (unsigned long long)ctx->total_transitions,
               (unsigned long long)ctx->total_step_viols,
               tb - ta, (double)(ctx->total_transitions - prev_tr) / (tb - ta + 1e-9));
        fflush(stdout);
    }

    double dt = now_sec() - t0;
    printf("SUMMARY: transitions=%llu end_checks=%llu end_viols=%llu step_viols=%llu classes=%d errors=%llu time=%.2fs rate=%.0f st/s\n",
           (unsigned long long)ctx->total_transitions,
           (unsigned long long)ctx->total_end_checks,
           (unsigned long long)ctx->total_end_viols,
           (unsigned long long)ctx->total_step_viols,
           ctx->n_vclasses,
           (unsigned long long)ctx->total_errors,
           dt, (double)ctx->total_transitions / (dt + 1e-9));

    if (ctx->n_vclasses > 0) {
        printf("=== Violation classes (%d) ===\n", ctx->n_vclasses);
        for (int i = 0; i < ctx->n_vclasses; i++) {
            ViolClass *vc = &ctx->vclasses[i];
            printf("  [%2d] count=%-8llu max_drop=%-6d %s -> %s | sample(%s s=%zu p1=%02X p2=%02X %d->%d) pcs=[%s]\n",
                   i, (unsigned long long)vc->count, vc->max_drop,
                   node_name_safe(spec, vc->n0), node_name_safe(spec, vc->n1),
                   vc->sample_tag, vc->sample_step, vc->sample_p1, vc->sample_p2,
                   vc->sample_p0, vc->sample_p1v, vc->pcs);
        }
    }

    int rc = (ctx->total_end_viols == 0 && ctx->total_step_viols == 0) ? 0 : 1;
    if (ctx->logf) fclose(ctx->logf);
    pthread_mutex_destroy(&ctx->mu);
    free(ctx);
    free(seeds);
    for (int fi = 0; fi < nf; fi++) free(files[fi]);
    phi_free(spec);
    free(spec);
    return rc;
}
