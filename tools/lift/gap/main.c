/*
 * main.c — Measurement and falsification CLI for lifted NROM machines (tools/lift/gap).
 *
 * All game-specific addresses are passed via CLI flags; nothing about any
 * specific game is hardcoded here.
 *
 * Subcommands:
 *   verify       Validate L against a console .ramtrace.gz and emit frame/step map
 *   decisions    Count distinct next states over P1 (and P2) inputs per step
 *   writes       Record PC write sites to watched RAM addresses along a step-pad
 *   windows      Measure max advance of a 1- or 2-byte quantity over k=1..max_k
 *   attack       Beam search from sampled states to beat speed/progress bounds
 *   title-sweep  Measure RAM bytes affected by waiting/inputs before Start
 */

#include "io.h"
#include "lifted.h"
#include "members.h"
#include "phi_check.h"

#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int parse_hex_u16(const char *s, uint16_t *out) {
    char *end = NULL;
    unsigned long v = strtoul(s, &end, 16);
    if (!end || *end != '\0' || v > 0xFFFFu) return -1;
    *out = (uint16_t)v;
    return 0;
}

static int parse_addr_list(const char *spec, uint16_t *out, int max_n) {
    if (!spec || !*spec) return 0;
    int n = 0;
    const char *p = spec;
    while (*p && n < max_n) {
        char *end = NULL;
        unsigned long v = strtoul(p, &end, 16);
        if (!end || end == p || v >= GAP_RAM_SIZE) return -1;
        out[n++] = (uint16_t)v;
        p = end;
        if (*p == ',') p++;
        else if (*p != '\0') return -1;
    }
    return n;
}

/* Parse "PAGE:X" (2-byte big-endian) or "X" (1-byte, page=-1). */
static int parse_pos_spec(const char *spec, int *page_out, int *x_out) {
    const char *colon = strchr(spec, ':');
    if (colon) {
        char b1[16], b2[16];
        size_t l1 = (size_t)(colon - spec);
        if (l1 == 0 || l1 >= sizeof(b1)) return -1;
        memcpy(b1, spec, l1);
        b1[l1] = '\0';
        snprintf(b2, sizeof(b2), "%s", colon + 1);
        uint16_t p, x;
        if (parse_hex_u16(b1, &p) != 0 || parse_hex_u16(b2, &x) != 0) return -1;
        if (p >= GAP_RAM_SIZE || x >= GAP_RAM_SIZE) return -1;
        *page_out = (int)p;
        *x_out = (int)x;
        return 0;
    }
    uint16_t x;
    if (parse_hex_u16(spec, &x) != 0 || x >= GAP_RAM_SIZE) return -1;
    *page_out = -1;
    *x_out = (int)x;
    return 0;
}

static inline int32_t read_pos(const uint8_t ram[GAP_RAM_SIZE], int page_addr, int x_addr) {
    if (page_addr < 0) return (int32_t)ram[x_addr];
    return ((int32_t)ram[page_addr] << 8) | (int32_t)ram[x_addr];
}

/* ==================== verify ==================== */

static int cmd_verify(int argc, char **argv) {
    if (argc < 1) {
        fprintf(stderr, "usage: lift-gap verify ROM --pad FILE --trace FILE [--map-out FILE]\n");
        return 2;
    }
    const char *rom_path = argv[0];
    const char *pad_path = NULL;
    const char *trace_path = NULL;
    const char *map_out = NULL;
    int pad_offset = 1;
    int pad_offset_set = 0;

    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--pad") == 0 && i + 1 < argc) pad_path = argv[++i];
        else if (strcmp(argv[i], "--trace") == 0 && i + 1 < argc) trace_path = argv[++i];
        else if (strcmp(argv[i], "--map-out") == 0 && i + 1 < argc) map_out = argv[++i];
        else if (strcmp(argv[i], "--pad-offset") == 0 && i + 1 < argc) {
            pad_offset = atoi(argv[++i]);
            pad_offset_set = 1;
        } else {
            fprintf(stderr, "unknown option '%s'\n", argv[i]);
            return 2;
        }
    }
    if (!pad_path || !trace_path) {
        fprintf(stderr, "verify requires --pad and --trace\n");
        return 2;
    }

    char err[256];
    GapRom rom;
    if (gap_load_rom(rom_path, &rom, err, sizeof(err)) != 0) {
        fprintf(stderr, "rom error: %s\n", err);
        return 1;
    }
    GapPadMovie movie = {NULL, 0};
    if (gap_pad_load(pad_path, &movie, err, sizeof(err)) != 0) {
        fprintf(stderr, "pad error: %s\n", err);
        return 1;
    }
    uint8_t *trace = NULL;
    size_t trace_frames = 0;
    if (gap_ramtrace_load(trace_path, &trace, &trace_frames, err, sizeof(err)) != 0) {
        fprintf(stderr, "trace error: %s\n", err);
        gap_pad_free(&movie);
        return 1;
    }

    GapState st;
    if (gap_init(&rom, &st, 500000u) != GAP_OK) {
        fprintf(stderr, "gap_init failed\n");
        free(trace);
        gap_pad_free(&movie);
        return 1;
    }

    int init_frame = -1;
    for (size_t f = 0; f < 20 && f < trace_frames; f++) {
        if (memcmp(st.ram, trace + f * GAP_RAM_SIZE, GAP_RAM_SIZE) == 0) {
            init_frame = (int)f;
            break;
        }
    }
    if (init_frame < 0) {
        fprintf(stderr, "init RAM did not match any of first 20 trace frames\n");
        free(trace);
        gap_pad_free(&movie);
        return 1;
    }

    if (!pad_offset_set) {
        int best = 1;
        size_t best_m = 0;
        for (int cand = -2; cand <= 2; cand++) {
            GapState tst = st;
            size_t f = (size_t)init_frame;
            size_t m = 0;
            while (f + 1 < trace_frames && m < 100) {
                long pi = (long)f + cand;
                uint8_t p1 = (pi >= 0 && (size_t)pi < movie.count) ? movie.frames[pi].p1 : 0;
                uint8_t p2 = (pi >= 0 && (size_t)pi < movie.count) ? movie.frames[pi].p2 : 0;
                if (gap_step_fast(&rom, &tst, p1, p2) != GAP_OK) break;
                int matched = 0;
                for (size_t sk = 1; sk <= 5 && f + sk < trace_frames; sk++) {
                    if (memcmp(tst.ram, trace + (f + sk) * GAP_RAM_SIZE, GAP_RAM_SIZE) == 0) {
                        f += sk;
                        m++;
                        matched = 1;
                        break;
                    }
                }
                if (!matched) break;
            }
            if (m > best_m) { best_m = m; best = cand; }
        }
        pad_offset = best;
    }

    FILE *mf = NULL;
    if (map_out) {
        mf = fopen(map_out, "w");
        if (mf) fprintf(mf, "step,start_frame,end_frame,pad_idx,p1,p2,lag_before\n");
    }

    size_t f = (size_t)init_frame;
    size_t steps = 0;
    size_t lags = 0;
    int mismatch = 0;
    int incomplete = 0;

    while (f + 1 < trace_frames) {
        long pi = (long)f + pad_offset;
        uint8_t p1 = (pi >= 0 && (size_t)pi < movie.count) ? movie.frames[pi].p1 : 0;
        uint8_t p2 = (pi >= 0 && (size_t)pi < movie.count) ? movie.frames[pi].p2 : 0;
        if (gap_step_fast(&rom, &st, p1, p2) != GAP_OK) {
            fprintf(stderr, "step error at step=%zu frame=%zu\n", steps + 1, f);
            mismatch = 1;
            break;
        }
        size_t found_skip = 0;
        for (size_t sk = 1; sk <= 6 && f + sk < trace_frames; sk++) {
            if (memcmp(st.ram, trace + (f + sk) * GAP_RAM_SIZE, GAP_RAM_SIZE) == 0) {
                found_skip = sk;
                break;
            }
        }
        if (found_skip == 0) {
            if (f + 3 >= trace_frames) {
                /* Final frame(s) never matched; cannot observe completion within trace */
                incomplete = 1;
                break;
            }
            fprintf(stderr, "RAM mismatch at step=%zu frame=%zu\n", steps + 1, f + 1);
            mismatch = 1;
            break;
        }
        if (mf) {
            fprintf(mf, "%zu,%zu,%zu,%ld,%02X,%02X,%zu\n",
                    steps, f, f + found_skip, pi, p1, p2, found_skip - 1);
        }
        lags += (found_skip - 1);
        f += found_skip;
        steps++;
    }

    if (mf) fclose(mf);
    const char *status = mismatch ? "MISMATCH" : (incomplete ? "INCOMPLETE" : "MATCH");
    printf("verify: init_frame=%d pad_offset=%d steps=%zu end_frame=%zu/%zu lags=%zu status=%s\n",
           init_frame, pad_offset, steps, f, trace_frames, lags, status);
    free(trace);
    gap_pad_free(&movie);
    return mismatch ? 1 : (incomplete ? 3 : 0);
}

