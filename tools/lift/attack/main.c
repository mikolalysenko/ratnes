/*
 * main.c — Generic attack, detector, beam-search, and fuzzing driver for lifted machine L.
 *
 * Reuses tools/lift/exact (liblift / lift.c + pad.c) and tools/lift/gap (lifted.c)
 * without duplicating the interpreter. Takes all watched RAM addresses, seen-value sets,
 * bounds, speed limits, goals, and search objectives via CLI flags.
 */

#include "detectors.h"
#include "lift.h"
#include "lifted.h"
#include "novel_driver.h"
#include "pad.h"

#include <errno.h>
#include <pthread.h>
#include <stdatomic.h>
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

static uint64_t xorshift64(uint64_t *s) {
    uint64_t x = *s;
    if (x == 0) x = 0x9E3779B97F4A7C15ULL;
    x ^= x << 13;
    x ^= x >> 7;
    x ^= x << 17;
    *s = x;
    return x;
}

static int parse_hex16_cli(const char *s, uint16_t *out) {
    if (!s || !*s) return -1;
    if (s[0] == '$') s++;
    else if (s[0] == '0' && (s[1] == 'x' || s[1] == 'X')) s += 2;
    char *end = NULL;
    unsigned long v = strtoul(s, &end, 16);
    if (!end || *end != '\0' || v > 0xFFFFul) return -1;
    *out = (uint16_t)v;
    return 0;
}

static int parse_hex8_cli(const char *s, uint8_t *out) {
    uint16_t v = 0;
    if (parse_hex16_cli(s, &v) != 0 || v > 0xFFu) return -1;
    *out = (uint8_t)v;
    return 0;
}