/* ==================== decisions ==================== */

typedef struct {
    const GapRom *rom;
    const GapState *states;
    const GapPadFrame *pads;
    size_t start_step;
    size_t count;
    int check_p2;
    int check_both;
    uint8_t forbid_p1_mask;
    uint16_t mask_addrs[GAP_RAM_SIZE];
    int mask_n;
    uint8_t ignore_bitmap[GAP_RAM_SIZE];
    int has_ignore;
    uint64_t (*live_after)[32]; /* optional per-step live-after bitmap */
    /* outputs */
    uint16_t *p1_distinct;
    uint16_t *p2_distinct;
    uint16_t *p2_zero_distinct;
    uint32_t *both_distinct;
    uint8_t *p1_eff_mask; /* which P1 bits ever change outcome */
    uint8_t *p2_eff_mask;
    size_t next_idx;
    pthread_mutex_t mu;
} DecCtx;

static uint64_t hash_state_masked(const GapState *st, const uint16_t *addrs, int n,
                                  const uint8_t *ignore_bm, int has_ignore,
                                  const uint64_t live_bm[32]) {
    if (live_bm) {
        uint8_t buf[GAP_RAM_SIZE];
        int k = 0;
        for (int w = 0; w < 32; w++) {
            uint64_t bits = live_bm[w];
            while (bits) {
                int b = __builtin_ctzll(bits);
                int addr = (w << 6) | b;
                if (!has_ignore || !ignore_bm[addr]) buf[k++] = st->ram[addr];
                bits &= bits - 1;
            }
        }
        return gap_hash_bytes(buf, (size_t)k);
    }
    if (n == 0 && !has_ignore) {
        return gap_hash_bytes(st->ram, GAP_RAM_SIZE);
    }
    uint8_t buf[GAP_RAM_SIZE];
    if (n > 0) {
        for (int i = 0; i < n; i++) buf[i] = st->ram[addrs[i]];
        return gap_hash_bytes(buf, (size_t)n);
    }
    for (int i = 0; i < GAP_RAM_SIZE; i++) buf[i] = ignore_bm[i] ? 0u : st->ram[i];
    return gap_hash_bytes(buf, GAP_RAM_SIZE);
}

static int state_eq_masked(const GapState *a, const GapState *b, const uint16_t *addrs, int n,
                           const uint8_t *ignore_bm, int has_ignore,
                           const uint64_t live_bm[32]) {
    if (live_bm) {
        for (int w = 0; w < 32; w++) {
            uint64_t bits = live_bm[w];
            while (bits) {
                int bit = __builtin_ctzll(bits);
                int addr = (w << 6) | bit;
                if ((!has_ignore || !ignore_bm[addr]) && a->ram[addr] != b->ram[addr]) return 0;
                bits &= bits - 1;
            }
        }
        return 1;
    }
    if (n == 0 && !has_ignore) return memcmp(a->ram, b->ram, GAP_RAM_SIZE) == 0;
    if (n > 0) {
        for (int i = 0; i < n; i++) {
            if (a->ram[addrs[i]] != b->ram[addrs[i]]) return 0;
        }
        return 1;
    }
    for (int i = 0; i < GAP_RAM_SIZE; i++) {
        if (!ignore_bm[i] && a->ram[i] != b->ram[i]) return 0;
    }
    return 1;
}

static void *dec_worker(void *arg) {
    DecCtx *ctx = (DecCtx *)arg;
    GapState *reps1 = (GapState *)malloc(256 * sizeof(GapState));
    uint64_t *h1 = (uint64_t *)malloc(256 * sizeof(uint64_t));
    uint8_t *rep1_in = (uint8_t *)malloc(256);
    GapState *reps2 = (GapState *)malloc(256 * sizeof(GapState));
    uint64_t *h2 = (uint64_t *)malloc(256 * sizeof(uint64_t));
    uint8_t *rep2_in = (uint8_t *)malloc(256);

    for (;;) {
        pthread_mutex_lock(&ctx->mu);
        size_t idx = ctx->next_idx++;
        pthread_mutex_unlock(&ctx->mu);
        if (idx >= ctx->count) break;

        const GapState *base = &ctx->states[idx];
        const uint64_t *lbm = ctx->live_after ? ctx->live_after[idx] : NULL;
        uint8_t tr_p1 = ctx->pads[ctx->start_step + idx].p1;
        uint8_t tr_p2 = ctx->pads[ctx->start_step + idx].p2;

        /* Sweep P1 inputs (skipping forbidden bits) with P2 = tr_p2 */
        uint64_t p1_hashes[256];
        int n1 = 0;
        for (int p1 = 0; p1 < 256; p1++) {
            if ((p1 & ctx->forbid_p1_mask) != 0) {
                p1_hashes[p1] = 0;
                continue;
            }
            GapState ns = *base;
            if (gap_step_fast(ctx->rom, &ns, (uint8_t)p1, tr_p2) != GAP_OK) {
                p1_hashes[p1] = 0xDEADBEEFCAFEBABEULL;
                continue;
            }
            uint64_t hv = hash_state_masked(&ns, ctx->mask_addrs, ctx->mask_n, ctx->ignore_bitmap, ctx->has_ignore, lbm);
            p1_hashes[p1] = hv;
            int found = 0;
            for (int j = 0; j < n1; j++) {
                if (h1[j] == hv && state_eq_masked(&reps1[j], &ns, ctx->mask_addrs, ctx->mask_n, ctx->ignore_bitmap, ctx->has_ignore, lbm)) {
                    found = 1;
                    break;
                }
            }
            if (!found) {
                h1[n1] = hv;
                reps1[n1] = ns;
                rep1_in[n1] = (uint8_t)p1;
                n1++;
            }
        }
        ctx->p1_distinct[idx] = (uint16_t)n1;

        /* Which P1 bits ever make a difference? */
        uint8_t em1 = 0;
        if (n1 > 1) {
            for (int b = 0; b < 8; b++) {
                uint8_t bit = (uint8_t)(1u << b);
                if (bit & ctx->forbid_p1_mask) continue;
                for (int p1 = 0; p1 < 256; p1++) {
                    if ((p1 & ctx->forbid_p1_mask) != 0) continue;
                    if ((p1 & bit) == 0 && p1_hashes[p1] != p1_hashes[p1 | bit]) {
                        em1 |= bit;
                        break;
                    }
                }
            }
        }
        ctx->p1_eff_mask[idx] = em1;

        int n2 = 1;
        int n2z = 1;
        uint8_t em2 = 0;
        if (ctx->check_p2) {
            uint64_t p2_hashes[256];
            n2 = 0;
            for (int p2 = 0; p2 < 256; p2++) {
                GapState ns = *base;
                if (gap_step_fast(ctx->rom, &ns, tr_p1, (uint8_t)p2) != GAP_OK) {
                    p2_hashes[p2] = 0xDEADBEEFCAFEBABEULL;
                    continue;
                }
                uint64_t hv = hash_state_masked(&ns, ctx->mask_addrs, ctx->mask_n, ctx->ignore_bitmap, ctx->has_ignore, lbm);
                p2_hashes[p2] = hv;
                int found = 0;
                for (int j = 0; j < n2; j++) {
                    if (h2[j] == hv && state_eq_masked(&reps2[j], &ns, ctx->mask_addrs, ctx->mask_n, ctx->ignore_bitmap, ctx->has_ignore, lbm)) {
                        found = 1;
                        break;
                    }
                }
                if (!found) {
                    h2[n2] = hv;
                    reps2[n2] = ns;
                    rep2_in[n2] = (uint8_t)p2;
                    n2++;
                }
            }
            if (n2 > 1) {
                for (int b = 0; b < 8; b++) {
                    uint8_t bit = (uint8_t)(1u << b);
                    for (int p2 = 0; p2 < 256; p2++) {
                        if ((p2 & bit) == 0 && p2_hashes[p2] != p2_hashes[p2 | bit]) {
                            em2 |= bit;
                            break;
                        }
                    }
                }
            }
            if (tr_p1 != 0) {
                uint64_t hz[256];
                n2z = 0;
                for (int p2 = 0; p2 < 256; p2++) {
                    GapState ns = *base;
                    if (gap_step_fast(ctx->rom, &ns, 0, (uint8_t)p2) != GAP_OK) continue;
                    uint64_t hv = hash_state_masked(&ns, ctx->mask_addrs, ctx->mask_n, ctx->ignore_bitmap, ctx->has_ignore, lbm);
                    int found = 0;
                    for (int j = 0; j < n2z; j++) {
                        if (hz[j] == hv) { found = 1; break; }
                    }
                    if (!found) hz[n2z++] = hv;
                }
            } else {
                n2z = n2;
            }
        }
        ctx->p2_distinct[idx] = (uint16_t)n2;
        ctx->p2_zero_distinct[idx] = (uint16_t)n2z;
        ctx->p2_eff_mask[idx] = em2;

        uint32_t nb = (uint32_t)n1;
        if (ctx->check_both && (n2 > 1 || n2z > 1)) {
            size_t cap = 4096;
            uint64_t *hb = (uint64_t *)malloc(cap * sizeof(uint64_t));
            size_t cnt = 0;
            for (int i = 0; i < n1; i++) {
                uint8_t p1 = rep1_in[i];
                for (int p2 = 0; p2 < 256; p2++) {
                    GapState ns = *base;
                    if (gap_step_fast(ctx->rom, &ns, p1, (uint8_t)p2) != GAP_OK) continue;
                    uint64_t hv = hash_state_masked(&ns, ctx->mask_addrs, ctx->mask_n, ctx->ignore_bitmap, ctx->has_ignore, lbm);
                    int found = 0;
                    for (size_t k = 0; k < cnt; k++) {
                        if (hb[k] == hv) { found = 1; break; }
                    }
                    if (!found) {
                        if (cnt == cap) {
                            cap *= 2;
                            hb = (uint64_t *)realloc(hb, cap * sizeof(uint64_t));
                        }
                        hb[cnt++] = hv;
                    }
                }
            }
            nb = (uint32_t)cnt;
            free(hb);
        }
        ctx->both_distinct[idx] = nb;
    }

    free(reps1); free(h1); free(rep1_in);
    free(reps2); free(h2); free(rep2_in);
    return NULL;
}

static int cmd_decisions(int argc, char **argv) {
    if (argc < 1) {
        fprintf(stderr, "usage: lift-gap decisions ROM --step-pad FILE [--start N] [--end N]\n"
                        "                          [--p2] [--both] [--mask ADDR,...] [--threads T] [--out FILE]\n");
        return 2;
    }
    const char *rom_path = argv[0];
    const char *pad_path = NULL;
    const char *out_path = NULL;
    const char *mask_spec = NULL;
    const char *ignore_spec = NULL;
    size_t start_step = 0, end_step = 0;
    int end_set = 0;
    int check_p2 = 0, check_both = 0, use_live = 0;
    uint8_t forbid_p1 = 0;
    int threads = 8;

    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--step-pad") == 0 && i + 1 < argc) pad_path = argv[++i];
        else if (strcmp(argv[i], "--start") == 0 && i + 1 < argc) start_step = (size_t)strtoull(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--end") == 0 && i + 1 < argc) { end_step = (size_t)strtoull(argv[++i], NULL, 10); end_set = 1; }
        else if (strcmp(argv[i], "--p2") == 0) check_p2 = 1;
        else if (strcmp(argv[i], "--both") == 0) { check_p2 = 1; check_both = 1; }
        else if (strcmp(argv[i], "--live") == 0) use_live = 1;
        else if (strcmp(argv[i], "--forbid-p1") == 0 && i + 1 < argc) forbid_p1 = (uint8_t)strtoul(argv[++i], NULL, 16);
        else if (strcmp(argv[i], "--mask") == 0 && i + 1 < argc) mask_spec = argv[++i];
        else if (strcmp(argv[i], "--ignore") == 0 && i + 1 < argc) ignore_spec = argv[++i];
        else if (strcmp(argv[i], "--threads") == 0 && i + 1 < argc) threads = atoi(argv[++i]);
        else if (strcmp(argv[i], "--out") == 0 && i + 1 < argc) out_path = argv[++i];
        else { fprintf(stderr, "unknown option '%s'\n", argv[i]); return 2; }
    }
    if (!pad_path) { fprintf(stderr, "decisions requires --step-pad\n"); return 2; }
    if (threads < 1) threads = 1;
    if (threads > 32) threads = 32;

    char err[256];
    GapRom rom;
    if (gap_load_rom(rom_path, &rom, err, sizeof(err)) != 0) {
        fprintf(stderr, "rom error: %s\n", err);
        return 1;
    }
    GapPadMovie movie = {NULL, 0};
    if (gap_pad_load(pad_path, &movie, err, sizeof(err)) != 0) {
        fprintf(stderr, "pad error: %s\n", err);
        return 1;
    }
    if (!end_set || end_step > movie.count) end_step = movie.count;
    if (start_step >= end_step) {
        fprintf(stderr, "empty step range [%zu, %zu)\n", start_step, end_step);
        gap_pad_free(&movie);
        return 2;
    }

    size_t count = end_step - start_step;
    GapState *states = (GapState *)malloc(count * sizeof(GapState));
    if (!states) { fprintf(stderr, "out of memory\n"); gap_pad_free(&movie); return 1; }

    GapState st;
    if (gap_init(&rom, &st, 500000u) != GAP_OK) {
        fprintf(stderr, "gap_init failed\n");
        free(states);
        gap_pad_free(&movie);
        return 1;
    }

    uint64_t (*live_in_all)[32] = NULL;
    uint64_t (*written_all)[32] = NULL;
    uint64_t (*live_after)[32] = NULL;
    if (use_live) {
        live_in_all = (uint64_t (*)[32])calloc(movie.count, sizeof(uint64_t[32]));
        written_all = (uint64_t (*)[32])calloc(movie.count, sizeof(uint64_t[32]));
        live_after = (uint64_t (*)[32])calloc(count, sizeof(uint64_t[32]));
    }

    size_t run_end = use_live ? movie.count : end_step;
    for (size_t s = 0; s < run_end; s++) {
        if (s >= start_step && s < end_step) states[s - start_step] = st;
        if (use_live) {
            GapWatch w;
            memset(&w, 0, sizeof(w));
            w.track_live = 1;
            if (gap_step(&rom, &st, movie.frames[s].p1, movie.frames[s].p2, &w, 500000u) != GAP_OK) {
                fprintf(stderr, "step %zu failed\n", s);
                return 1;
            }
            memcpy(live_in_all[s], w.live_in, sizeof(w.live_in));
            memcpy(written_all[s], w.written, sizeof(w.written));
        } else {
            if (gap_step_fast(&rom, &st, movie.frames[s].p1, movie.frames[s].p2) != GAP_OK) {
                fprintf(stderr, "step %zu failed\n", s);
                free(states);
                gap_pad_free(&movie);
                return 1;
            }
        }
    }
    if (use_live) {
        /* Backward liveness: live_after[s] = live_in[s+1] | (live_after[s+1] & ~written[s+1]) */
        uint64_t cur_live[32];
        memset(cur_live, 0, sizeof(cur_live));
        for (size_t s = movie.count; s > 0; s--) {
            size_t idx = s - 1;
            if (idx >= start_step && idx < end_step) {
                memcpy(live_after[idx - start_step], cur_live, sizeof(cur_live));
            }
            for (int w = 0; w < 32; w++) {
                cur_live[w] = live_in_all[idx][w] | (cur_live[w] & ~written_all[idx][w]);
            }
        }
        /* For the very last step of the movie, use its own live_in as fallback */
        if (end_step == movie.count && count > 0) {
            memcpy(live_after[count - 1], live_in_all[movie.count - 1], sizeof(cur_live));
        }
        free(live_in_all);
        free(written_all);
    }

    DecCtx ctx;
    memset(&ctx, 0, sizeof(ctx));
    ctx.rom = &rom;
    ctx.states = states;
    ctx.pads = movie.frames;
    ctx.start_step = start_step;
    ctx.count = count;
    ctx.check_p2 = check_p2;
    ctx.check_both = check_both;
    ctx.forbid_p1_mask = forbid_p1;
    ctx.live_after = live_after;
    if (mask_spec) {
        ctx.mask_n = parse_addr_list(mask_spec, ctx.mask_addrs, GAP_RAM_SIZE);
        if (ctx.mask_n < 0) { fprintf(stderr, "bad --mask\n"); free(states); gap_pad_free(&movie); return 2; }
    }
    if (ignore_spec) {
        uint16_t ign[GAP_RAM_SIZE];
        int in = parse_addr_list(ignore_spec, ign, GAP_RAM_SIZE);
        if (in < 0) { fprintf(stderr, "bad --ignore\n"); free(states); gap_pad_free(&movie); return 2; }
        for (int j = 0; j < in; j++) ctx.ignore_bitmap[ign[j]] = 1;
        ctx.has_ignore = 1;
    }
    ctx.p1_distinct = (uint16_t *)calloc(count, sizeof(uint16_t));
    ctx.p2_distinct = (uint16_t *)calloc(count, sizeof(uint16_t));
    ctx.p2_zero_distinct = (uint16_t *)calloc(count, sizeof(uint16_t));
    ctx.both_distinct = (uint32_t *)calloc(count, sizeof(uint32_t));
    ctx.p1_eff_mask = (uint8_t *)calloc(count, 1);
    ctx.p2_eff_mask = (uint8_t *)calloc(count, 1);
    pthread_mutex_init(&ctx.mu, NULL);

    pthread_t th[32];
    for (int t = 0; t < threads; t++) pthread_create(&th[t], NULL, dec_worker, &ctx);
    for (int t = 0; t < threads; t++) pthread_join(th[t], NULL);
    pthread_mutex_destroy(&ctx.mu);

    FILE *out = out_path ? fopen(out_path, "w") : stdout;
    if (!out) { fprintf(stderr, "cannot open '%s'\n", out_path); return 1; }
    fprintf(out, "step,p1_distinct,p2_distinct,p2_zero_distinct,both_distinct,p1_eff_mask,p2_eff_mask\n");
    size_t dead_p1 = 0, dec_p1 = 0, p2_matters = 0;
    for (size_t i = 0; i < count; i++) {
        if (ctx.p1_distinct[i] <= 1) dead_p1++; else dec_p1++;
        if (ctx.p2_distinct[i] > 1 || ctx.p2_zero_distinct[i] > 1) p2_matters++;
        fprintf(out, "%zu,%u,%u,%u,%u,%02X,%02X\n",
                start_step + i, ctx.p1_distinct[i], ctx.p2_distinct[i],
                ctx.p2_zero_distinct[i], ctx.both_distinct[i],
                ctx.p1_eff_mask[i], ctx.p2_eff_mask[i]);
    }
    if (out_path) {
        fclose(out);
        fprintf(stderr, "decisions: steps=%zu dead_p1=%zu decision_p1=%zu p2_matters=%zu\n",
                count, dead_p1, dec_p1, p2_matters);
    }

    free(ctx.p1_distinct); free(ctx.p2_distinct); free(ctx.p2_zero_distinct);
    free(ctx.both_distinct); free(ctx.p1_eff_mask); free(ctx.p2_eff_mask);
    free(live_after);
    free(states);
    gap_pad_free(&movie);
    return 0;
}