static void mkdir_p(const char *dir) {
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

static const char *basename_simple(const char *p) {
    const char *s = strrchr(p, '/');
    return s ? s + 1 : p;
}

/* Parse common detector flags; returns number of extra args consumed, or -1 on error, -2 if unknown. */
static int parse_detector_opt(int argc, char **argv, int i, DetectorConfig *det) {
    char err[256];
    if (strcmp(argv[i], "--sp-min") == 0 && i + 1 < argc) {
        if (parse_hex8_cli(argv[i + 1], &det->sp_min) != 0) {
            fprintf(stderr, "bad --sp-min '%s'\n", argv[i + 1]);
            return -1;
        }
        det->check_sp = 1;
        return 1;
    }
    if (strcmp(argv[i], "--sp-max") == 0 && i + 1 < argc) {
        if (parse_hex8_cli(argv[i + 1], &det->sp_max) != 0) {
            fprintf(stderr, "bad --sp-max '%s'\n", argv[i + 1]);
            return -1;
        }
        det->check_sp = 1;
        return 1;
    }
    if (strcmp(argv[i], "--exact-sp") == 0) {
        det->exact_sp = 1;
        det->check_sp = 1;
        return 0;
    }
    if (strcmp(argv[i], "--watch-seen") == 0 && i + 1 < argc) {
        if (det_add_seen_spec(det, argv[i + 1], err, sizeof(err)) != 0) {
            fprintf(stderr, "%s\n", err);
            return -1;
        }
        return 1;
    }
    if (strcmp(argv[i], "--seen-file") == 0 && i + 1 < argc) {
        if (det_load_seen_file(det, argv[i + 1], err, sizeof(err)) != 0) {
            fprintf(stderr, "%s\n", err);
            return -1;
        }
        return 1;
    }
    if (strcmp(argv[i], "--watch-max") == 0 && i + 1 < argc) {
        if (det_add_bound_spec(det, argv[i + 1], 0, err, sizeof(err)) != 0) {
            fprintf(stderr, "%s\n", err);
            return -1;
        }
        return 1;
    }
    if (strcmp(argv[i], "--watch-min") == 0 && i + 1 < argc) {
        if (det_add_bound_spec(det, argv[i + 1], 1, err, sizeof(err)) != 0) {
            fprintf(stderr, "%s\n", err);
            return -1;
        }
        return 1;
    }
    if (strcmp(argv[i], "--watch-all-nz") == 0 && i + 1 < argc) {
        if (det_add_allnz_spec(det, argv[i + 1], err, sizeof(err)) != 0) {
            fprintf(stderr, "%s\n", err);
            return -1;
        }
        return 1;
    }
    if (strcmp(argv[i], "--watch-pos") == 0 && i + 1 < argc) {
        if (det_add_pos_spec(det, argv[i + 1], err, sizeof(err)) != 0) {
            fprintf(stderr, "%s\n", err);
            return -1;
        }
        return 1;
    }
    if (strcmp(argv[i], "--goal") == 0 && i + 1 < argc) {
        if (det_add_goal_spec(det, argv[i + 1], err, sizeof(err)) != 0) {
            fprintf(stderr, "%s\n", err);
            return -1;
        }
        return 1;
    }
    if (strcmp(argv[i], "--watch-change") == 0 && i + 1 < argc) {
        if (det_add_change_spec(det, argv[i + 1], err, sizeof(err)) != 0) {
            fprintf(stderr, "%s\n", err);
            return -1;
        }
        return 1;
    }
    if (strcmp(argv[i], "--extra-watch") == 0 && i + 1 < argc) {
        char copy[512];
        snprintf(copy, sizeof(copy), "%s", argv[i + 1]);
        char *p = copy;
        while (*p) {
            char *c = strchr(p, ',');
            if (c) *c = '\0';
            uint16_t a = 0;
            if (parse_hex16_cli(p, &a) != 0) {
                fprintf(stderr, "bad --extra-watch addr '%s'\n", p);
                return -1;
            }
            if (det->num_extra_watch < 32) {
                det->extra_watch[det->num_extra_watch++] = (uint16_t)(a & 0x7FFu);
            }
            if (!c) break;
            p = c + 1;
        }
        return 1;
    }
    return -2;
}

static int load_both_roms(const char *path, LiftRom *lrom, GapRom *grom) {
    char err[256];
    if (lift_load_rom(path, lrom, err, sizeof(err)) != 0) {
        fprintf(stderr, "lift_load_rom: %s\n", err);
        return -1;
    }
    if (gap_load_rom(path, grom, err, sizeof(err)) != 0) {
        fprintf(stderr, "gap_load_rom: %s\n", err);
        return -1;
    }
    return 0;
}

/* ============================================================================
 * SUBCOMMAND 1: baseline
 * ============================================================================ */

static int cmd_baseline(int argc, char **argv) {
    if (argc < 2) {
        fprintf(stderr, "usage: lift-attack baseline ROM [--collect ADDR,...] [--write-seen FILE]\n"
                        "       [--max-of ADDR,...] [--all-nz ADDR:LEN] [--max-events N] [DET_OPTS] PAD1 ...\n");
        return 2;
    }
    const char *rom_path = argv[1];
    uint16_t collect_addrs[64];
    int num_collect = 0;
    uint64_t collected[64][4];
    memset(collected, 0, sizeof(collected));

    uint16_t max_addrs[32];
    int num_max = 0;
    uint8_t max_vals[32];
    int max_run[32];
    size_t max_step[32];
    memset(max_vals, 0, sizeof(max_vals));

    const char *write_seen = NULL;
    int max_events = 50;
    DetectorConfig det;
    det_config_init(&det);

    const char *pads[256];
    int num_pads = 0;

    for (int i = 2; i < argc; i++) {
        int rc = parse_detector_opt(argc, argv, i, &det);
        if (rc == -1) return 2;
        if (rc >= 0) { i += rc; continue; }

        if (strcmp(argv[i], "--collect") == 0 && i + 1 < argc) {
            char copy[512];
            snprintf(copy, sizeof(copy), "%s", argv[++i]);
            char *p = copy;
            while (*p) {
                char *c = strchr(p, ',');
                if (c) *c = '\0';
                uint16_t a = 0;
                if (parse_hex16_cli(p, &a) != 0) { fprintf(stderr, "bad addr '%s'\n", p); return 2; }
                if (num_collect < 64) collect_addrs[num_collect++] = (uint16_t)(a & 0x7FFu);
                if (!c) break;
                p = c + 1;
            }
        } else if (strcmp(argv[i], "--max-of") == 0 && i + 1 < argc) {
            char copy[512];
            snprintf(copy, sizeof(copy), "%s", argv[++i]);
            char *p = copy;
            while (*p) {
                char *c = strchr(p, ',');
                if (c) *c = '\0';
                uint16_t a = 0;
                if (parse_hex16_cli(p, &a) != 0) { fprintf(stderr, "bad addr '%s'\n", p); return 2; }
                if (num_max < 32) {
                    max_run[num_max] = -1;
                    max_step[num_max] = 0;
                    max_addrs[num_max++] = (uint16_t)(a & 0x7FFu);
                }
                if (!c) break;
                p = c + 1;
            }
        } else if (strcmp(argv[i], "--write-seen") == 0 && i + 1 < argc) {
            write_seen = argv[++i];
        } else if (strcmp(argv[i], "--max-events") == 0 && i + 1 < argc) {
            max_events = atoi(argv[++i]);
        } else if (argv[i][0] == '-') {
            fprintf(stderr, "unknown option '%s'\n", argv[i]);
            return 2;
        } else {
            if (num_pads < 256) pads[num_pads++] = argv[i];
        }
    }

    if (num_pads == 0) {
        fprintf(stderr, "baseline: need at least one .step.pad file\n");
        return 2;
    }

    LiftRom lrom;
    GapRom grom;
    if (load_both_roms(rom_path, &lrom, &grom) != 0) return 1;

    uint8_t global_min_sp = 0xFFu, global_max_sp = 0x00u;
    uint64_t total_steps = 0;
    int events_printed = 0;
    uint8_t stack_written[256];
    memset(stack_written, 0, sizeof(stack_written));
    SafetyCounts scounts;
    memset(&scounts, 0, sizeof(scounts));

    LiftConfig lcfg = lift_default_config();

    for (int r = 0; r < num_pads; r++) {
        PadMovie mv;
        char err[256];
        if (pad_load(pads[r], &mv, err, sizeof(err)) != 0) {
            fprintf(stderr, "pad_load: %s\n", err);
            return 1;
        }
        LiftState st;
        SafetyResult sres0;
        LiftError e = safety_init(&lrom, &lcfg, &st, &sres0);
        det_safety_counts_add(&scounts, sres0.violations);
        if (e != LIFT_OK) {
            fprintf(stderr, "lift_init failed on %s: %s\n", pads[r], lift_error_name(e));
            pad_free(&mv);
            return 1;
        }
        if (sres0.min_sp < global_min_sp) global_min_sp = sres0.min_sp;
        if (sres0.max_sp > global_max_sp) global_max_sp = sres0.max_sp;
        for (int k = 0; k < num_collect; k++) {
            uint8_t v = st.ram[collect_addrs[k]];
            collected[k][v >> 6] |= (1ULL << (v & 63u));
        }

        for (size_t s = 0; s < mv.count; s++) {
            LiftState prev = st;
            SafetyResult sres;
            e = safety_step(&lrom, &st, mv.frames[s].pad1, mv.frames[s].pad2,
                            det.sp_min, det.sp_max, &sres);
            total_steps++;
            det_safety_counts_add(&scounts, sres.violations);
            if (sres.min_sp < global_min_sp) global_min_sp = sres.min_sp;
            if (sres.max_sp > global_max_sp) global_max_sp = sres.max_sp;
            for (int a = 0; a < 256; a++) {
                if (st.ram[0x100 + a] != 0) stack_written[a] = 1;
            }

            for (int k = 0; k < num_collect; k++) {
                uint8_t v = st.ram[collect_addrs[k]];
                collected[k][v >> 6] |= (1ULL << (v & 63u));
            }
            for (int k = 0; k < num_max; k++) {
                uint8_t v = st.ram[max_addrs[k]];
                if (v > max_vals[k] || max_run[k] < 0) {
                    max_vals[k] = v;
                    max_run[k] = r;
                    max_step[k] = s;
                }
            }

            DetectorHit hit;
            if (det_check_step(&lrom, &det, &prev, &st, mv.frames[s].pad1, mv.frames[s].pad2,
                               e, NULL, &sres, &hit)) {
                if (events_printed < max_events) {
                    det_attribute_hit(&lrom, &grom, &det, &prev,
                                      mv.frames[s].pad1, mv.frames[s].pad2, &hit);
                    char wbuf[512];
                    det_format_writes(&hit, wbuf, sizeof(wbuf));
                    printf("HIT run=%s step=%zu kind=%s addr=$%04X old=%02X new=%02X delta=%d writes=[%s]\n",
                           basename_simple(pads[r]), s, det_kind_name(hit.kind),
                           hit.addr, hit.old_val, hit.new_val, hit.delta, wbuf);
                    events_printed++;
                }
            }
            if (e != LIFT_OK) break;
        }
        pad_free(&mv);
    }

    printf("baseline: runs=%d total_steps=%llu global_sp=[$%02X,$%02X]\n",
           num_pads, (unsigned long long)total_steps, global_min_sp, global_max_sp);
    char sbuf[512];
    det_safety_counts_format(&scounts, sbuf, sizeof(sbuf));
    printf("safety_counts: %s\n", sbuf);

    /* Print zero-preserved stack region */
    int first_z = -1, last_z = -1;
    printf("stack_nonzero_ranges:");
    int in_nz = 0, st_nz = 0;
    for (int a = 0; a <= 256; a++) {
        int nz = (a < 256) ? stack_written[a] : 0;
        if (nz && !in_nz) { in_nz = 1; st_nz = a; }
        else if (!nz && in_nz) {
            in_nz = 0;
            printf(" $%04X-$%04X", 0x100 + st_nz, 0x100 + a - 1);
            if (first_z < 0) first_z = a;
            last_z = st_nz;
        }
    }
    (void)first_z; (void)last_z;
    printf("\n");

    for (int k = 0; k < num_max; k++) {
        printf("max $%04X = $%02X (%u) at run=%s step=%zu\n",
               max_addrs[k], max_vals[k], max_vals[k],
               max_run[k] >= 0 ? basename_simple(pads[max_run[k]]) : "init",
               max_step[k]);
    }

    FILE *sf = NULL;
    if (write_seen) {
        sf = fopen(write_seen, "w");
        if (!sf) {
            fprintf(stderr, "cannot open '%s' for writing\n", write_seen);
            return 1;
        }
    }
    for (int k = 0; k < num_collect; k++) {
        printf("seen $%04X:", collect_addrs[k]);
        if (sf) fprintf(sf, "%04X:", collect_addrs[k]);
        int first = 1;
        for (int v = 0; v < 256; v++) {
            if (collected[k][v >> 6] & (1ULL << (v & 63u))) {
                printf("%s%02X", first ? " " : ",", v);
                if (sf) fprintf(sf, "%s%02X", first ? "" : ",", v);
                first = 0;
            }
        }
        printf("\n");
        if (sf) fprintf(sf, "\n");
    }
    if (sf) fclose(sf);
    return 0;
}

/* ============================================================================
 * SUBCOMMAND 2: fuzz (multi-threaded)
 * ============================================================================ */

typedef enum {
    FUZZ_UNIFORM = 0,
    FUZZ_HOLD = 1,
    FUZZ_MUTATE = 2,
    FUZZ_ADVERSARIAL = 3
} FuzzMode;

typedef struct {
    LiftState st;
    int movie_idx;
    size_t step_idx; /* number of prefix frames to reach `st` */
} FuzzSeed;

#define MAX_DEDUP_SIGS 8192

typedef struct {
    const LiftRom *lrom;
    const GapRom *grom;
    const DetectorConfig *det;
    const PadMovie *movies;
    const char *const *movie_names;
    int num_movies;
    const FuzzSeed *seeds;
    size_t num_seeds;

    FuzzMode mode;
    int horizon;
    double p2_prob;
    uint64_t steps_budget;
    double seconds_budget;
    double start_time;
    const char *out_dir;
    int max_witnesses;
    uint64_t base_seed;
    int stop_on_goal;

    atomic_uint_fast64_t total_steps;
    atomic_uint_fast64_t total_episodes;
    atomic_int stop_flag;

    pthread_mutex_t hit_mu;
    uint64_t seen_sigs[MAX_DEDUP_SIGS];
    int num_seen_sigs;
    uint64_t fast_sigs[MAX_DEDUP_SIGS];
    uint16_t fast_counts[MAX_DEDUP_SIGS];
    int num_fast_sigs;
    uint64_t total_hits;
    int witnesses_saved;
    SafetyCounts scounts;
    FILE *hits_fp;
} FuzzCtx;

static uint64_t fast_hit_key(const DetectorHit *hit) {
    uint64_t h = 14695981039346656037ULL;
    h ^= (uint64_t)hit->kind;      h *= 1099511628211ULL;
    h ^= (uint64_t)hit->rule_idx;  h *= 1099511628211ULL;
    h ^= (uint64_t)hit->addr;      h *= 1099511628211ULL;
    h ^= (uint64_t)hit->addr2;     h *= 1099511628211ULL;
    h ^= (uint64_t)hit->old_val;   h *= 1099511628211ULL;
    h ^= (uint64_t)hit->new_val;   h *= 1099511628211ULL;
    h ^= (uint64_t)(uint32_t)hit->delta; h *= 1099511628211ULL;
    return h;
}

static void record_fuzz_hit(FuzzCtx *ctx, const FuzzSeed *seed,
                            const LiftState *before, size_t ep_step,
                            const uint8_t *ep_p1, const uint8_t *ep_p2,
                            DetectorHit *hit) {
    int is_safety = (hit->safety.violations != 0 || hit->kind == DET_GOAL ||
                     hit->kind == DET_PC_LEFT_ROM || hit->kind == DET_UNOFFICIAL_OP ||
                     hit->kind == DET_SP_RANGE || hit->kind == DET_NMI_SIDE_COND ||
                     hit->kind == DET_I_FLAG_CLEAR || hit->kind == DET_BRK_EXEC ||
                     hit->kind == DET_RMW_4016 || hit->kind == DET_DMC_START ||
                     hit->kind == DET_NMI_NEST || hit->kind == DET_NMI_NO_2002);
    if (!is_safety) {
        uint64_t fk = fast_hit_key(hit);
        pthread_mutex_lock(&ctx->hit_mu);
        ctx->total_hits++;
        int found = -1;
        for (int i = 0; i < ctx->num_fast_sigs; i++) {
            if (ctx->fast_sigs[i] == fk) { found = i; break; }
        }
        if (found >= 0 && ctx->fast_counts[found] >= 8u) {
            pthread_mutex_unlock(&ctx->hit_mu);
            return;
        }
        if (found >= 0) {
            ctx->fast_counts[found]++;
        } else if (ctx->num_fast_sigs < MAX_DEDUP_SIGS) {
            ctx->fast_sigs[ctx->num_fast_sigs] = fk;
            ctx->fast_counts[ctx->num_fast_sigs] = 1u;
            ctx->num_fast_sigs++;
        }
        pthread_mutex_unlock(&ctx->hit_mu);
    }

    det_attribute_hit(ctx->lrom, ctx->grom, ctx->det, before,
                      ep_p1[ep_step], ep_p2[ep_step], hit);
    uint64_t sig = det_hit_signature(hit);

    pthread_mutex_lock(&ctx->hit_mu);
    if (is_safety) ctx->total_hits++;
    int is_new = 1;
    for (int i = 0; i < ctx->num_seen_sigs; i++) {
        if (ctx->seen_sigs[i] == sig) { is_new = 0; break; }
    }
    if (is_new && ctx->num_seen_sigs < MAX_DEDUP_SIGS) {
        ctx->seen_sigs[ctx->num_seen_sigs++] = sig;
    }

    if (is_new) {
        char wbuf[512];
        det_format_writes(hit, wbuf, sizeof(wbuf));
        size_t full_step = seed->step_idx + ep_step;
        size_t full_len = full_step + 1;
        char wpath[1024] = "";

        if (ctx->out_dir && ctx->witnesses_saved < ctx->max_witnesses) {
            ctx->witnesses_saved++;
            snprintf(wpath, sizeof(wpath), "%s/hit_%04d_%s_%04X_%02X.step.pad",
                     ctx->out_dir, ctx->witnesses_saved, det_kind_name(hit->kind),
                     hit->addr, hit->new_val);
            uint8_t *fp1 = (uint8_t *)malloc(full_len);
            uint8_t *fp2 = (uint8_t *)malloc(full_len);
            if (fp1 && fp2) {
                const PadMovie *mv = &ctx->movies[seed->movie_idx];
                for (size_t i = 0; i < seed->step_idx; i++) {
                    fp1[i] = mv->frames[i].pad1;
                    fp2[i] = mv->frames[i].pad2;
                }
                for (size_t i = 0; i <= ep_step; i++) {
                    fp1[seed->step_idx + i] = ep_p1[i];
                    fp2[seed->step_idx + i] = ep_p2[i];
                }
                det_write_step_pad(wpath, fp1, fp2, full_len);
            }
            free(fp1);
            free(fp2);
        }

        const char *mname = ctx->movie_names[seed->movie_idx];
        char p1s[9], p2s[9];
        det_format_pad(ep_p1[ep_step], p1s);
        det_format_pad(ep_p2[ep_step], p2s);

        printf("NEW_HIT #%d kind=%s err=%s seed=%s@%zu+%zu(step=%zu) pad=%s|%s "
               "addr=$%04X($%04X) %02X->%02X delta=%d sp=[$%02X,$%02X] err_pc=$%04X op=$%02X writes=[%s] file=%s\n",
               ctx->num_seen_sigs, det_kind_name(hit->kind), lift_error_name(hit->lift_err),
               mname, seed->step_idx, ep_step, full_step, p1s, p2s,
               hit->addr, hit->addr2, hit->old_val, hit->new_val, hit->delta,
               hit->step_info.min_sp, hit->step_info.max_sp,
               hit->step_info.err_pc, hit->step_info.err_opcode,
               wbuf, wpath[0] ? basename_simple(wpath) : "-");
        fflush(stdout);

        if (ctx->hits_fp) {
            fprintf(ctx->hits_fp,
                    "{\"id\":%d,\"kind\":\"%s\",\"err\":\"%s\",\"seed_run\":\"%s\","
                    "\"seed_step\":%zu,\"ep_step\":%zu,\"step\":%zu,\"len\":%zu,"
                    "\"pad1\":\"%s\",\"pad2\":\"%s\",\"addr\":\"%04X\",\"addr2\":\"%04X\","
                    "\"old\":\"%02X\",\"new\":\"%02X\",\"delta\":%d,"
                    "\"min_sp\":\"%02X\",\"max_sp\":\"%02X\",\"err_pc\":\"%04X\","
                    "\"err_addr\":\"%04X\",\"err_op\":\"%02X\",\"writes\":\"%s\",\"file\":\"%s\"}\n",
                    ctx->num_seen_sigs, det_kind_name(hit->kind), lift_error_name(hit->lift_err),
                    mname, seed->step_idx, ep_step, full_step, full_len,
                    p1s, p2s, hit->addr, hit->addr2, hit->old_val, hit->new_val, hit->delta,
                    hit->step_info.min_sp, hit->step_info.max_sp,
                    hit->step_info.err_pc, hit->step_info.err_addr, hit->step_info.err_opcode,
                    wbuf, wpath[0] ? basename_simple(wpath) : "");
            fflush(ctx->hits_fp);
        }
    }
    if (ctx->stop_on_goal && hit->kind == DET_GOAL) {
        atomic_store(&ctx->stop_flag, 1);
    }
    pthread_mutex_unlock(&ctx->hit_mu);
}

typedef struct {
    FuzzCtx *ctx;
    int tid;
} FuzzWorkerArg;

static uint8_t gen_adv_byte(uint64_t *rng) {
    /* Mix uniform, opposite-direction (L+R, U+D), Start/Select, and common play inputs */
    uint64_t r = xorshift64(rng);
    unsigned sel = (unsigned)(r & 7u);
    r >>= 3;
    if (sel < 3u) return (uint8_t)(r & 0xFFu); /* uniform 0..255 */
    if (sel < 5u) {
        /* Force L+R (0xC0) or U+D (0x30) + random A/B/Start/Select */
        uint8_t base = (r & 1u) ? 0xC0u : 0x30u;
        return (uint8_t)(base | ((r >> 1) & 0x3Fu));
    }
    if (sel == 5u) {
        /* Movement + A/B without pause */
        return (uint8_t)((r & 0xF3u));
    }
    /* High-leverage single/pair presses including Start/Select */
    static const uint8_t tbl[16] = {
        0x00, 0x80, 0x82, 0x83, 0xC0, 0xC1, 0xC2, 0xC3,
        0x40, 0x43, 0x20, 0xA2, 0x30, 0x08, 0x04, 0xFF
    };
    return tbl[r & 15u];
}

static void *fuzz_worker(void *arg) {
    FuzzWorkerArg *wa = (FuzzWorkerArg *)arg;
    FuzzCtx *ctx = wa->ctx;
    uint64_t rng = ctx->base_seed ^ (0x9E3779B97F4A7C15ULL * (uint64_t)(wa->tid + 1));
    int H = ctx->horizon;
    uint8_t *ep_p1 = (uint8_t *)malloc((size_t)H);
    uint8_t *ep_p2 = (uint8_t *)malloc((size_t)H);
    LiftConfig lcfg = lift_default_config();
    lcfg.sp_min = ctx->det->sp_min;
    lcfg.sp_max = ctx->det->sp_max;

    uint64_t local_steps = 0;
    uint64_t local_eps = 0;
    uint32_t p2_thresh = (uint32_t)(ctx->p2_prob * 65536.0);

    while (!atomic_load_explicit(&ctx->stop_flag, memory_order_relaxed)) {
        size_t sidx = (size_t)(xorshift64(&rng) % ctx->num_seeds);
        const FuzzSeed *seed = &ctx->seeds[sidx];
        const PadMovie *mv = &ctx->movies[seed->movie_idx];

        /* Choose episode strategy */
        FuzzMode m = ctx->mode;
        if (m == FUZZ_ADVERSARIAL) {
            unsigned r = (unsigned)(xorshift64(&rng) & 7u);
            if (r < 4u) m = FUZZ_MUTATE;
            else if (r < 6u) m = FUZZ_HOLD;
            else m = FUZZ_UNIFORM;
        }

        /* Generate episode inputs */
        if (m == FUZZ_UNIFORM) {
            for (int t = 0; t < H; t++) {
                uint64_t r = xorshift64(&rng);
                ep_p1[t] = (uint8_t)(r & 0xFFu);
                ep_p2[t] = (((r >> 16) & 0xFFFFu) < p2_thresh) ? (uint8_t)((r >> 8) & 0xFFu) : 0u;
            }
        } else if (m == FUZZ_HOLD) {
            int t = 0;
            while (t < H) {
                uint8_t p1 = gen_adv_byte(&rng);
                uint64_t r = xorshift64(&rng);
                uint8_t p2 = ((r & 0xFFFFu) < p2_thresh) ? gen_adv_byte(&rng) : 0u;
                int run = 1 + (int)((r >> 16) & 15u);
                for (int k = 0; k < run && t < H; k++, t++) {
                    ep_p1[t] = p1;
                    ep_p2[t] = p2;
                }
            }
        } else {
            /* FUZZ_MUTATE: copy base movie suffix and apply structured mutations */
            for (int t = 0; t < H; t++) {
                size_t idx = seed->step_idx + (size_t)t;
                if (idx < mv->count) {
                    ep_p1[t] = mv->frames[idx].pad1;
                    ep_p2[t] = mv->frames[idx].pad2;
                } else {
                    ep_p1[t] = gen_adv_byte(&rng);
                    ep_p2[t] = 0u;
                }
            }
            int nmut = 1 + (int)(xorshift64(&rng) % 6u);
            for (int k = 0; k < nmut; k++) {
                uint64_t r = xorshift64(&rng);
                int pos = (int)(r % (uint64_t)H);
                int len = 1 + (int)((r >> 16) & 15u);
                unsigned kind = (unsigned)((r >> 24) & 3u);
                uint8_t val1 = gen_adv_byte(&rng);
                uint8_t val2 = (((r >> 32) & 0xFFFFu) < p2_thresh) ? gen_adv_byte(&rng) : 0u;
                for (int j = 0; j < len && pos + j < H; j++) {
                    if (kind == 0u) ep_p1[pos + j] = val1;
                    else if (kind == 1u) ep_p1[pos + j] ^= val1;
                    else if (kind == 2u) { ep_p1[pos + j] = gen_adv_byte(&rng); }
                    else { ep_p1[pos + j] |= (uint8_t)(0xC0u); } /* inject L+R */
                    if (val2) ep_p2[pos + j] ^= val2;
                }
            }
        }

        LiftState st = seed->st;
        for (int t = 0; t < H; t++) {
            LiftState prev = st;
            SafetyResult sres;
            LiftError e = safety_step(ctx->lrom, &st, ep_p1[t], ep_p2[t],
                                      ctx->det->sp_min, ctx->det->sp_max, &sres);
            local_steps++;

            if (__builtin_expect(sres.violations != 0, 0)) {
                pthread_mutex_lock(&ctx->hit_mu);
                det_safety_counts_add(&ctx->scounts, sres.violations);
                pthread_mutex_unlock(&ctx->hit_mu);
            }

            DetectorHit hit;
            if (det_check_step(ctx->lrom, ctx->det, &prev, &st, ep_p1[t], ep_p2[t],
                               e, NULL, &sres, &hit)) {
                record_fuzz_hit(ctx, seed, &prev, (size_t)t, ep_p1, ep_p2, &hit);
            }
            if (e != LIFT_OK) break;
        }
        local_eps++;

        if (local_steps >= 8192u) {
            uint64_t tot = atomic_fetch_add_explicit(&ctx->total_steps, local_steps, memory_order_relaxed) + local_steps;
            atomic_fetch_add_explicit(&ctx->total_episodes, local_eps, memory_order_relaxed);
            local_steps = 0;
            local_eps = 0;
            if ((ctx->steps_budget > 0 && tot >= ctx->steps_budget) ||
                (ctx->seconds_budget > 0.0 && now_sec() - ctx->start_time >= ctx->seconds_budget)) {
                atomic_store(&ctx->stop_flag, 1);
            }
        }
    }

    if (local_steps > 0) {
        atomic_fetch_add_explicit(&ctx->total_steps, local_steps, memory_order_relaxed);
        atomic_fetch_add_explicit(&ctx->total_episodes, local_eps, memory_order_relaxed);
    }
    free(ep_p1);
    free(ep_p2);
    return NULL;
}

static int cmd_fuzz(int argc, char **argv) {
    if (argc < 2) {
        fprintf(stderr, "usage: lift-attack fuzz ROM [OPTIONS] [DET_OPTS] PAD1 [PAD2 ...]\n"
                        "  --threads N (default 4)\n"
                        "  --steps N   --seconds S   --horizon H (default 128)\n"
                        "  --stride K (default 500)  --seed-step S (repeatable)\n"
                        "  --mode uniform|hold|mutate|adversarial (default adversarial)\n"
                        "  --p2-prob P (default 0.25) --rng-seed N\n"
                        "  --out-dir DIR --max-witnesses N (default 200) --stop-on-goal\n");
        return 2;
    }
    const char *rom_path = argv[1];
    int threads = 4;
    uint64_t steps_budget = 0;
    double seconds_budget = 0.0;
    int horizon = 128;
    size_t stride = 500;
    size_t explicit_steps[256];
    int num_explicit = 0;
    FuzzMode mode = FUZZ_ADVERSARIAL;
    double p2_prob = 0.25;
    uint64_t rng_seed = 0x123456789ABCDEF0ULL;
    const char *out_dir = NULL;
    int max_witnesses = 200;
    int stop_on_goal = 0;

    DetectorConfig det;
    det_config_init(&det);

    const char *pads[256];
    int num_pads = 0;

    for (int i = 2; i < argc; i++) {
        int rc = parse_detector_opt(argc, argv, i, &det);
        if (rc == -1) return 2;
        if (rc >= 0) { i += rc; continue; }

        if (strcmp(argv[i], "--threads") == 0 && i + 1 < argc) {
            threads = atoi(argv[++i]);
        } else if (strcmp(argv[i], "--steps") == 0 && i + 1 < argc) {
            steps_budget = strtoull(argv[++i], NULL, 10);
        } else if (strcmp(argv[i], "--seconds") == 0 && i + 1 < argc) {
            seconds_budget = atof(argv[++i]);
        } else if (strcmp(argv[i], "--horizon") == 0 && i + 1 < argc) {
            horizon = atoi(argv[++i]);
        } else if (strcmp(argv[i], "--stride") == 0 && i + 1 < argc) {
            stride = (size_t)strtoull(argv[++i], NULL, 10);
        } else if (strcmp(argv[i], "--seed-step") == 0 && i + 1 < argc) {
            if (num_explicit < 256) explicit_steps[num_explicit++] = (size_t)strtoull(argv[++i], NULL, 10);
        } else if (strcmp(argv[i], "--mode") == 0 && i + 1 < argc) {
            const char *m = argv[++i];
            if (strcmp(m, "uniform") == 0) mode = FUZZ_UNIFORM;
            else if (strcmp(m, "hold") == 0) mode = FUZZ_HOLD;
            else if (strcmp(m, "mutate") == 0) mode = FUZZ_MUTATE;
            else if (strcmp(m, "adversarial") == 0) mode = FUZZ_ADVERSARIAL;
            else { fprintf(stderr, "bad --mode '%s'\n", m); return 2; }
        } else if (strcmp(argv[i], "--p2-prob") == 0 && i + 1 < argc) {
            p2_prob = atof(argv[++i]);
        } else if (strcmp(argv[i], "--rng-seed") == 0 && i + 1 < argc) {
            rng_seed = strtoull(argv[++i], NULL, 10);
        } else if (strcmp(argv[i], "--out-dir") == 0 && i + 1 < argc) {
            out_dir = argv[++i];
        } else if (strcmp(argv[i], "--max-witnesses") == 0 && i + 1 < argc) {
            max_witnesses = atoi(argv[++i]);
        } else if (strcmp(argv[i], "--stop-on-goal") == 0) {
            stop_on_goal = 1;
        } else if (argv[i][0] == '-') {
            fprintf(stderr, "unknown option '%s'\n", argv[i]);
            return 2;
        } else {
            if (num_pads < 256) pads[num_pads++] = argv[i];
        }
    }

    if (threads < 1) threads = 1;
    if (threads > 16) threads = 16;
    if (horizon < 1) horizon = 1;
    if (steps_budget == 0 && seconds_budget <= 0.0) steps_budget = 1000000ULL;

    LiftRom lrom;
    GapRom grom;
    if (load_both_roms(rom_path, &lrom, &grom) != 0) return 1;

    /* Load movies & sample seeds */
    PadMovie *movies = (PadMovie *)calloc((size_t)(num_pads > 0 ? num_pads : 1), sizeof(PadMovie));
    const char **mnames = (const char **)calloc((size_t)(num_pads > 0 ? num_pads : 1), sizeof(char *));
    size_t seed_cap = 1024;
    FuzzSeed *seeds = (FuzzSeed *)malloc(seed_cap * sizeof(FuzzSeed));
    size_t num_seeds = 0;

    LiftConfig lcfg = lift_default_config();

    if (num_pads == 0) {
        /* Fuzz straight from power-on step 0 */
        mnames[0] = "poweron";
        LiftState st;
        if (lift_init(&lrom, &lcfg, &st, NULL) != LIFT_OK) {
            fprintf(stderr, "lift_init failed\n");
            return 1;
        }
        seeds[num_seeds].st = st;
        seeds[num_seeds].movie_idx = 0;
        seeds[num_seeds].step_idx = 0;
        num_seeds = 1;
    } else {
        for (int r = 0; r < num_pads; r++) {
            char err[256];
            if (pad_load(pads[r], &movies[r], err, sizeof(err)) != 0) {
                fprintf(stderr, "pad_load: %s\n", err);
                return 1;
            }
            mnames[r] = basename_simple(pads[r]);
            LiftState st;
            if (lift_init(&lrom, &lcfg, &st, NULL) != LIFT_OK) {
                fprintf(stderr, "lift_init failed\n");
                return 1;
            }
            for (size_t s = 0; s <= movies[r].count; s++) {
                int take = 0;
                if (num_explicit > 0) {
                    for (int e = 0; e < num_explicit; e++) {
                        if (explicit_steps[e] == s) { take = 1; break; }
                    }
                } else if (stride > 0 && (s % stride == 0)) {
                    take = 1;
                }
                if (take) {
                    if (num_seeds == seed_cap) {
                        seed_cap *= 2;
                        seeds = (FuzzSeed *)realloc(seeds, seed_cap * sizeof(FuzzSeed));
                    }
                    seeds[num_seeds].st = st;
                    seeds[num_seeds].movie_idx = r;
                    seeds[num_seeds].step_idx = s;
                    num_seeds++;
                }
                if (s < movies[r].count) {
                    if (lift_step_fast(&lrom, &st, movies[r].frames[s].pad1, movies[r].frames[s].pad2) != LIFT_OK) {
                        break;
                    }
                }
            }
        }
    }

    if (num_seeds == 0) {
        fprintf(stderr, "fuzz: 0 seeds sampled\n");
        return 1;
    }

    FILE *hits_fp = NULL;
    if (out_dir) {
        mkdir_p(out_dir);
        char jpath[1024];
        snprintf(jpath, sizeof(jpath), "%s/hits.jsonl", out_dir);
        hits_fp = fopen(jpath, "a");
    }

    FuzzCtx ctx;
    memset(&ctx, 0, sizeof(ctx));
    ctx.lrom = &lrom;
    ctx.grom = &grom;
    ctx.det = &det;
    ctx.movies = movies;
    ctx.movie_names = mnames;
    ctx.num_movies = num_pads > 0 ? num_pads : 1;
    ctx.seeds = seeds;
    ctx.num_seeds = num_seeds;
    ctx.mode = mode;
    ctx.horizon = horizon;
    ctx.p2_prob = p2_prob;
    ctx.steps_budget = steps_budget;
    ctx.seconds_budget = seconds_budget;
    ctx.start_time = now_sec();
    ctx.out_dir = out_dir;
    ctx.max_witnesses = max_witnesses;
    ctx.base_seed = rng_seed;
    ctx.stop_on_goal = stop_on_goal;
    ctx.hits_fp = hits_fp;
    pthread_mutex_init(&ctx.hit_mu, NULL);

    printf("fuzz: starting threads=%d seeds=%zu horizon=%d budget_steps=%llu budget_sec=%.1f\n",
           threads, num_seeds, horizon, (unsigned long long)steps_budget, seconds_budget);
    fflush(stdout);

    pthread_t th[16];
    FuzzWorkerArg args[16];
    for (int t = 0; t < threads; t++) {
        args[t].ctx = &ctx;
        args[t].tid = t;
        pthread_create(&th[t], NULL, fuzz_worker, &args[t]);
    }
    for (int t = 0; t < threads; t++) {
        pthread_join(th[t], NULL);
    }

    double elapsed = now_sec() - ctx.start_time;
    uint64_t tot_steps = atomic_load(&ctx.total_steps);
    uint64_t tot_eps = atomic_load(&ctx.total_episodes);
    printf("fuzz_done: steps=%llu episodes=%llu elapsed=%.3fs rate=%.1f steps/sec unique_hits=%d total_hits=%llu witnesses=%d\n",
           (unsigned long long)tot_steps, (unsigned long long)tot_eps,
           elapsed, elapsed > 0.0 ? (double)tot_steps / elapsed : 0.0,
           ctx.num_seen_sigs, (unsigned long long)ctx.total_hits, ctx.witnesses_saved);
    char sbuf[512];
    det_safety_counts_format(&ctx.scounts, sbuf, sizeof(sbuf));
    printf("safety_counts: %s\n", sbuf);

    if (hits_fp) fclose(hits_fp);
    pthread_mutex_destroy(&ctx.hit_mu);
    for (int r = 0; r < num_pads; r++) pad_free(&movies[r]);
    free(movies);
    free(mnames);
    free(seeds);
    return 0;
}

/* ============================================================================
 * SUBCOMMAND 3: beam (multi-threaded guided beam search)
 * ============================================================================ */

typedef enum {
    OBJ_MAX_BYTE = 0,
    OBJ_MIN_BYTE = 1,
    OBJ_COUNT_NZ = 2,
    OBJ_POS16 = 3,
    OBJ_REL16 = 4,
    OBJ_EQ_BONUS = 5,
    OBJ_GE_BONUS = 6,
    OBJ_LE_BONUS = 7,
    OBJ_NE_BONUS = 8
} ObjKind;

typedef struct {
    ObjKind kind;
    uint16_t a1, a2, a3, a4;
    uint8_t val;
    int32_t weight;
} ObjTerm;

#define MAX_OBJ_TERMS 16

static int parse_obj_term(const char *spec, ObjTerm *out) {
    memset(out, 0, sizeof(*out));
    char copy[256];
    snprintf(copy, sizeof(copy), "%s", spec);
    char *toks[8];
    int nt = 0;
    char *p = copy;
    while (*p && nt < 8) {
        toks[nt++] = p;
        char *c = strchr(p, ':');
        if (!c) break;
        *c = '\0';
        p = c + 1;
    }
    if (nt < 2) return -1;
    if (strcmp(toks[0], "max") == 0) {
        out->kind = OBJ_MAX_BYTE;
        if (parse_hex16_cli(toks[1], &out->a1) != 0) return -1;
        out->a1 &= 0x7FFu;
        out->weight = (nt >= 3) ? (int32_t)strtol(toks[2], NULL, 10) : 100;
        return 0;
    }
    if (strcmp(toks[0], "min") == 0) {
        out->kind = OBJ_MIN_BYTE;
        if (parse_hex16_cli(toks[1], &out->a1) != 0) return -1;
        out->a1 &= 0x7FFu;
        out->weight = (nt >= 3) ? (int32_t)strtol(toks[2], NULL, 10) : 100;
        return 0;
    }
    if (strcmp(toks[0], "count-nz") == 0 && nt >= 3) {
        out->kind = OBJ_COUNT_NZ;
        if (parse_hex16_cli(toks[1], &out->a1) != 0) return -1;
        out->a1 &= 0x7FFu;
        out->a2 = (uint16_t)strtoul(toks[2], NULL, 10);
        out->weight = (nt >= 4) ? (int32_t)strtol(toks[3], NULL, 10) : 1000;
        return 0;
    }
    if (strcmp(toks[0], "pos") == 0 && nt >= 3) {
        out->kind = OBJ_POS16;
        if (parse_hex16_cli(toks[1], &out->a1) != 0 || parse_hex16_cli(toks[2], &out->a2) != 0) return -1;
        out->a1 &= 0x7FFu; out->a2 &= 0x7FFu;
        out->weight = (nt >= 4) ? (int32_t)strtol(toks[3], NULL, 10) : 10;
        return 0;
    }
    if (strcmp(toks[0], "rel") == 0 && nt >= 5) {
        out->kind = OBJ_REL16;
        if (parse_hex16_cli(toks[1], &out->a1) != 0 || parse_hex16_cli(toks[2], &out->a2) != 0 ||
            parse_hex16_cli(toks[3], &out->a3) != 0 || parse_hex16_cli(toks[4], &out->a4) != 0) return -1;
        out->a1 &= 0x7FFu; out->a2 &= 0x7FFu; out->a3 &= 0x7FFu; out->a4 &= 0x7FFu;
        out->weight = (nt >= 6) ? (int32_t)strtol(toks[5], NULL, 10) : 10;
        return 0;
    }
    if ((strcmp(toks[0], "eq") == 0 || strcmp(toks[0], "ge") == 0 ||
         strcmp(toks[0], "le") == 0 || strcmp(toks[0], "ne") == 0) && nt >= 3) {
        if (strcmp(toks[0], "eq") == 0) out->kind = OBJ_EQ_BONUS;
        else if (strcmp(toks[0], "ge") == 0) out->kind = OBJ_GE_BONUS;
        else if (strcmp(toks[0], "le") == 0) out->kind = OBJ_LE_BONUS;
        else out->kind = OBJ_NE_BONUS;
        if (parse_hex16_cli(toks[1], &out->a1) != 0 || parse_hex8_cli(toks[2], &out->val) != 0) return -1;
        out->a1 &= 0x7FFu;
        out->weight = (nt >= 4) ? (int32_t)strtol(toks[3], NULL, 10) : 10000;
        return 0;
    }
    return -1;
}

static int64_t eval_objectives(const ObjTerm *terms, int nterms, const uint8_t *ram) {
    int64_t sc = 0;
    for (int i = 0; i < nterms; i++) {
        const ObjTerm *t = &terms[i];
        switch (t->kind) {
            case OBJ_MAX_BYTE:
                sc += (int64_t)ram[t->a1] * (int64_t)t->weight;
                break;
            case OBJ_MIN_BYTE:
                sc += (int64_t)(255 - (int)ram[t->a1]) * (int64_t)t->weight;
                break;
            case OBJ_COUNT_NZ: {
                int c = 0;
                for (uint16_t k = 0; k < t->a2 && t->a1 + k < 2048u; k++) {
                    if (ram[t->a1 + k] != 0) c++;
                }
                sc += (int64_t)c * (int64_t)t->weight;
                break;
            }
            case OBJ_POS16: {
                int32_t p = (int32_t)(((uint32_t)ram[t->a1] << 8) | ram[t->a2]);
                sc += (int64_t)p * (int64_t)t->weight;
                break;
            }
            case OBJ_REL16: {
                int32_t p1 = (int32_t)(((uint32_t)ram[t->a1] << 8) | ram[t->a2]);
                int32_t p2 = (int32_t)(((uint32_t)ram[t->a3] << 8) | ram[t->a4]);
                sc += (int64_t)(p1 - p2) * (int64_t)t->weight;
                break;
            }
            case OBJ_EQ_BONUS:
                if (ram[t->a1] == t->val) sc += (int64_t)t->weight;
                break;
            case OBJ_GE_BONUS:
                if (ram[t->a1] >= t->val) sc += (int64_t)t->weight;
                break;
            case OBJ_LE_BONUS:
                if (ram[t->a1] <= t->val) sc += (int64_t)t->weight;
                break;
            case OBJ_NE_BONUS:
                if (ram[t->a1] != t->val) sc += (int64_t)t->weight;
                break;
        }
    }
    return sc;
}

typedef struct {
    LiftState st;
    int64_t score;
    uint64_t hash;
    int parent;
    uint8_t p1, p2;
} BeamCand;

typedef struct {
    LiftState st;
    int64_t score;
    uint8_t *hist_p1;
    uint8_t *hist_p2;
} BeamNode;

static int cmp_cand_desc(const void *a, const void *b) {
    const BeamCand *ca = (const BeamCand *)a;
    const BeamCand *cb = (const BeamCand *)b;
    if (cb->score > ca->score) return 1;
    if (cb->score < ca->score) return -1;
    if (cb->hash > ca->hash) return 1;
    if (cb->hash < ca->hash) return -1;
    return 0;
}

static uint64_t beam_state_hash(const LiftState *st, const uint16_t *dedup_addrs, int ndedup) {
    if (ndedup <= 0) return lift_state_hash(st);
    uint64_t h = 14695981039346656037ULL;
    for (int i = 0; i < ndedup; i++) {
        h ^= st->ram[dedup_addrs[i]];
        h *= 1099511628211ULL;
    }
    return h;
}

typedef struct {
    const LiftRom *lrom;
    const GapRom *grom;
    const DetectorConfig *det;
    const ObjTerm *objs;
    int nobjs;
    const uint16_t *dedup_addrs;
    int ndedup;
    const BeamNode *layer;
    int layer_n;
    const uint8_t *in_p1;
    const uint8_t *in_p2;
    int nin;
    int depth;
    size_t start_step;
    const PadMovie *base_mv;
    const char *out_dir;
    int max_witnesses;
    int stop_on_goal;

    BeamCand *cands;
    atomic_uint_fast64_t steps_done;
    atomic_int stop_flag;
    pthread_mutex_t hit_mu;
    uint64_t seen_sigs[1024];
    int num_seen_sigs;
    int witnesses_saved;
    SafetyCounts scounts;
} BeamCtx;

typedef struct {
    BeamCtx *ctx;
    int tid;
    int nthreads;
} BeamWorkerArg;

static void *beam_worker(void *arg) {
    BeamWorkerArg *wa = (BeamWorkerArg *)arg;
    BeamCtx *ctx = wa->ctx;
    LiftConfig lcfg = lift_default_config();
    lcfg.sp_min = ctx->det->sp_min;
    lcfg.sp_max = ctx->det->sp_max;

    for (int idx = wa->tid; idx < ctx->layer_n; idx += wa->nthreads) {
        if (atomic_load_explicit(&ctx->stop_flag, memory_order_relaxed)) break;
        const BeamNode *par = &ctx->layer[idx];
        for (int k = 0; k < ctx->nin; k++) {
            BeamCand *out = &ctx->cands[(size_t)idx * (size_t)ctx->nin + (size_t)k];
            out->st = par->st;
            out->parent = idx;
            out->p1 = ctx->in_p1[k];
            out->p2 = ctx->in_p2[k];
            SafetyResult sres;
            LiftError e = safety_step(ctx->lrom, &out->st, out->p1, out->p2,
                                      ctx->det->sp_min, ctx->det->sp_max, &sres);
            atomic_fetch_add_explicit(&ctx->steps_done, 1, memory_order_relaxed);

            if (__builtin_expect(sres.violations != 0, 0)) {
                pthread_mutex_lock(&ctx->hit_mu);
                det_safety_counts_add(&ctx->scounts, sres.violations);
                pthread_mutex_unlock(&ctx->hit_mu);
            }

            DetectorHit hit;
            if (det_check_step(ctx->lrom, ctx->det, &par->st, &out->st, out->p1, out->p2,
                               e, NULL, &sres, &hit)) {
                det_attribute_hit(ctx->lrom, ctx->grom, ctx->det, &par->st, out->p1, out->p2, &hit);
                uint64_t sig = det_hit_signature(&hit);
                pthread_mutex_lock(&ctx->hit_mu);
                int is_new = 1;
                for (int s = 0; s < ctx->num_seen_sigs; s++) {
                    if (ctx->seen_sigs[s] == sig) { is_new = 0; break; }
                }
                if (is_new && ctx->num_seen_sigs < 1024) ctx->seen_sigs[ctx->num_seen_sigs++] = sig;
                if (is_new) {
                    char wbuf[512];
                    det_format_writes(&hit, wbuf, sizeof(wbuf));
                    size_t full_step = ctx->start_step + (size_t)ctx->depth;
                    size_t full_len = full_step + 1;
                    char wpath[1024] = "";
                    if (ctx->out_dir && ctx->witnesses_saved < ctx->max_witnesses) {
                        ctx->witnesses_saved++;
                        snprintf(wpath, sizeof(wpath), "%s/beam_hit_%04d_%s_d%d.step.pad",
                                 ctx->out_dir, ctx->witnesses_saved, det_kind_name(hit.kind), ctx->depth);
                        uint8_t *fp1 = (uint8_t *)malloc(full_len);
                        uint8_t *fp2 = (uint8_t *)malloc(full_len);
                        if (fp1 && fp2) {
                            for (size_t i = 0; i < ctx->start_step; i++) {
                                fp1[i] = ctx->base_mv ? ctx->base_mv->frames[i].pad1 : 0;
                                fp2[i] = ctx->base_mv ? ctx->base_mv->frames[i].pad2 : 0;
                            }
                            for (int d = 0; d < ctx->depth; d++) {
                                fp1[ctx->start_step + (size_t)d] = par->hist_p1[d];
                                fp2[ctx->start_step + (size_t)d] = par->hist_p2[d];
                            }
                            fp1[full_step] = out->p1;
                            fp2[full_step] = out->p2;
                            det_write_step_pad(wpath, fp1, fp2, full_len);
                        }
                        free(fp1);
                        free(fp2);
                    }
                    printf("BEAM_HIT #%d depth=%d step=%zu kind=%s addr=$%04X %02X->%02X delta=%d writes=[%s] file=%s\n",
                           ctx->num_seen_sigs, ctx->depth, full_step, det_kind_name(hit.kind),
                           hit.addr, hit.old_val, hit.new_val, hit.delta, wbuf,
                           wpath[0] ? basename_simple(wpath) : "-");
                    fflush(stdout);
                }
                if (ctx->stop_on_goal && hit.kind == DET_GOAL) {
                    atomic_store(&ctx->stop_flag, 1);
                }
                pthread_mutex_unlock(&ctx->hit_mu);
            }

            if (e != LIFT_OK) {
                out->score = INT64_MIN / 2;
                out->hash = 0;
            } else {
                out->score = eval_objectives(ctx->objs, ctx->nobjs, out->st.ram);
                out->hash = beam_state_hash(&out->st, ctx->dedup_addrs, ctx->ndedup);
            }
        }
    }
    return NULL;
}

static int cmd_beam(int argc, char **argv) {
    if (argc < 2) {
        fprintf(stderr, "usage: lift-attack beam ROM [--base-pad FILE] [--start-step S]\n"
                        "       --horizon H --width W [--threads N] [--inputs compact|p1_64|p1_all|lr_focus]\n"
                        "       --obj SPEC [...] [--dedup ADDR,...] [--out-dir DIR] [--save-best FILE] [DET_OPTS]\n");
        return 2;
    }
    const char *rom_path = argv[1];
    const char *base_pad = NULL;
    size_t start_step = 0;
    int horizon = 64;
    int width = 128;
    int threads = 4;
    const char *inputs_mode = "compact";
    const char *out_dir = NULL;
    const char *save_best = NULL;
    int max_witnesses = 100;
    int stop_on_goal = 0;

    ObjTerm objs[MAX_OBJ_TERMS];
    int nobjs = 0;
    uint16_t dedup_addrs[64];
    int ndedup = 0;

    DetectorConfig det;
    det_config_init(&det);

    for (int i = 2; i < argc; i++) {
        int rc = parse_detector_opt(argc, argv, i, &det);
        if (rc == -1) return 2;
        if (rc >= 0) { i += rc; continue; }

        if (strcmp(argv[i], "--base-pad") == 0 && i + 1 < argc) base_pad = argv[++i];
        else if (strcmp(argv[i], "--start-step") == 0 && i + 1 < argc) start_step = (size_t)strtoull(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--horizon") == 0 && i + 1 < argc) horizon = atoi(argv[++i]);
        else if (strcmp(argv[i], "--width") == 0 && i + 1 < argc) width = atoi(argv[++i]);
        else if (strcmp(argv[i], "--threads") == 0 && i + 1 < argc) threads = atoi(argv[++i]);
        else if (strcmp(argv[i], "--inputs") == 0 && i + 1 < argc) inputs_mode = argv[++i];
        else if (strcmp(argv[i], "--out-dir") == 0 && i + 1 < argc) out_dir = argv[++i];
        else if (strcmp(argv[i], "--save-best") == 0 && i + 1 < argc) save_best = argv[++i];
        else if (strcmp(argv[i], "--max-witnesses") == 0 && i + 1 < argc) max_witnesses = atoi(argv[++i]);
        else if (strcmp(argv[i], "--stop-on-goal") == 0) stop_on_goal = 1;
        else if (strcmp(argv[i], "--obj") == 0 && i + 1 < argc) {
            if (nobjs >= MAX_OBJ_TERMS || parse_obj_term(argv[i + 1], &objs[nobjs]) != 0) {
                fprintf(stderr, "bad --obj '%s'\n", argv[i + 1]);
                return 2;
            }
            nobjs++;
            i++;
        } else if (strcmp(argv[i], "--dedup") == 0 && i + 1 < argc) {
            char copy[512];
            snprintf(copy, sizeof(copy), "%s", argv[++i]);
            char *p = copy;
            while (*p) {
                char *c = strchr(p, ',');
                if (c) *c = '\0';
                uint16_t a = 0;
                if (parse_hex16_cli(p, &a) != 0) { fprintf(stderr, "bad --dedup addr '%s'\n", p); return 2; }
                if (ndedup < 64) dedup_addrs[ndedup++] = (uint16_t)(a & 0x7FFu);
                if (!c) break;
                p = c + 1;
            }
        } else {
            fprintf(stderr, "unknown option '%s'\n", argv[i]);
            return 2;
        }
    }

    if (threads < 1) threads = 1;
    if (threads > 16) threads = 16;
    if (width < 1) width = 1;
    if (horizon < 1) horizon = 1;

    LiftRom lrom;
    GapRom grom;
    if (load_both_roms(rom_path, &lrom, &grom) != 0) return 1;

    PadMovie base_mv;
    memset(&base_mv, 0, sizeof(base_mv));
    if (base_pad) {
        char err[256];
        if (pad_load(base_pad, &base_mv, err, sizeof(err)) != 0) {
            fprintf(stderr, "pad_load: %s\n", err);
            return 1;
        }
        if (start_step > base_mv.count) start_step = base_mv.count;
    }

    LiftConfig lcfg = lift_default_config();
    LiftState init_st;
    if (lift_init(&lrom, &lcfg, &init_st, NULL) != LIFT_OK) {
        fprintf(stderr, "lift_init failed\n");
        return 1;
    }
    for (size_t s = 0; s < start_step; s++) {
        uint8_t p1 = base_pad ? base_mv.frames[s].pad1 : 0;
        uint8_t p2 = base_pad ? base_mv.frames[s].pad2 : 0;
        if (lift_step_fast(&lrom, &init_st, p1, p2) != LIFT_OK) {
            fprintf(stderr, "base replay failed at step %zu\n", s);
            return 1;
        }
    }

    /* Build input alphabet */
    uint8_t in_p1[300], in_p2[300];
    int nin = 0;
    if (strcmp(inputs_mode, "p1_all") == 0) {
        for (int v = 0; v < 256; v++) { in_p1[nin] = (uint8_t)v; in_p2[nin] = 0; nin++; }
    } else if (strcmp(inputs_mode, "p1_64") == 0) {
        /* All 64 combinations of {R,L,D,U,B,A} */
        for (int m = 0; m < 64; m++) {
            uint8_t v = (uint8_t)(((m & 0x3Cu) << 2) | (m & 0x03u));
            in_p1[nin] = v; in_p2[nin] = 0; nin++;
        }
    } else if (strcmp(inputs_mode, "lr_focus") == 0) {
        static const uint8_t tbl[24] = {
            0x00, 0x01, 0x02, 0x03,
            0x80, 0x81, 0x82, 0x83,
            0x40, 0x41, 0x42, 0x43,
            0xC0, 0xC1, 0xC2, 0xC3,
            0x20, 0xA0, 0xA2, 0xA3,
            0x10, 0x30, 0xD0, 0x08
        };
        for (int k = 0; k < 24; k++) { in_p1[nin] = tbl[k]; in_p2[nin] = 0; nin++; }
    } else {
        /* compact: 18 high-value combinations covering R, L, L+R, D, U, B, A, Start */
        static const uint8_t tbl[18] = {
            0x00, 0x01, 0x02, 0x03,
            0x80, 0x81, 0x82, 0x83,
            0x40, 0x41, 0x42, 0x43,
            0xC0, 0xC1, 0xC2, 0xC3,
            0x20, 0xA3
        };
        for (int k = 0; k < 18; k++) { in_p1[nin] = tbl[k]; in_p2[nin] = 0; nin++; }
    }

    if (out_dir) mkdir_p(out_dir);

    BeamNode *cur = (BeamNode *)calloc((size_t)width, sizeof(BeamNode));
    BeamNode *nxt = (BeamNode *)calloc((size_t)width, sizeof(BeamNode));
    for (int i = 0; i < width; i++) {
        cur[i].hist_p1 = (uint8_t *)calloc((size_t)horizon, 1);
        cur[i].hist_p2 = (uint8_t *)calloc((size_t)horizon, 1);
        nxt[i].hist_p1 = (uint8_t *)calloc((size_t)horizon, 1);
        nxt[i].hist_p2 = (uint8_t *)calloc((size_t)horizon, 1);
    }
    cur[0].st = init_st;
    cur[0].score = eval_objectives(objs, nobjs, init_st.ram);
    int cur_n = 1;

    BeamCand *cands = (BeamCand *)malloc((size_t)width * (size_t)nin * sizeof(BeamCand));

    BeamCtx ctx;
    memset(&ctx, 0, sizeof(ctx));
    ctx.lrom = &lrom;
    ctx.grom = &grom;
    ctx.det = &det;
    ctx.objs = objs;
    ctx.nobjs = nobjs;
    ctx.dedup_addrs = dedup_addrs;
    ctx.ndedup = ndedup;
    ctx.in_p1 = in_p1;
    ctx.in_p2 = in_p2;
    ctx.nin = nin;
    ctx.start_step = start_step;
    ctx.base_mv = base_pad ? &base_mv : NULL;
    ctx.out_dir = out_dir;
    ctx.max_witnesses = max_witnesses;
    ctx.stop_on_goal = stop_on_goal;
    ctx.cands = cands;
    pthread_mutex_init(&ctx.hit_mu, NULL);

    int64_t best_overall = cur[0].score;
    int best_depth = 0;
    LiftState best_st = init_st;
    uint8_t *best_p1 = (uint8_t *)calloc((size_t)horizon, 1);
    uint8_t *best_p2 = (uint8_t *)calloc((size_t)horizon, 1);

    double t0 = now_sec();

    for (int d = 0; d < horizon; d++) {
        if (atomic_load(&ctx.stop_flag)) break;
        ctx.layer = cur;
        ctx.layer_n = cur_n;
        ctx.depth = d;

        pthread_t th[16];
        BeamWorkerArg args[16];
        int nt = threads < cur_n ? threads : cur_n;
        if (nt < 1) nt = 1;
        for (int t = 0; t < nt; t++) {
            args[t].ctx = &ctx;
            args[t].tid = t;
            args[t].nthreads = nt;
            pthread_create(&th[t], NULL, beam_worker, &args[t]);
        }
        for (int t = 0; t < nt; t++) pthread_join(th[t], NULL);

        size_t total_cands = (size_t)cur_n * (size_t)nin;
        qsort(cands, total_cands, sizeof(BeamCand), cmp_cand_desc);

        /* Deduplicate by hash and keep top `width` */
        int nxt_n = 0;
        for (size_t c = 0; c < total_cands && nxt_n < width; c++) {
            if (cands[c].score == INT64_MIN / 2) continue;
            int dup = 0;
            for (int j = 0; j < nxt_n; j++) {
                if (beam_state_hash(&nxt[j].st, dedup_addrs, ndedup) == cands[c].hash) {
                    dup = 1;
                    break;
                }
            }
            if (dup) continue;
            const BeamNode *par = &cur[cands[c].parent];
            nxt[nxt_n].st = cands[c].st;
            nxt[nxt_n].score = cands[c].score;
            if (d > 0) {
                memcpy(nxt[nxt_n].hist_p1, par->hist_p1, (size_t)d);
                memcpy(nxt[nxt_n].hist_p2, par->hist_p2, (size_t)d);
            }
            nxt[nxt_n].hist_p1[d] = cands[c].p1;
            nxt[nxt_n].hist_p2[d] = cands[c].p2;
            nxt_n++;
        }

        if (nxt_n == 0) break;
        if (nxt[0].score > best_overall) {
            best_overall = nxt[0].score;
            best_depth = d + 1;
            best_st = nxt[0].st;
            memcpy(best_p1, nxt[0].hist_p1, (size_t)best_depth);
            memcpy(best_p2, nxt[0].hist_p2, (size_t)best_depth);
        }

        BeamNode *tmp = cur; cur = nxt; nxt = tmp;
        cur_n = nxt_n;
    }

    double elapsed = now_sec() - t0;
    uint64_t steps = atomic_load(&ctx.steps_done);
    printf("beam_done: start=%zu horizon=%d width=%d nin=%d steps=%llu elapsed=%.3fs "
           "best_score=%lld at_depth=%d unique_hits=%d\n",
           start_step, horizon, width, nin, (unsigned long long)steps, elapsed,
           (long long)best_overall, best_depth, ctx.num_seen_sigs);

    /* Print objective values on best_st */
    if (nobjs > 0) {
        printf("best_state_terms:");
        for (int i = 0; i < nobjs; i++) {
            const ObjTerm *t = &objs[i];
            if (t->kind == OBJ_POS16) {
                printf(" $%04X:$%04X=%u", t->a1, t->a2,
                       ((unsigned)best_st.ram[t->a1] << 8) | best_st.ram[t->a2]);
            } else if (t->kind == OBJ_REL16) {
                int p1 = ((int)best_st.ram[t->a1] << 8) | best_st.ram[t->a2];
                int p2 = ((int)best_st.ram[t->a3] << 8) | best_st.ram[t->a4];
                printf(" rel=$%04X:$%04X-$%04X:$%04X=%d", t->a1, t->a2, t->a3, t->a4, p1 - p2);
            } else if (t->kind == OBJ_COUNT_NZ) {
                int c = 0;
                for (uint16_t k = 0; k < t->a2; k++) if (best_st.ram[t->a1 + k]) c++;
                printf(" nz($%04X:%u)=%d", t->a1, t->a2, c);
            } else {
                printf(" $%04X=$%02X", t->a1, best_st.ram[t->a1]);
            }
        }
        printf("\n");
    }

    if (save_best) {
        size_t full_len = start_step + (size_t)best_depth;
        uint8_t *fp1 = (uint8_t *)malloc(full_len > 0 ? full_len : 1);
        uint8_t *fp2 = (uint8_t *)malloc(full_len > 0 ? full_len : 1);
        for (size_t i = 0; i < start_step; i++) {
            fp1[i] = base_pad ? base_mv.frames[i].pad1 : 0;
            fp2[i] = base_pad ? base_mv.frames[i].pad2 : 0;
        }
        for (int d = 0; d < best_depth; d++) {
            fp1[start_step + (size_t)d] = best_p1[d];
            fp2[start_step + (size_t)d] = best_p2[d];
        }
        if (det_write_step_pad(save_best, fp1, fp2, full_len) == 0) {
            printf("saved_best: %s (len=%zu)\n", save_best, full_len);
        }
        free(fp1);
        free(fp2);
    }

    char bsbuf[512];
    det_safety_counts_format(&ctx.scounts, bsbuf, sizeof(bsbuf));
    printf("safety_counts: %s\n", bsbuf);

    pthread_mutex_destroy(&ctx.hit_mu);
    for (int i = 0; i < width; i++) {
        free(cur[i].hist_p1); free(cur[i].hist_p2);
        free(nxt[i].hist_p1); free(nxt[i].hist_p2);
    }
    free(cur); free(nxt); free(cands);
    free(best_p1); free(best_p2);
    if (base_pad) pad_free(&base_mv);
    return 0;
}

/* ============================================================================
 * SUBCOMMAND 4: replay (verify witness + write-PC attribution)
 * ============================================================================ */

static int cmd_replay(int argc, char **argv) {
    if (argc < 3) {
        fprintf(stderr, "usage: lift-attack replay ROM PAD [--dump-step S] [--dump-addrs A1,A2,...]\n"
                        "       [--trace-step S] [--trace-watch A1,A2,...] [DET_OPTS]\n");
        return 2;
    }
    const char *rom_path = argv[1];
    const char *pad_path = argv[2];
    long dump_step = -1;
    long trace_step = -1;
    uint16_t dump_addrs[64];
    int ndump = 0;
    uint16_t trace_addrs[64];
    int ntrace = 0;

    DetectorConfig det;
    det_config_init(&det);

    for (int i = 3; i < argc; i++) {
        int rc = parse_detector_opt(argc, argv, i, &det);
        if (rc == -1) return 2;
        if (rc >= 0) { i += rc; continue; }

        if (strcmp(argv[i], "--dump-step") == 0 && i + 1 < argc) {
            dump_step = strtol(argv[++i], NULL, 10);
        } else if (strcmp(argv[i], "--trace-step") == 0 && i + 1 < argc) {
            trace_step = strtol(argv[++i], NULL, 10);
        } else if (strcmp(argv[i], "--dump-addrs") == 0 && i + 1 < argc) {
            char copy[512];
            snprintf(copy, sizeof(copy), "%s", argv[++i]);
            char *p = copy;
            while (*p) {
                char *c = strchr(p, ',');
                if (c) *c = '\0';
                uint16_t a = 0;
                if (parse_hex16_cli(p, &a) != 0) { fprintf(stderr, "bad addr '%s'\n", p); return 2; }
                if (ndump < 64) dump_addrs[ndump++] = (uint16_t)(a & 0x7FFu);
                if (!c) break;
                p = c + 1;
            }
        } else if (strcmp(argv[i], "--trace-watch") == 0 && i + 1 < argc) {
            char copy[512];
            snprintf(copy, sizeof(copy), "%s", argv[++i]);
            char *p = copy;
            while (*p) {
                char *c = strchr(p, ',');
                if (c) *c = '\0';
                uint16_t a = 0;
                if (parse_hex16_cli(p, &a) != 0) { fprintf(stderr, "bad addr '%s'\n", p); return 2; }
                if (ntrace < 64) trace_addrs[ntrace++] = (uint16_t)(a & 0x7FFu);
                if (!c) break;
                p = c + 1;
            }
        } else {
            fprintf(stderr, "unknown option '%s'\n", argv[i]);
            return 2;
        }
    }

    LiftRom lrom;
    GapRom grom;
    if (load_both_roms(rom_path, &lrom, &grom) != 0) return 1;

    PadMovie mv;
    char err[256];
    if (pad_load(pad_path, &mv, err, sizeof(err)) != 0) {
        fprintf(stderr, "pad_load: %s\n", err);
        return 1;
    }

    LiftConfig lcfg = lift_default_config();
    lcfg.sp_min = det.sp_min;
    lcfg.sp_max = det.sp_max;
    LiftState st;
    SafetyResult sres0;
    SafetyCounts scounts;
    memset(&scounts, 0, sizeof(scounts));
    LiftError e = safety_init(&lrom, &lcfg, &st, &sres0);
    det_safety_counts_add(&scounts, sres0.violations);
    if (e != LIFT_OK) {
        fprintf(stderr, "lift_init failed: %s\n", lift_error_name(e));
        pad_free(&mv);
        return 1;
    }

    int hits = 0;
    uint8_t min_sp = sres0.min_sp, max_sp = sres0.max_sp;
    for (size_t s = 0; s < mv.count; s++) {
        LiftState prev = st;
        SafetyResult sres;
        e = safety_step(&lrom, &st, mv.frames[s].pad1, mv.frames[s].pad2,
                        det.sp_min, det.sp_max, &sres);
        det_safety_counts_add(&scounts, sres.violations);
        if (sres.min_sp < min_sp) min_sp = sres.min_sp;
        if (sres.max_sp > max_sp) max_sp = sres.max_sp;

        if ((long)s == trace_step && ntrace > 0) {
            GapState gst;
            lift_to_gap_state(&prev, &gst);
            GapWriteEvent evs[MAX_ATTR_EVENTS];
            GapWatch w;
            memset(&w, 0, sizeof(w));
            w.events = evs;
            w.cap = MAX_ATTR_EVENTS;
            for (int k = 0; k < ntrace; k++) gap_watch_add(&w, trace_addrs[k]);
            gap_step(&grom, &gst, mv.frames[s].pad1, mv.frames[s].pad2, &w, 500000u);
            printf("TRACE step=%zu events=%zu:", s, w.count);
            for (size_t k = 0; k < w.count; k++) {
                printf(" $%04X:$%04X(%02X->%02X)", evs[k].pc, evs[k].addr, evs[k].old_val, evs[k].new_val);
            }
            printf("\n");
        }

        DetectorHit hit;
        if (det_check_step(&lrom, &det, &prev, &st, mv.frames[s].pad1, mv.frames[s].pad2,
                           e, NULL, &sres, &hit)) {
            det_attribute_hit(&lrom, &grom, &det, &prev, mv.frames[s].pad1, mv.frames[s].pad2, &hit);
            char wbuf[512];
            det_format_writes(&hit, wbuf, sizeof(wbuf));
            printf("REPLAY_HIT step=%zu kind=%s err=%s addr=$%04X($%04X) %02X->%02X delta=%d "
                   "sp=[$%02X,$%02X] err_pc=$%04X op=$%02X writes=[%s]\n",
                   s, det_kind_name(hit.kind), lift_error_name(hit.lift_err),
                   hit.addr, hit.addr2, hit.old_val, hit.new_val, hit.delta,
                   hit.step_info.min_sp, hit.step_info.max_sp,
                   hit.step_info.err_pc, hit.step_info.err_opcode, wbuf);
            hits++;
        }

        if ((long)s == dump_step && ndump > 0) {
            printf("DUMP step=%zu:", s);
            for (int k = 0; k < ndump; k++) {
                printf(" $%04X=%02X", dump_addrs[k], st.ram[dump_addrs[k]]);
            }
            printf("\n");
        }
        if (e != LIFT_OK) break;
    }

    printf("replay_done: steps=%zu sp=[$%02X,$%02X] hits=%d final_hash=%016llx\n",
           mv.count, min_sp, max_sp, hits, (unsigned long long)lift_state_hash(&st));
    char rsbuf[512];
    det_safety_counts_format(&scounts, rsbuf, sizeof(rsbuf));
    printf("safety_counts: %s\n", rsbuf);
    pad_free(&mv);
    return 0;
}

int main(int argc, char **argv) {
    if (argc < 2) {
        fprintf(stderr, "usage: lift-attack <baseline|fuzz|beam|replay|novel> ...\n");
        return 2;
    }
    if (strcmp(argv[1], "baseline") == 0) return cmd_baseline(argc - 1, argv + 1);
    if (strcmp(argv[1], "fuzz") == 0)     return cmd_fuzz(argc - 1, argv + 1);
    if (strcmp(argv[1], "beam") == 0)     return cmd_beam(argc - 1, argv + 1);
    if (strcmp(argv[1], "replay") == 0)   return cmd_replay(argc - 1, argv + 1);
    if (strcmp(argv[1], "novel") == 0)    return cmd_novel(argc - 1, argv + 1);
    fprintf(stderr, "unknown subcommand '%s'\n", argv[1]);
    return 2;
}