/* ==================== writes ==================== */

static int cmd_writes(int argc, char **argv) {
    if (argc < 1) {
        fprintf(stderr, "usage: lift-gap writes ROM --step-pad FILE --watch ADDR,... [--start N] [--end N]\n"
                        "                       [--summary-pos PAGE:X [--speed ADDR --sub ADDR]] [--out FILE]\n");
        return 2;
    }
    const char *rom_path = argv[0];
    const char *pad_path = NULL;
    const char *watch_spec = NULL;
    const char *out_path = NULL;
    const char *sum_pos_spec = NULL;
    int speed_addr = -1, sub_addr = -1;
    size_t start_step = 0, end_step = 0;
    int end_set = 0;

    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--step-pad") == 0 && i + 1 < argc) pad_path = argv[++i];
        else if (strcmp(argv[i], "--watch") == 0 && i + 1 < argc) watch_spec = argv[++i];
        else if (strcmp(argv[i], "--start") == 0 && i + 1 < argc) start_step = (size_t)strtoull(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--end") == 0 && i + 1 < argc) { end_step = (size_t)strtoull(argv[++i], NULL, 10); end_set = 1; }
        else if (strcmp(argv[i], "--summary-pos") == 0 && i + 1 < argc) sum_pos_spec = argv[++i];
        else if (strcmp(argv[i], "--speed") == 0 && i + 1 < argc) {
            uint16_t a; if (parse_hex_u16(argv[++i], &a) != 0) return 2; speed_addr = (int)a;
        } else if (strcmp(argv[i], "--sub") == 0 && i + 1 < argc) {
            uint16_t a; if (parse_hex_u16(argv[++i], &a) != 0) return 2; sub_addr = (int)a;
        } else if (strcmp(argv[i], "--out") == 0 && i + 1 < argc) out_path = argv[++i];
        else { fprintf(stderr, "unknown option '%s'\n", argv[i]); return 2; }
    }
    if (!pad_path || !watch_spec) {
        fprintf(stderr, "writes requires --step-pad and --watch\n");
        return 2;
    }

    int pos_page = -1, pos_x = -1;
    if (sum_pos_spec && parse_pos_spec(sum_pos_spec, &pos_page, &pos_x) != 0) {
        fprintf(stderr, "bad --summary-pos\n");
        return 2;
    }

    uint16_t watch_addrs[64];
    int wn = parse_addr_list(watch_spec, watch_addrs, 64);
    if (wn <= 0) { fprintf(stderr, "bad --watch\n"); return 2; }

    char err[256];
    GapRom rom;
    if (gap_load_rom(rom_path, &rom, err, sizeof(err)) != 0) {
        fprintf(stderr, "rom error: %s\n", err);
        return 1;
    }
    GapPadMovie movie = {NULL, 0};
    if (gap_pad_load(pad_path, &movie, err, sizeof(err)) != 0) {
        fprintf(stderr, "pad error: %s\n", err);
        return 1;
    }
    if (!end_set || end_step > movie.count) end_step = movie.count;

    GapWatch w;
    memset(&w, 0, sizeof(w));
    for (int i = 0; i < wn; i++) gap_watch_add(&w, watch_addrs[i]);
    w.cap = 4096;
    w.events = (GapWriteEvent *)malloc(w.cap * sizeof(GapWriteEvent));

    GapState st;
    if (gap_init(&rom, &st, 500000u) != GAP_OK) {
        fprintf(stderr, "gap_init failed\n");
        free(w.events);
        gap_pad_free(&movie);
        return 1;
    }

    FILE *out = out_path ? fopen(out_path, "w") : stdout;
    if (!sum_pos_spec) {
        fprintf(out, "step,pc,addr,old,new\n");
        for (size_t s = 0; s < end_step; s++) {
            gap_watch_clear(&w);
            GapWatch *wp = (s >= start_step) ? &w : NULL;
            if (gap_step(&rom, &st, movie.frames[s].p1, movie.frames[s].p2, wp, 500000u) != GAP_OK) {
                fprintf(stderr, "step %zu failed\n", s);
                break;
            }
            if (wp) {
                for (size_t j = 0; j < w.count; j++) {
                    GapWriteEvent *e = &w.events[j];
                    fprintf(out, "%zu,%04X,%04X,%02X,%02X\n", s, e->pc, e->addr, e->old_val, e->new_val);
                }
            }
        }
    } else {
        /* Per-step summary of PC-signature -> count, min_delta, max_delta, extra_vs_speed */
        typedef struct {
            char sig[128];
            uint64_t count;
            int32_t min_d, max_d;
            int32_t min_ex, max_ex;
            size_t ex_step;
            int32_t ex_old, ex_new;
            int32_t ex_spd;
        } SigStat;
        SigStat stats[256];
        int n_stats = 0;

        for (size_t s = 0; s < end_step; s++) {
            int32_t old_pos = read_pos(st.ram, pos_page, pos_x);
            int32_t old_sub = (sub_addr >= 0) ? (int32_t)st.ram[sub_addr] : 0;
            gap_watch_clear(&w);
            GapWatch *wp = (s >= start_step) ? &w : NULL;
            if (gap_step(&rom, &st, movie.frames[s].p1, movie.frames[s].p2, wp, 500000u) != GAP_OK) {
                fprintf(stderr, "step %zu failed\n", s);
                break;
            }
            if (!wp || w.count == 0) continue;
            int32_t new_pos = read_pos(st.ram, pos_page, pos_x);
            int32_t delta = new_pos - old_pos;
            int32_t new_spd = (speed_addr >= 0) ? (int32_t)(int8_t)st.ram[speed_addr] : 0;
            /* Expected delta from signed 4.4 speed + 8-bit subpixel */
            int32_t exp_d = 0;
            if (speed_addr >= 0 && sub_addr >= 0) {
                uint8_t frac = (uint8_t)((uint8_t)new_spd << 4);
                int carry = ((old_sub + frac) > 0xFF) ? 1 : 0;
                exp_d = ((int32_t)new_spd >= 0 ? (new_spd >> 4) : -(((-new_spd) + 15) >> 4)) + carry;
            }
            int32_t extra = delta - exp_d;

            /* Build ordered unique-per-occurrence PC:ADDR signature */
            char sig[128];
            sig[0] = '\0';
            size_t slen = 0;
            for (size_t j = 0; j < w.count && slen + 12 < sizeof(sig); j++) {
                slen += (size_t)snprintf(sig + slen, sizeof(sig) - slen, "%s%04X:%04X",
                                         j ? ";" : "", w.events[j].pc, w.events[j].addr);
            }
            int found = -1;
            for (int k = 0; k < n_stats; k++) {
                if (strcmp(stats[k].sig, sig) == 0) { found = k; break; }
            }
            if (found < 0 && n_stats < 256) {
                found = n_stats++;
                snprintf(stats[found].sig, sizeof(stats[found].sig), "%s", sig);
                stats[found].count = 0;
                stats[found].min_d = stats[found].max_d = delta;
                stats[found].min_ex = stats[found].max_ex = extra;
                stats[found].ex_step = s;
                stats[found].ex_old = old_pos;
                stats[found].ex_new = new_pos;
                stats[found].ex_spd = new_spd;
            }
            if (found >= 0) {
                SigStat *ss = &stats[found];
                ss->count++;
                if (delta < ss->min_d) ss->min_d = delta;
                if (delta > ss->max_d) {
                    ss->max_d = delta;
                    ss->ex_step = s;
                    ss->ex_old = old_pos;
                    ss->ex_new = new_pos;
                    ss->ex_spd = new_spd;
                }
                if (extra < ss->min_ex) ss->min_ex = extra;
                if (extra > ss->max_ex) ss->max_ex = extra;
            }
        }

        fprintf(out, "sig,count,min_delta,max_delta,min_extra,max_extra,max_step,old_pos,new_pos,spd\n");
        for (int k = 0; k < n_stats; k++) {
            SigStat *ss = &stats[k];
            fprintf(out, "%s,%llu,%d,%d,%d,%d,%zu,%d,%d,%d\n",
                    ss->sig, (unsigned long long)ss->count, ss->min_d, ss->max_d,
                    ss->min_ex, ss->max_ex, ss->ex_step, ss->ex_old, ss->ex_new, ss->ex_spd);
        }
    }

    if (out_path) fclose(out);
    free(w.events);
    gap_pad_free(&movie);
    return 0;
}

/* ==================== windows ==================== */

static int cmd_windows(int argc, char **argv) {
    if (argc < 1) {
        fprintf(stderr, "usage: lift-gap windows (--trace FILE | ROM --step-pad FILE) --pos PAGE:X\n"
                        "                        [--segment ADDR,...] [--max-k K]\n");
        return 2;
    }
    const char *rom_path = NULL;
    const char *pad_path = NULL;
    const char *trace_path = NULL;
    const char *pos_spec = NULL;
    const char *seg_spec = NULL;
    int max_k = 256;

    for (int i = 0; i < argc; i++) {
        if (strcmp(argv[i], "--trace") == 0 && i + 1 < argc) trace_path = argv[++i];
        else if (strcmp(argv[i], "--step-pad") == 0 && i + 1 < argc) pad_path = argv[++i];
        else if (strcmp(argv[i], "--pos") == 0 && i + 1 < argc) pos_spec = argv[++i];
        else if (strcmp(argv[i], "--segment") == 0 && i + 1 < argc) seg_spec = argv[++i];
        else if (strcmp(argv[i], "--max-k") == 0 && i + 1 < argc) max_k = atoi(argv[++i]);
        else if (!rom_path && argv[i][0] != '-') rom_path = argv[i];
        else { fprintf(stderr, "unknown option '%s'\n", argv[i]); return 2; }
    }
    if (!pos_spec) { fprintf(stderr, "windows requires --pos\n"); return 2; }
    int page_addr = -1, x_addr = -1;
    if (parse_pos_spec(pos_spec, &page_addr, &x_addr) != 0) {
        fprintf(stderr, "bad --pos '%s'\n", pos_spec);
        return 2;
    }
    uint16_t seg_addrs[16];
    int seg_n = 0;
    if (seg_spec) {
        seg_n = parse_addr_list(seg_spec, seg_addrs, 16);
        if (seg_n < 0) { fprintf(stderr, "bad --segment\n"); return 2; }
    }
    if (max_k < 1) max_k = 1;
    if (max_k > 2048) max_k = 2048;

    uint8_t *ram_seq = NULL;
    size_t n_frames = 0;
    char err[256];

    if (trace_path) {
        if (gap_ramtrace_load(trace_path, &ram_seq, &n_frames, err, sizeof(err)) != 0) {
            fprintf(stderr, "trace error: %s\n", err);
            return 1;
        }
    } else if (rom_path && pad_path) {
        GapRom rom;
        if (gap_load_rom(rom_path, &rom, err, sizeof(err)) != 0) {
            fprintf(stderr, "rom error: %s\n", err);
            return 1;
        }
        GapPadMovie movie = {NULL, 0};
        if (gap_pad_load(pad_path, &movie, err, sizeof(err)) != 0) {
            fprintf(stderr, "pad error: %s\n", err);
            return 1;
        }
        n_frames = movie.count + 1;
        ram_seq = (uint8_t *)malloc(n_frames * GAP_RAM_SIZE);
        GapState st;
        if (gap_init(&rom, &st, 500000u) != GAP_OK) {
            fprintf(stderr, "init failed\n");
            free(ram_seq);
            gap_pad_free(&movie);
            return 1;
        }
        memcpy(ram_seq, st.ram, GAP_RAM_SIZE);
        for (size_t s = 0; s < movie.count; s++) {
            if (gap_step_fast(&rom, &st, movie.frames[s].p1, movie.frames[s].p2) != GAP_OK) {
                n_frames = s + 1;
                break;
            }
            memcpy(ram_seq + (s + 1) * GAP_RAM_SIZE, st.ram, GAP_RAM_SIZE);
        }
        gap_pad_free(&movie);
    } else {
        fprintf(stderr, "windows requires --trace or (ROM --step-pad)\n");
        return 2;
    }

    int32_t *pos = (int32_t *)malloc(n_frames * sizeof(int32_t));
    uint64_t *seg = (uint64_t *)malloc(n_frames * sizeof(uint64_t));
    for (size_t i = 0; i < n_frames; i++) {
        const uint8_t *r = ram_seq + i * GAP_RAM_SIZE;
        pos[i] = read_pos(r, page_addr, x_addr);
        uint64_t key = 0;
        for (int j = 0; j < seg_n; j++) key = (key << 8) | r[seg_addrs[j]];
        seg[i] = key;
    }

    int32_t *best_d = (int32_t *)malloc((size_t)(max_k + 1) * sizeof(int32_t));
    size_t *best_i = (size_t *)calloc((size_t)(max_k + 1), sizeof(size_t));
    for (int k = 1; k <= max_k; k++) best_d[k] = -1000000000;

    /* Walk contiguous segments where seg[i] is constant */
    size_t i = 0;
    while (i < n_frames) {
        size_t j = i + 1;
        while (j < n_frames && seg[j] == seg[i]) j++;
        for (size_t a = i; a < j; a++) {
            int lim = (int)(j - 1 - a);
            if (lim > max_k) lim = max_k;
            int32_t pa = pos[a];
            for (int k = 1; k <= lim; k++) {
                int32_t d = pos[a + (size_t)k] - pa;
                if (d > best_d[k]) {
                    best_d[k] = d;
                    best_i[k] = a;
                }
            }
        }
        i = j;
    }

    printf("k,max_delta,at_step,start_pos,end_pos\n");
    for (int k = 1; k <= max_k; k++) {
        if (best_d[k] > -999999999) {
            printf("%d,%d,%zu,%d,%d\n", k, best_d[k], best_i[k], pos[best_i[k]], pos[best_i[k] + (size_t)k]);
        }
    }

    free(best_d); free(best_i); free(pos); free(seg); free(ram_seq);
    return 0;
}

/* ==================== attack (beam search) ==================== */

typedef struct {
    GapState st;
    int32_t pos;
    int32_t score;
    uint64_t hash;
    uint8_t hist[256];
    uint8_t hist2[256];
    int depth;
} BeamNode;

static int cmp_beam_desc(const void *a, const void *b) {
    const BeamNode *x = (const BeamNode *)a;
    const BeamNode *y = (const BeamNode *)b;
    if (x->score != y->score) return (y->score > x->score) - (y->score < x->score);
    if (x->pos != y->pos) return (y->pos > x->pos) - (y->pos < x->pos);
    return (x->hash > y->hash) - (x->hash < y->hash);
}

typedef struct {
    const GapRom *rom;
    const BeamNode *cur;
    int cur_n;
    const uint8_t *inputs;
    int n_inputs;
    int page_addr, x_addr;
    int tie_addr;
    uint16_t same_addrs[16];
    uint8_t same_vals[16];
    int same_n;
    int32_t base_pos;
    int depth;
    /* per-thread candidate output */
    BeamNode **t_cands;
    int *t_counts;
    int *t_caps;
    int next_idx;
    pthread_mutex_t mu;
} BeamExpandCtx;

static void *beam_worker(void *arg) {
    /* arg is an index-tagged wrapper? Pass thread slot via local struct */
    return arg;
}

typedef struct {
    BeamExpandCtx *ctx;
    int tid;
} BeamThreadArg;

static void *beam_worker_run(void *arg) {
    BeamThreadArg *ta = (BeamThreadArg *)arg;
    BeamExpandCtx *ctx = ta->ctx;
    int tid = ta->tid;
    int cap = 4096;
    int cnt = 0;
    BeamNode *out = (BeamNode *)malloc((size_t)cap * sizeof(BeamNode));

    for (;;) {
        pthread_mutex_lock(&ctx->mu);
        int idx = ctx->next_idx++;
        pthread_mutex_unlock(&ctx->mu);
        if (idx >= ctx->cur_n) break;

        const BeamNode *parent = &ctx->cur[idx];
        for (int ii = 0; ii < ctx->n_inputs; ii++) {
            uint8_t p1 = ctx->inputs[ii];
            GapState ns = parent->st;
            if (gap_step_fast(ctx->rom, &ns, p1, 0) != GAP_OK) continue;

            int ok = 1;
            for (int j = 0; j < ctx->same_n; j++) {
                if (ns.ram[ctx->same_addrs[j]] != ctx->same_vals[j]) {
                    ok = 0;
                    break;
                }
            }
            if (!ok) continue;

            int32_t np = read_pos(ns.ram, ctx->page_addr, ctx->x_addr);
            int32_t delta = np - ctx->base_pos;
            /* Reject 16-bit wraparound jumps */
            if (delta < -512 || delta > 16384) continue;

            int32_t tie = (ctx->tie_addr >= 0) ? (int32_t)(int8_t)ns.ram[ctx->tie_addr] : 0;
            if (cnt == cap) {
                cap *= 2;
                out = (BeamNode *)realloc(out, (size_t)cap * sizeof(BeamNode));
            }
            BeamNode *dst = &out[cnt++];
            dst->st = ns;
            dst->pos = np;
            dst->score = delta * 256 + tie;
            dst->hash = gap_hash_bytes(ns.ram, GAP_RAM_SIZE);
            if (ctx->depth > 0) memcpy(dst->hist, parent->hist, (size_t)ctx->depth);
            dst->hist[ctx->depth] = p1;
            dst->depth = ctx->depth + 1;
        }
    }
    ctx->t_cands[tid] = out;
    ctx->t_counts[tid] = cnt;
    ctx->t_caps[tid] = cap;
    (void)beam_worker;
    return NULL;
}

static int cmd_attack(int argc, char **argv) {
    if (argc < 1) {
        fprintf(stderr, "usage: lift-gap attack ROM --step-pad FILE --samples S1,S2,... --pos PAGE:X\n"
                        "                       [--horizon K] [--beam W] [--same ADDR,...] [--tie ADDR]\n"
                        "                       [--watch ADDR,...] [--all-inputs] [--threads T] [--pad-out DIR]\n");
        return 2;
    }
    const char *rom_path = argv[0];
    const char *pad_path = NULL;
    const char *samples_spec = NULL;
    const char *pos_spec = NULL;
    const char *same_spec = NULL;
    const char *watch_spec = NULL;
    const char *pad_out_dir = NULL;
    int tie_addr = -1;
    int horizon = 32;
    int beam_w = 128;
    int all_inputs = 0;
    int threads = 8;

    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--step-pad") == 0 && i + 1 < argc) pad_path = argv[++i];
        else if (strcmp(argv[i], "--samples") == 0 && i + 1 < argc) samples_spec = argv[++i];
        else if (strcmp(argv[i], "--pos") == 0 && i + 1 < argc) pos_spec = argv[++i];
        else if (strcmp(argv[i], "--same") == 0 && i + 1 < argc) same_spec = argv[++i];
        else if (strcmp(argv[i], "--watch") == 0 && i + 1 < argc) watch_spec = argv[++i];
        else if (strcmp(argv[i], "--pad-out") == 0 && i + 1 < argc) pad_out_dir = argv[++i];
        else if (strcmp(argv[i], "--tie") == 0 && i + 1 < argc) {
            uint16_t t;
            if (parse_hex_u16(argv[++i], &t) != 0 || t >= GAP_RAM_SIZE) return 2;
            tie_addr = (int)t;
        } else if (strcmp(argv[i], "--horizon") == 0 && i + 1 < argc) horizon = atoi(argv[++i]);
        else if (strcmp(argv[i], "--beam") == 0 && i + 1 < argc) beam_w = atoi(argv[++i]);
        else if (strcmp(argv[i], "--all-inputs") == 0) all_inputs = 1;
        else if (strcmp(argv[i], "--threads") == 0 && i + 1 < argc) threads = atoi(argv[++i]);
        else { fprintf(stderr, "unknown option '%s'\n", argv[i]); return 2; }
    }
    if (!pad_path || !samples_spec || !pos_spec) {
        fprintf(stderr, "attack requires --step-pad, --samples, --pos\n");
        return 2;
    }
    if (horizon < 1) horizon = 1;
    if (horizon > 256) horizon = 256;
    if (beam_w < 1) beam_w = 1;
    if (threads < 1) threads = 1;
    if (threads > 16) threads = 16;

    int page_addr = -1, x_addr = -1;
    if (parse_pos_spec(pos_spec, &page_addr, &x_addr) != 0) return 2;
    uint16_t same_addrs[16];
    int same_n = same_spec ? parse_addr_list(same_spec, same_addrs, 16) : 0;
    uint16_t watch_addrs[32];
    int watch_n = watch_spec ? parse_addr_list(watch_spec, watch_addrs, 32) : 0;

    /* Parse sample step indices (decimal comma-separated) */
    size_t samples[256];
    int n_samples = 0;
    {
        const char *p = samples_spec;
        while (*p && n_samples < 256) {
            char *end = NULL;
            unsigned long v = strtoul(p, &end, 10);
            if (!end || end == p) return 2;
            samples[n_samples++] = (size_t)v;
            p = end;
            if (*p == ',') p++;
            else if (*p != '\0') return 2;
        }
    }

    char err[256];
    GapRom rom;
    if (gap_load_rom(rom_path, &rom, err, sizeof(err)) != 0) {
        fprintf(stderr, "rom error: %s\n", err);
        return 1;
    }
    GapPadMovie movie = {NULL, 0};
    if (gap_pad_load(pad_path, &movie, err, sizeof(err)) != 0) {
        fprintf(stderr, "pad error: %s\n", err);
        return 1;
    }

    /* Build input list: either all 256, or all 64 combos of R,L,D,U,B,A (no Start/Select) + Start */
    uint8_t inputs[256];
    int n_inputs = 0;
    if (all_inputs) {
        for (int i = 0; i < 256; i++) inputs[n_inputs++] = (uint8_t)i;
    } else {
        /* All 64 combos of R(80),L(40),D(20),U(10),B(02),A(01) = 64 inputs (includes L+R, U+D!) */
        for (int r = 0; r < 2; r++)
        for (int l = 0; l < 2; l++)
        for (int d = 0; d < 2; d++)
        for (int u = 0; u < 2; u++)
        for (int b = 0; b < 2; b++)
        for (int a = 0; a < 2; a++) {
            inputs[n_inputs++] = (uint8_t)((r<<7)|(l<<6)|(d<<5)|(u<<4)|(b<<1)|a);
        }
    }

    /* Replay trace once to snapshot all requested sample states */
    size_t max_sample = 0;
    for (int i = 0; i < n_samples; i++) {
        if (samples[i] > max_sample) max_sample = samples[i];
    }
    GapState *snaps = (GapState *)malloc((size_t)n_samples * sizeof(GapState));
    uint8_t *snap_ok = (uint8_t *)calloc((size_t)n_samples, 1);

    GapState st;
    if (gap_init(&rom, &st, 500000u) != GAP_OK) {
        fprintf(stderr, "init failed\n");
        free(snaps); free(snap_ok); gap_pad_free(&movie);
        return 1;
    }
    for (size_t s = 0; s <= max_sample && s <= movie.count; s++) {
        for (int i = 0; i < n_samples; i++) {
            if (samples[i] == s) { snaps[i] = st; snap_ok[i] = 1; }
        }
        if (s < movie.count) {
            if (gap_step_fast(&rom, &st, movie.frames[s].p1, movie.frames[s].p2) != GAP_OK) break;
        }
    }

    printf("sample_step,start_pos,horizon,best_delta,max_1step,best_end_pos,write_pcs\n");

    for (int si = 0; si < n_samples; si++) {
        if (!snap_ok[si]) continue;
        BeamNode *cur = (BeamNode *)calloc((size_t)beam_w, sizeof(BeamNode));
        cur[0].st = snaps[si];
        cur[0].pos = read_pos(snaps[si].ram, page_addr, x_addr);
        cur[0].score = 0;
        cur[0].hash = gap_hash_bytes(snaps[si].ram, GAP_RAM_SIZE);
        cur[0].depth = 0;
        int cur_n = 1;
        int32_t base_pos = cur[0].pos;

        uint8_t same_vals[16];
        for (int j = 0; j < same_n; j++) same_vals[j] = snaps[si].ram[same_addrs[j]];

        BeamNode best_overall = cur[0];
        int32_t best_overall_delta = 0;

        for (int d = 0; d < horizon && cur_n > 0; d++) {
            BeamExpandCtx ctx;
            memset(&ctx, 0, sizeof(ctx));
            ctx.rom = &rom;
            ctx.cur = cur;
            ctx.cur_n = cur_n;
            ctx.inputs = inputs;
            ctx.n_inputs = n_inputs;
            ctx.page_addr = page_addr;
            ctx.x_addr = x_addr;
            ctx.tie_addr = tie_addr;
            memcpy(ctx.same_addrs, same_addrs, sizeof(same_addrs));
            memcpy(ctx.same_vals, same_vals, sizeof(same_vals));
            ctx.same_n = same_n;
            ctx.base_pos = base_pos;
            ctx.depth = d;
            BeamNode *t_cands[16] = {0};
            int t_counts[16] = {0};
            int t_caps[16] = {0};
            ctx.t_cands = t_cands;
            ctx.t_counts = t_counts;
            ctx.t_caps = t_caps;
            pthread_mutex_init(&ctx.mu, NULL);

            pthread_t th[16];
            BeamThreadArg ta[16];
            int nt = threads < cur_n ? threads : cur_n;
            for (int t = 0; t < nt; t++) {
                ta[t].ctx = &ctx;
                ta[t].tid = t;
                pthread_create(&th[t], NULL, beam_worker_run, &ta[t]);
            }
            for (int t = 0; t < nt; t++) pthread_join(th[t], NULL);
            pthread_mutex_destroy(&ctx.mu);

            size_t total = 0;
            for (int t = 0; t < nt; t++) total += (size_t)t_counts[t];
            if (total == 0) {
                for (int t = 0; t < nt; t++) free(t_cands[t]);
                cur_n = 0;
                break;
            }

            BeamNode *all = (BeamNode *)malloc(total * sizeof(BeamNode));
            size_t off = 0;
            for (int t = 0; t < nt; t++) {
                if (t_counts[t] > 0) {
                    memcpy(all + off, t_cands[t], (size_t)t_counts[t] * sizeof(BeamNode));
                    off += (size_t)t_counts[t];
                }
                free(t_cands[t]);
            }
            qsort(all, total, sizeof(BeamNode), cmp_beam_desc);

            /* Deduplicate by hash and keep top beam_w */
            int next_n = 0;
            for (size_t i = 0; i < total && next_n < beam_w; i++) {
                int dup = 0;
                for (int j = 0; j < next_n; j++) {
                    if (cur[j].hash == all[i].hash &&
                        memcmp(cur[j].st.ram, all[i].st.ram, GAP_RAM_SIZE) == 0) {
                        dup = 1;
                        break;
                    }
                }
                if (!dup) cur[next_n++] = all[i];
            }
            free(all);
            cur_n = next_n;
            if (cur_n > 0) {
                int32_t dd = cur[0].pos - base_pos;
                if (dd >= best_overall_delta) {
                    best_overall_delta = dd;
                    best_overall = cur[0];
                }
            }
        }

        /* Replay best_overall with write-PC tracing to report max 1-step and PCs */
        GapState r = snaps[si];
        int32_t prev_p = base_pos;
        int32_t max_1step = -999999;
        GapWatch w;
        memset(&w, 0, sizeof(w));
        for (int j = 0; j < watch_n; j++) gap_watch_add(&w, watch_addrs[j]);
        w.cap = 4096;
        w.events = (GapWriteEvent *)malloc(w.cap * sizeof(GapWriteEvent));
        uint16_t pcs[256];
        int n_pcs = 0;

        for (int d = 0; d < best_overall.depth; d++) {
            gap_watch_clear(&w);
            gap_step(&rom, &r, best_overall.hist[d], 0, watch_n > 0 ? &w : NULL, 500000u);
            int32_t np = read_pos(r.ram, page_addr, x_addr);
            if (np - prev_p > max_1step) max_1step = np - prev_p;
            prev_p = np;
            for (size_t k = 0; k < w.count; k++) {
                uint16_t pc = w.events[k].pc;
                int seen = 0;
                for (int u = 0; u < n_pcs; u++) if (pcs[u] == pc) { seen = 1; break; }
                if (!seen && n_pcs < 256) pcs[n_pcs++] = pc;
            }
        }
        free(w.events);

        printf("%zu,%d,%d,%d,%d,%d,", samples[si], base_pos, best_overall.depth,
               best_overall.pos - base_pos, max_1step, best_overall.pos);
        for (int u = 0; u < n_pcs; u++) {
            if (u > 0) printf(";");
            printf("%04X", pcs[u]);
        }
        printf("\n");
        fflush(stdout);

        if (pad_out_dir) {
            char fpath[512];
            snprintf(fpath, sizeof(fpath), "%s/attack_s%zu_k%d_d%d.step.pad",
                     pad_out_dir, samples[si], best_overall.depth, best_overall.pos - base_pos);
            FILE *pf = fopen(fpath, "w");
            if (pf) {
                fprintf(pf, "# attack from step %zu (horizon=%d delta=%d)\n",
                        samples[si], best_overall.depth, best_overall.pos - base_pos);
                for (size_t s = 0; s < samples[si]; s++) {
                    char s1[9], s2[9];
                    gap_pad_format(movie.frames[s].p1, s1);
                    gap_pad_format(movie.frames[s].p2, s2);
                    fprintf(pf, "%s|%s\n", s1, s2);
                }
                for (int d = 0; d < best_overall.depth; d++) {
                    char s1[9];
                    gap_pad_format(best_overall.hist[d], s1);
                    fprintf(pf, "%s|........\n", s1);
                }
                fclose(pf);
            }
        }
        free(cur);
    }

    free(snaps); free(snap_ok);
    gap_pad_free(&movie);
    return 0;
}

/* ==================== title-sweep ==================== */

static int cmd_title_sweep(int argc, char **argv) {
    if (argc < 1) {
        fprintf(stderr, "usage: lift-gap title-sweep ROM --max-wait N [--start-btn HEX]\n"
                        "                            [--after M] [--inspect ADDR,...]\n"
                        "                            [--pre-btn HEX] [--p2-start]\n");
        return 2;
    }
    const char *rom_path = argv[0];
    int max_wait = 100;
    uint8_t start_btn = 0x08u; /* Start */
    uint8_t pre_btn = 0x00u;
    int after_steps = 1;
    int p2_start = 0;
    const char *inspect_spec = NULL;

    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--max-wait") == 0 && i + 1 < argc) max_wait = atoi(argv[++i]);
        else if (strcmp(argv[i], "--start-btn") == 0 && i + 1 < argc) start_btn = (uint8_t)strtoul(argv[++i], NULL, 16);
        else if (strcmp(argv[i], "--pre-btn") == 0 && i + 1 < argc) pre_btn = (uint8_t)strtoul(argv[++i], NULL, 16);
        else if (strcmp(argv[i], "--after") == 0 && i + 1 < argc) after_steps = atoi(argv[++i]);
        else if (strcmp(argv[i], "--p2-start") == 0) p2_start = 1;
        else if (strcmp(argv[i], "--inspect") == 0 && i + 1 < argc) inspect_spec = argv[++i];
        else { fprintf(stderr, "unknown option '%s'\n", argv[i]); return 2; }
    }

    uint16_t insp[32];
    int insp_n = inspect_spec ? parse_addr_list(inspect_spec, insp, 32) : 0;

    char err[256];
    GapRom rom;
    if (gap_load_rom(rom_path, &rom, err, sizeof(err)) != 0) {
        fprintf(stderr, "rom error: %s\n", err);
        return 1;
    }

    GapState base;
    if (gap_init(&rom, &base, 500000u) != GAP_OK) {
        fprintf(stderr, "init failed\n");
        return 1;
    }

    uint8_t ref_ram[GAP_RAM_SIZE];
    uint8_t varied[GAP_RAM_SIZE];
    memset(varied, 0, sizeof(varied));
    int has_ref = 0;

    GapState cur = base;
    for (int w = 0; w <= max_wait; w++) {
        GapState branch = cur;
        uint8_t p1 = p2_start ? 0 : start_btn;
        uint8_t p2 = p2_start ? start_btn : 0;
        if (gap_step_fast(&rom, &branch, p1, p2) != GAP_OK) break;
        for (int a = 1; a < after_steps; a++) {
            if (gap_step_fast(&rom, &branch, 0, 0) != GAP_OK) break;
        }
        if (!has_ref) {
            memcpy(ref_ram, branch.ram, GAP_RAM_SIZE);
            has_ref = 1;
        } else {
            for (int r = 0; r < GAP_RAM_SIZE; r++) {
                if (branch.ram[r] != ref_ram[r]) varied[r] = 1;
            }
        }
        if (insp_n > 0) {
            printf("wait=%d", w);
            for (int j = 0; j < insp_n; j++) {
                printf(" %04X=%02X", insp[j], branch.ram[insp[j]]);
            }
            printf("\n");
        }
        if (w < max_wait) {
            if (gap_step_fast(&rom, &cur, pre_btn, 0) != GAP_OK) break;
        }
    }

    int nv = 0;
    for (int r = 0; r < GAP_RAM_SIZE; r++) if (varied[r]) nv++;
    printf("varied_count=%d varied_addrs=", nv);
    int first = 1;
    for (int r = 0; r < GAP_RAM_SIZE; r++) {
        if (varied[r]) {
            if (!first) printf(",");
            printf("%04X", r);
            first = 0;
        }
    }
    printf("\n");
    return 0;
}

/* ==================== input-diff ==================== */

static int cmd_input_diff(int argc, char **argv) {
    if (argc < 1) {
        fprintf(stderr, "usage: lift-gap input-diff ROM --step-pad FILE --steps S1,S2,...\n");
        return 2;
    }
    const char *rom_path = argv[0];
    const char *pad_path = NULL;
    const char *steps_spec = NULL;
    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--step-pad") == 0 && i + 1 < argc) pad_path = argv[++i];
        else if (strcmp(argv[i], "--steps") == 0 && i + 1 < argc) steps_spec = argv[++i];
        else { fprintf(stderr, "unknown option '%s'\n", argv[i]); return 2; }
    }
    if (!pad_path || !steps_spec) return 2;

    size_t targets[64];
    int nt = 0;
    const char *p = steps_spec;
    while (*p && nt < 64) {
        char *end = NULL;
        targets[nt++] = (size_t)strtoul(p, &end, 10);
        p = end;
        if (*p == ',') p++;
        else if (*p != '\0') return 2;
    }
    size_t max_t = 0;
    for (int i = 0; i < nt; i++) if (targets[i] > max_t) max_t = targets[i];

    char err[256];
    GapRom rom;
    if (gap_load_rom(rom_path, &rom, err, sizeof(err)) != 0) return 1;
    GapPadMovie movie = {NULL, 0};
    if (gap_pad_load(pad_path, &movie, err, sizeof(err)) != 0) return 1;

    GapState st;
    if (gap_init(&rom, &st, 500000u) != GAP_OK) return 1;

    for (size_t s = 0; s <= max_t && s < movie.count; s++) {
        for (int ti = 0; ti < nt; ti++) {
            if (targets[ti] != s) continue;
            uint8_t d1[GAP_RAM_SIZE] = {0}, d2[GAP_RAM_SIZE] = {0};
            GapState ref1 = st, ref2 = st;
            gap_step_fast(&rom, &ref1, 0, movie.frames[s].p2);
            gap_step_fast(&rom, &ref2, movie.frames[s].p1, 0);
            for (int v = 1; v < 256; v++) {
                GapState ns1 = st, ns2 = st;
                gap_step_fast(&rom, &ns1, (uint8_t)v, movie.frames[s].p2);
                gap_step_fast(&rom, &ns2, movie.frames[s].p1, (uint8_t)v);
                for (int r = 0; r < GAP_RAM_SIZE; r++) {
                    if (ns1.ram[r] != ref1.ram[r]) d1[r] = 1;
                    if (ns2.ram[r] != ref2.ram[r]) d2[r] = 1;
                }
            }
            printf("step=%zu p1_diff=", s);
            int f = 1;
            for (int r = 0; r < GAP_RAM_SIZE; r++) if (d1[r]) { if (!f) printf(","); printf("%04X", r); f = 0; }
            printf(" | p2_diff=");
            f = 1;
            for (int r = 0; r < GAP_RAM_SIZE; r++) if (d2[r]) { if (!f) printf(","); printf("%04X", r); f = 0; }
            printf("\n");
        }
        if (gap_step_fast(&rom, &st, movie.frames[s].p1, movie.frames[s].p2) != GAP_OK) break;
    }
    gap_pad_free(&movie);
    return 0;
}

int main(int argc, char **argv) {
    if (argc < 2) {
        fprintf(stderr, "usage: lift-gap <verify|decisions|input-diff|writes|windows|attack|title-sweep|phi-eval|phi-check|members|abs-close> ...\n");
        return 2;
    }
    if (strcmp(argv[1], "verify") == 0) return cmd_verify(argc - 2, argv + 2);
    if (strcmp(argv[1], "decisions") == 0) return cmd_decisions(argc - 2, argv + 2);
    if (strcmp(argv[1], "input-diff") == 0) return cmd_input_diff(argc - 2, argv + 2);
    if (strcmp(argv[1], "writes") == 0) return cmd_writes(argc - 2, argv + 2);
    if (strcmp(argv[1], "windows") == 0) return cmd_windows(argc - 2, argv + 2);
    if (strcmp(argv[1], "attack") == 0) return cmd_attack(argc - 2, argv + 2);
    if (strcmp(argv[1], "title-sweep") == 0) return cmd_title_sweep(argc - 2, argv + 2);
    if (strcmp(argv[1], "phi-eval") == 0) return cmd_phi_eval(argc - 2, argv + 2);
    if (strcmp(argv[1], "phi-check") == 0) return cmd_phi_check(argc - 2, argv + 2);
    if (strcmp(argv[1], "members") == 0) return cmd_members(argc - 2, argv + 2);
    if (strcmp(argv[1], "abs-close") == 0) return cmd_abs_close(argc - 2, argv + 2);
    fprintf(stderr, "unknown subcommand '%s'\n", argv[1]);
    return 2;
}
