/*
 * main.c — Command-line front end for tools/lift/exact.
 *
 * Subcommands:
 *   run          Run a ROM with optional .pad input, policy, init-ram, and .ramtrace.gz comparison
 *   policy-check Run a step-pad sequence under 5 oracle policies and verify RAM invariance
 *   bench        Measure steps/sec (with and without state copies) and instructions/step
 *   analyze      Measure live-in RAM bytes and dynamic taint closure R across one or more step-pad runs
 *   buttons      Test all 65,536 (pad1, pad2) combinations at every step of a run (multi-threaded)
 *   bfs          Exact and budget-pruned breadth-first search from a start step
 */

#include "bfs.h"
#include "instr.h"
#include "lift.h"
#include "pad.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

static double now_sec(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec * 1e-9;
}

static int cmp_u64(const void *a, const void *b) {
    uint64_t x = *(const uint64_t *)a;
    uint64_t y = *(const uint64_t *)b;
    return (x > y) - (x < y);
}

static int cmp_u32(const void *a, const void *b) {
    uint32_t x = *(const uint32_t *)a;
    uint32_t y = *(const uint32_t *)b;
    return (x > y) - (x < y);
}

static void format_pad_byte(uint8_t v, char out[9]) {
    static const char chars[8] = {'R', 'L', 'D', 'U', 'T', 'S', 'B', 'A'};
    static const uint8_t bits[8] = {0x80u, 0x40u, 0x20u, 0x10u, 0x08u, 0x04u, 0x02u, 0x01u};
    for (int i = 0; i < 8; i++) out[i] = (v & bits[i]) ? chars[i] : '.';
    out[8] = '\0';
}

/* Parse hex byte list "addr=val,addr=val,..." into init_ram[2048]. */
static int parse_init_ram(const char *spec, uint8_t ram[LIFT_RAM_SIZE]) {
    memset(ram, 0, LIFT_RAM_SIZE);
    if (!spec || !*spec) return 0;
    const char *p = spec;
    while (*p) {
        char *end = NULL;
        unsigned long addr = strtoul(p, &end, 16);
        if (!end || *end != '=' || addr >= LIFT_RAM_SIZE) return -1;
        p = end + 1;
        unsigned long val = strtoul(p, &end, 16);
        if (!end || val > 0xFFu) return -1;
        ram[addr] = (uint8_t)val;
        p = end;
        if (*p == ',') p++;
        else if (*p != '\0') return -1;
    }
    return 0;
}

static int load_mask_spec_or_file(const char *spec, Bitset2048 *out) {
    if (strcmp(spec, "all") == 0) {
        for (int i = 0; i < 32; i++) out->w[i] = ~0ULL;
        return 0;
    }
    if (spec[0] == '@') {
        FILE *f = fopen(spec + 1, "r");
        if (!f) return -1;
        fseek(f, 0, SEEK_END);
        long sz = ftell(f);
        rewind(f);
        char *buf = (char *)malloc((size_t)sz + 1);
        if (!buf) { fclose(f); return -1; }
        size_t got = fread(buf, 1, (size_t)sz, f);
        buf[got] = '\0';
        fclose(f);
        int rc = bs_parse_list(buf, out);
        free(buf);
        return rc;
    }
    return bs_parse_list(spec, out);
}

/* ==================== cmd_run ==================== */

static int cmd_run(int argc, char **argv) {
    if (argc < 1) {
        fprintf(stderr, "usage: lift-exact run ROM [--pad FILE] [--steps N] [--policy NAME]\n"
                        "                      [--compare TRACE.ramtrace.gz] [--pad-offset D]\n"
                        "                      [--write-step-pads FILE] [--sp-min HEX] [--sp-max HEX]\n"
                        "                      [--init-ram SPEC] [--joy-open-bus HEX] [--no-side-conds]\n"
                        "                      [--no-chr-2007] [--continue-on-diff] [--dump-ram]\n");
        return 2;
    }
    const char *rom_path = argv[0];
    const char *pad_path = NULL;
    const char *trace_path = NULL;
    const char *step_pads_out = NULL;
    const char *init_ram_spec = NULL;
    size_t max_steps = 0;
    int pad_offset = 0;
    int pad_offset_set = 0;
    int dump_ram = 0;
    int continue_on_diff = 0;

    LiftConfig cfg = lift_default_config();
    uint8_t init_ram_buf[LIFT_RAM_SIZE];

    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--pad") == 0 && i + 1 < argc) pad_path = argv[++i];
        else if (strcmp(argv[i], "--steps") == 0 && i + 1 < argc) max_steps = (size_t)strtoull(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--policy") == 0 && i + 1 < argc) {
            if (lift_parse_policy(argv[++i], &cfg.policy) != 0) {
                fprintf(stderr, "unknown policy '%s'\n", argv[i]);
                return 2;
            }
        } else if (strcmp(argv[i], "--seed") == 0 && i + 1 < argc) cfg.seed = strtoull(argv[++i], NULL, 0);
        else if (strcmp(argv[i], "--compare") == 0 && i + 1 < argc) trace_path = argv[++i];
        else if (strcmp(argv[i], "--write-step-pads") == 0 && i + 1 < argc) step_pads_out = argv[++i];
        else if (strcmp(argv[i], "--pad-offset") == 0 && i + 1 < argc) {
            pad_offset = atoi(argv[++i]);
            pad_offset_set = 1;
        } else if (strcmp(argv[i], "--sp-min") == 0 && i + 1 < argc) cfg.sp_min = (uint8_t)strtoul(argv[++i], NULL, 16);
        else if (strcmp(argv[i], "--sp-max") == 0 && i + 1 < argc) cfg.sp_max = (uint8_t)strtoul(argv[++i], NULL, 16);
        else if (strcmp(argv[i], "--joy-open-bus") == 0 && i + 1 < argc) cfg.joy_open_bus = (uint8_t)strtoul(argv[++i], NULL, 16);
        else if (strcmp(argv[i], "--init-ram") == 0 && i + 1 < argc) init_ram_spec = argv[++i];
        else if (strcmp(argv[i], "--no-side-conds") == 0) cfg.check_side_conds = 0;
        else if (strcmp(argv[i], "--no-chr-2007") == 0) cfg.chr_2007 = 0;
        else if (strcmp(argv[i], "--continue-on-diff") == 0) continue_on_diff = 1;
        else if (strcmp(argv[i], "--dump-ram") == 0) dump_ram = 1;
        else {
            fprintf(stderr, "unknown option '%s'\n", argv[i]);
            return 2;
        }
    }

    if (init_ram_spec) {
        if (parse_init_ram(init_ram_spec, init_ram_buf) != 0) {
            fprintf(stderr, "invalid --init-ram '%s'\n", init_ram_spec);
            return 2;
        }
        cfg.init_ram = init_ram_buf;
    }

    char errbuf[256];
    LiftRom rom;
    if (lift_load_rom(rom_path, &rom, errbuf, sizeof(errbuf)) != 0) {
        fprintf(stderr, "load_rom error: %s\n", errbuf);
        return 1;
    }

    PadMovie movie = {NULL, 0};
    if (pad_path) {
        if (pad_load(pad_path, &movie, errbuf, sizeof(errbuf)) != 0) {
            fprintf(stderr, "pad_load error: %s\n", errbuf);
            return 1;
        }
    }

    uint8_t *trace = NULL;
    size_t trace_frames = 0;
    if (trace_path) {
        if (ramtrace_load(trace_path, &trace, &trace_frames, errbuf, sizeof(errbuf)) != 0) {
            fprintf(stderr, "ramtrace_load error: %s\n", errbuf);
            pad_free(&movie);
            return 1;
        }
    }

    LiftState st;
    LiftStepInfo info0;
    LiftError err = lift_init(&rom, &cfg, &st, &info0);
    if (err != LIFT_OK) {
        fprintf(stderr, "init failed: %s (pc=%04X addr=%04X op=%02X)\n",
                lift_error_name(err), info0.err_pc, info0.err_addr, info0.err_opcode);
        free(trace);
        pad_free(&movie);
        return 3;
    }
    cfg.seed = info0.prng_state;

    printf("init ok: idle_pc=%04X idle_s=%02X instrs=%llu polls2002=%llu min_sp=%02X max_sp=%02X\n",
           st.idle_pc, st.idle_s, (unsigned long long)info0.instrs,
           (unsigned long long)info0.poll_2002_count, info0.min_sp, info0.max_sp);

    if (trace) {
        int init_frame = -1;
        size_t search_lim = trace_frames < 20 ? trace_frames : 20;
        for (size_t f = 0; f < search_lim; f++) {
            if (memcmp(st.ram, trace + f * LIFT_RAM_SIZE, LIFT_RAM_SIZE) == 0) {
                init_frame = (int)f;
                break;
            }
        }
        printf("init_match_frame=%d (trace_frames=%zu)\n", init_frame, trace_frames);
        if (init_frame < 0) {
            for (size_t f = 0; f < 5 && f < trace_frames; f++) {
                int nd = 0, first_a = -1;
                for (int a = 0; a < LIFT_RAM_SIZE; a++) {
                    if (st.ram[a] != trace[f * LIFT_RAM_SIZE + a]) {
                        if (first_a < 0) first_a = a;
                        nd++;
                    }
                }
                printf("  frame %zu vs init: %d diffs (first %04X: L=%02X console=%02X)\n",
                       f, nd, first_a, first_a >= 0 ? st.ram[first_a] : 0,
                       first_a >= 0 ? trace[f * LIFT_RAM_SIZE + first_a] : 0);
            }
            free(trace);
            pad_free(&movie);
            return 4;
        }

        int offset = pad_offset_set ? pad_offset : 1;
        if (!pad_offset_set && movie.count > 0) {
            int best_off = 1;
            size_t best_match = 0;
            for (int cand = -2; cand <= 2; cand++) {
                LiftState tst = st;
                LiftConfig tcfg = cfg;
                size_t tf = (size_t)init_frame;
                size_t matched = 0;
                while (tf + 1 < trace_frames && matched < 200) {
                    long pidx = (long)tf + cand;
                    uint8_t p1 = (pidx >= 0 && (size_t)pidx < movie.count) ? movie.frames[pidx].pad1 : 0;
                    uint8_t p2 = (pidx >= 0 && (size_t)pidx < movie.count) ? movie.frames[pidx].pad2 : 0;
                    if (lift_step(&rom, &tcfg, &tst, p1, p2, NULL) != LIFT_OK) break;
                    if (memcmp(tst.ram, trace + (tf + 1) * LIFT_RAM_SIZE, LIFT_RAM_SIZE) == 0) {
                        tf++; matched++;
                    } else if (tf + 2 < trace_frames &&
                               memcmp(tst.ram, trace + (tf + 2) * LIFT_RAM_SIZE, LIFT_RAM_SIZE) == 0) {
                        tf += 2; matched++;
                    } else if (tf + 3 < trace_frames &&
                               memcmp(tst.ram, trace + (tf + 3) * LIFT_RAM_SIZE, LIFT_RAM_SIZE) == 0) {
                        tf += 3; matched++;
                    } else {
                        break;
                    }
                }
                if (matched > best_match) {
                    best_match = matched;
                    best_off = cand;
                }
            }
            offset = best_off;
        }

        FILE *sp_fp = NULL;
        if (step_pads_out) {
            sp_fp = fopen(step_pads_out, "w");
            if (!sp_fp) {
                fprintf(stderr, "cannot open '%s' for writing\n", step_pads_out);
                free(trace);
                pad_free(&movie);
                return 1;
            }
            fprintf(sp_fp, "# step-aligned pad sequence (init_frame=%d pad_offset=%d)\n", init_frame, offset);
        }

        size_t f = (size_t)init_frame;
        size_t step_no = 0;
        size_t lag_count = 0;
        size_t lag_frames[32];
        size_t lag_recorded = 0;
        uint8_t global_min_sp = info0.min_sp;
        uint8_t global_max_sp = info0.max_sp;
        int first_diff_found = 0;
        int incomplete = 0;
        size_t steps_limit = max_steps ? max_steps : trace_frames;

        while (f + 1 < trace_frames && step_no < steps_limit) {
            long pidx = (long)f + offset;
            uint8_t p1 = (pidx >= 0 && (size_t)pidx < movie.count) ? movie.frames[pidx].pad1 : 0;
            uint8_t p2 = (pidx >= 0 && (size_t)pidx < movie.count) ? movie.frames[pidx].pad2 : 0;

            LiftStepInfo sinfo;
            err = lift_step(&rom, &cfg, &st, p1, p2, &sinfo);
            if (err != LIFT_OK) {
                fprintf(stderr, "step %zu (frame %zu) error: %s (pc=%04X addr=%04X op=%02X)\n",
                        step_no + 1, f, lift_error_name(err), sinfo.err_pc, sinfo.err_addr, sinfo.err_opcode);
                if (sp_fp) fclose(sp_fp);
                free(trace);
                pad_free(&movie);
                return 3;
            }
            cfg.seed = sinfo.prng_state;
            step_no++;
            if (sinfo.min_sp < global_min_sp) global_min_sp = sinfo.min_sp;
            if (sinfo.max_sp > global_max_sp) global_max_sp = sinfo.max_sp;

            if (sp_fp) {
                char s1[9], s2[9];
                format_pad_byte(p1, s1);
                format_pad_byte(p2, s2);
                fprintf(sp_fp, "%s|%s\n", s1, s2);
            }

            if (memcmp(st.ram, trace + (f + 1) * LIFT_RAM_SIZE, LIFT_RAM_SIZE) == 0) {
                f += 1;
            } else {
                int matched_skip = 0;
                for (size_t skip = 2; skip <= 6 && f + skip < trace_frames; skip++) {
                    if (memcmp(st.ram, trace + (f + skip) * LIFT_RAM_SIZE, LIFT_RAM_SIZE) == 0) {
                        for (size_t k = 1; k < skip; k++) {
                            lag_count++;
                            if (lag_recorded < 32) lag_frames[lag_recorded++] = f + k;
                        }
                        f += skip;
                        matched_skip = 1;
                        break;
                    }
                }
                if (!matched_skip) {
                    /* Final frame never matched; cannot observe completion within trace */
                    if (f + 2 >= trace_frames) {
                        incomplete = 1;
                        break;
                    }
                    int diff_a = -1, nd = 0;
                    for (int a = 0; a < LIFT_RAM_SIZE; a++) {
                        if (st.ram[a] != trace[(f + 1) * LIFT_RAM_SIZE + a]) {
                            if (diff_a < 0) diff_a = a;
                            nd++;
                        }
                    }
                    printf("DIFF at step %zu (frame %zu -> %zu, pad_idx=%ld p1=%02X p2=%02X): %d bytes differ; "
                           "first addr=%04X L=%02X console=%02X\n",
                           step_no, f, f + 1, pidx, p1, p2, nd, diff_a,
                           st.ram[diff_a], trace[(f + 1) * LIFT_RAM_SIZE + diff_a]);
                    first_diff_found++;
                    if (!continue_on_diff) break;
                    f += 1;
                }
            }
        }

        if (!first_diff_found && f + 1 < trace_frames) {
            incomplete = 1;
        }

        if (sp_fp) fclose(sp_fp);
        const char *status = first_diff_found ? "DIFF" : (incomplete ? "INCOMPLETE" : "MATCH");
        printf("summary: frames=%zu init_frame=%d steps=%zu pad_offset=%d lag_frames=%zu sp=[%02X,%02X] status=%s\n",
               trace_frames, init_frame, step_no, offset, lag_count,
               global_min_sp, global_max_sp, status);
        if (lag_recorded > 0) {
            printf("first_lag_frames:");
            for (size_t i = 0; i < lag_recorded; i++) printf(" %zu", lag_frames[i]);
            printf("\n");
        }
        free(trace);
        pad_free(&movie);
        return (first_diff_found || incomplete) ? 4 : 0;
    }

    /* Non-comparison run */
    size_t nsteps = max_steps ? max_steps : movie.count;
    uint8_t global_min_sp = info0.min_sp;
    uint8_t global_max_sp = info0.max_sp;
    for (size_t s = 0; s < nsteps; s++) {
        long pidx = (long)s + pad_offset;
        uint8_t p1 = (pidx >= 0 && (size_t)pidx < movie.count) ? movie.frames[pidx].pad1 : 0;
        uint8_t p2 = (pidx >= 0 && (size_t)pidx < movie.count) ? movie.frames[pidx].pad2 : 0;
        LiftStepInfo sinfo;
        err = lift_step(&rom, &cfg, &st, p1, p2, &sinfo);
        if (err != LIFT_OK) {
            fprintf(stderr, "step %zu failed: %s (pc=%04X addr=%04X op=%02X)\n",
                    s + 1, lift_error_name(err), sinfo.err_pc, sinfo.err_addr, sinfo.err_opcode);
            pad_free(&movie);
            return 3;
        }
        cfg.seed = sinfo.prng_state;
        if (sinfo.min_sp < global_min_sp) global_min_sp = sinfo.min_sp;
        if (sinfo.max_sp > global_max_sp) global_max_sp = sinfo.max_sp;
    }

    printf("ran %zu steps ok: hash=%016llx sp=[%02X,%02X]\n",
           nsteps, (unsigned long long)lift_state_hash(&st), global_min_sp, global_max_sp);
    if (dump_ram) {
        for (int i = 0; i < LIFT_RAM_SIZE; i++) {
            printf("%02x", st.ram[i]);
            if ((i & 31) == 31) printf("\n");
        }
    }
    pad_free(&movie);
    return 0;
}

/* ==================== cmd_policy_check ==================== */

static int cmd_policy_check(int argc, char **argv) {
    if (argc < 2) {
        fprintf(stderr, "usage: lift-exact policy-check ROM STEP_PAD [--pad-offset D] [--steps N] [--no-chr-2007]\n");
        return 2;
    }
    const char *rom_path = argv[0];
    const char *pad_path = argv[1];
    int pad_offset = 0;
    size_t max_steps = 0;
    uint8_t chr_2007 = 1;
    for (int i = 2; i < argc; i++) {
        if (strcmp(argv[i], "--pad-offset") == 0 && i + 1 < argc) pad_offset = atoi(argv[++i]);
        else if (strcmp(argv[i], "--steps") == 0 && i + 1 < argc) max_steps = (size_t)strtoull(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--no-chr-2007") == 0) chr_2007 = 0;
    }

    char errbuf[256];
    LiftRom rom;
    if (lift_load_rom(rom_path, &rom, errbuf, sizeof(errbuf)) != 0) {
        fprintf(stderr, "load_rom error: %s\n", errbuf);
        return 1;
    }
    PadMovie movie;
    if (pad_load(pad_path, &movie, errbuf, sizeof(errbuf)) != 0) {
        fprintf(stderr, "pad_load error: %s\n", errbuf);
        return 1;
    }

    const LiftOraclePolicy policies[5] = {
        LIFT_POLICY_ALT1, LIFT_POLICY_DELAY5, LIFT_POLICY_RANDOM,
        LIFT_POLICY_ALT1_INV, LIFT_POLICY_DELAY13
    };
    const uint8_t joy_ob[5] = { 0x00u, 0x40u, 0xFFu, 0xE0u, 0x40u };

    LiftConfig cfgs[5];
    LiftState sts[5];
    for (int p = 0; p < 5; p++) {
        cfgs[p] = lift_default_config();
        cfgs[p].policy = policies[p];
        cfgs[p].seed = 0x123456789ABCDEF0ULL ^ (uint64_t)(p * 0x9E3779B97F4A7C15ULL);
        cfgs[p].joy_open_bus = joy_ob[p];
        cfgs[p].chr_2007 = chr_2007;
        LiftStepInfo info;
        LiftError err = lift_init(&rom, &cfgs[p], &sts[p], &info);
        if (err != LIFT_OK) {
            fprintf(stderr, "policy %s init failed: %s\n", lift_policy_name(policies[p]), lift_error_name(err));
            pad_free(&movie);
            return 3;
        }
        cfgs[p].seed = info.prng_state;
    }

    uint8_t diff_mask[LIFT_RAM_SIZE];
    memset(diff_mask, 0, sizeof(diff_mask));
    size_t diff_steps = 0;
    size_t first_diff_step = 0;
    int first_diff_addr = -1;
    int first_diff_pol = -1;

    for (int p = 1; p < 5; p++) {
        if (memcmp(sts[0].ram, sts[p].ram, LIFT_RAM_SIZE) != 0) {
            for (int a = 0; a < LIFT_RAM_SIZE; a++) {
                if (sts[0].ram[a] != sts[p].ram[a]) {
                    diff_mask[a] = 1;
                    if (first_diff_addr < 0) { first_diff_step = 0; first_diff_addr = a; first_diff_pol = p; }
                }
            }
            diff_steps++;
        }
    }

    size_t nsteps = max_steps ? max_steps : movie.count;
    for (size_t s = 0; s < nsteps; s++) {
        long pidx = (long)s + pad_offset;
        uint8_t p1 = (pidx >= 0 && (size_t)pidx < movie.count) ? movie.frames[pidx].pad1 : 0;
        uint8_t p2 = (pidx >= 0 && (size_t)pidx < movie.count) ? movie.frames[pidx].pad2 : 0;
        int step_had_diff = 0;
        for (int p = 0; p < 5; p++) {
            LiftStepInfo info;
            LiftError err = lift_step(&rom, &cfgs[p], &sts[p], p1, p2, &info);
            if (err != LIFT_OK) {
                fprintf(stderr, "policy %s failed at step %zu: %s\n",
                        lift_policy_name(policies[p]), s + 1, lift_error_name(err));
                pad_free(&movie);
                return 3;
            }
            cfgs[p].seed = info.prng_state;
            if (p > 0 && memcmp(sts[0].ram, sts[p].ram, LIFT_RAM_SIZE) != 0) {
                step_had_diff = 1;
                for (int a = 0; a < LIFT_RAM_SIZE; a++) {
                    if (sts[0].ram[a] != sts[p].ram[a]) {
                        diff_mask[a] = 1;
                        if (first_diff_addr < 0) { first_diff_step = s + 1; first_diff_addr = a; first_diff_pol = p; }
                    }
                }
            }
        }
        if (step_had_diff) diff_steps++;
    }

    Bitset2048 dm;
    bs_zero(&dm);
    for (int a = 0; a < LIFT_RAM_SIZE; a++) if (diff_mask[a]) bs_set(&dm, (uint16_t)a);
    int diff_bytes = bs_popcount(&dm);

    printf("policy-check (chr_2007=%u, %zu steps, 5 policies): diff_steps=%zu diff_bytes=%d",
           chr_2007, nsteps, diff_steps, diff_bytes);
    if (diff_bytes > 0) {
        printf(" first=(step=%zu addr=%04X policy=%s) ranges=",
               first_diff_step, first_diff_addr, lift_policy_name(policies[first_diff_pol]));
        bs_print_ranges(stdout, &dm);
    }
    printf("\n");

    pad_free(&movie);
    return diff_bytes == 0 ? 0 : 4;
}

/* ==================== cmd_bench ==================== */

static int cmd_bench(int argc, char **argv) {
    if (argc < 2) {
        fprintf(stderr, "usage: lift-exact bench ROM STEP_PAD [--iters N] [--pad-offset D]\n");
        return 2;
    }
    const char *rom_path = argv[0];
    const char *pad_path = argv[1];
    int iters = 20;
    int pad_offset = 0;
    for (int i = 2; i < argc; i++) {
        if (strcmp(argv[i], "--iters") == 0 && i + 1 < argc) iters = atoi(argv[++i]);
        else if (strcmp(argv[i], "--pad-offset") == 0 && i + 1 < argc) pad_offset = atoi(argv[++i]);
    }

    char errbuf[256];
    LiftRom rom;
    if (lift_load_rom(rom_path, &rom, errbuf, sizeof(errbuf)) != 0) {
        fprintf(stderr, "load_rom error: %s\n", errbuf);
        return 1;
    }
    PadMovie movie;
    if (pad_load(pad_path, &movie, errbuf, sizeof(errbuf)) != 0) {
        fprintf(stderr, "pad_load error: %s\n", errbuf);
        return 1;
    }

    LiftConfig cfg = lift_default_config();
    LiftState init_st;
    LiftError err = lift_init(&rom, &cfg, &init_st, NULL);
    if (err != LIFT_OK) {
        fprintf(stderr, "init error: %s\n", lift_error_name(err));
        pad_free(&movie);
        return 3;
    }

    size_t nsteps = movie.count;
    uint64_t *instrs = (uint64_t *)malloc(nsteps * sizeof(uint64_t));
    LiftState st = init_st;
    uint64_t total_instrs = 0;
    for (size_t s = 0; s < nsteps; s++) {
        long pidx = (long)s + pad_offset;
        uint8_t p1 = (pidx >= 0 && (size_t)pidx < movie.count) ? movie.frames[pidx].pad1 : 0;
        uint8_t p2 = (pidx >= 0 && (size_t)pidx < movie.count) ? movie.frames[pidx].pad2 : 0;
        LiftStepInfo info;
        err = lift_step(&rom, &cfg, &st, p1, p2, &info);
        if (err != LIFT_OK) {
            fprintf(stderr, "step %zu error: %s\n", s + 1, lift_error_name(err));
            free(instrs);
            pad_free(&movie);
            return 3;
        }
        instrs[s] = info.instrs;
        total_instrs += info.instrs;
    }
    uint64_t end_hash = lift_state_hash(&st);
    qsort(instrs, nsteps, sizeof(uint64_t), cmp_u64);
    uint64_t min_i = instrs[0];
    uint64_t p25_i = instrs[nsteps / 4];
    uint64_t med_i = instrs[nsteps / 2];
    uint64_t p75_i = instrs[(nsteps * 3) / 4];
    uint64_t max_i = instrs[nsteps - 1];
    double mean_i = (double)total_instrs / (double)nsteps;
    free(instrs);

    /* Pass 2: no-copy in-place stepping */
    uint64_t sink = 0;
    double t0 = now_sec();
    for (int it = 0; it < iters; it++) {
        st = init_st;
        for (size_t s = 0; s < nsteps; s++) {
            long pidx = (long)s + pad_offset;
            uint8_t p1 = (pidx >= 0 && (size_t)pidx < movie.count) ? movie.frames[pidx].pad1 : 0;
            uint8_t p2 = (pidx >= 0 && (size_t)pidx < movie.count) ? movie.frames[pidx].pad2 : 0;
            lift_step_fast(&rom, &st, p1, p2);
        }
        sink = sink * 1315423911ULL + lift_state_hash(&st);
    }
    double dt_nocopy = now_sec() - t0;
    double sps_nocopy = (double)(nsteps * (size_t)iters) / dt_nocopy;

    /* Pass 3: copying state into a fresh arena slot at every step (simulating BFS) */
    LiftState *arena = (LiftState *)malloc((nsteps + 1) * sizeof(LiftState));
    double t2 = now_sec();
    for (int it = 0; it < iters; it++) {
        arena[0] = init_st;
        for (size_t s = 0; s < nsteps; s++) {
            long pidx = (long)s + pad_offset;
            uint8_t p1 = (pidx >= 0 && (size_t)pidx < movie.count) ? movie.frames[pidx].pad1 : 0;
            uint8_t p2 = (pidx >= 0 && (size_t)pidx < movie.count) ? movie.frames[pidx].pad2 : 0;
            memcpy(&arena[s + 1], &arena[s], sizeof(LiftState));
            lift_step_fast(&rom, &arena[s + 1], p1, p2);
        }
        sink = sink * 1315423911ULL + lift_state_hash(&arena[nsteps]);
    }
    double dt_copy = now_sec() - t2;
    double sps_copy = (double)(nsteps * (size_t)iters) / dt_copy;
    free(arena);

    printf("bench: steps=%zu iters=%d sizeof(LiftState)=%zu end_hash=%016llx sink=%016llx\n",
           nsteps, iters, sizeof(LiftState), (unsigned long long)end_hash, (unsigned long long)sink);
    printf("instrs_per_step: min=%llu p25=%llu median=%llu p75=%llu mean=%.1f max=%llu total=%llu\n",
           (unsigned long long)min_i, (unsigned long long)p25_i, (unsigned long long)med_i,
           (unsigned long long)p75_i, mean_i, (unsigned long long)max_i, (unsigned long long)total_instrs);
    printf("no_copy:   %.1f steps/sec (%.3fs, %.1f M instrs/sec)\n",
           sps_nocopy, dt_nocopy, (sps_nocopy * mean_i) / 1e6);
    printf("with_copy: %.1f steps/sec (%.3fs, %.1f M instrs/sec)\n",
           sps_copy, dt_copy, (sps_copy * mean_i) / 1e6);

    pad_free(&movie);
    return 0;
}

/* ==================== cmd_analyze ==================== */

static int cmd_analyze(int argc, char **argv) {
    if (argc < 2) {
        fprintf(stderr, "usage: lift-exact analyze ROM --seeds LIST [--no-ipdom] [--write-R FILE]\n"
                        "                          [--write-live-in FILE] STEP_PAD [STEP_PAD ...]\n");
        return 2;
    }
    const char *rom_path = argv[0];
    const char *seeds_spec = NULL;
    const char *write_R_path = NULL;
    const char *write_live_path = NULL;
    int explain_addr = -1;
    int no_ipdom = 0;
    const char *pad_files[64];
    int n_pads = 0;

    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--seeds") == 0 && i + 1 < argc) seeds_spec = argv[++i];
        else if (strcmp(argv[i], "--write-R") == 0 && i + 1 < argc) write_R_path = argv[++i];
        else if (strcmp(argv[i], "--write-live-in") == 0 && i + 1 < argc) write_live_path = argv[++i];
        else if (strcmp(argv[i], "--explain") == 0 && i + 1 < argc) explain_addr = (int)strtol(argv[++i], NULL, 16);
        else if (strcmp(argv[i], "--no-ipdom") == 0) no_ipdom = 1;
        else if (argv[i][0] == '-') {
            fprintf(stderr, "unknown option '%s'\n", argv[i]);
            return 2;
        } else if (n_pads < 64) {
            pad_files[n_pads++] = argv[i];
        }
    }
    if (!seeds_spec || n_pads == 0) {
        fprintf(stderr, "analyze requires --seeds and at least one STEP_PAD file\n");
        return 2;
    }

    Bitset2048 seeds;
    if (bs_parse_list(seeds_spec, &seeds) != 0) {
        fprintf(stderr, "invalid --seeds '%s'\n", seeds_spec);
        return 2;
    }

    char errbuf[256];
    LiftRom rom;
    if (lift_load_rom(rom_path, &rom, errbuf, sizeof(errbuf)) != 0) {
        fprintf(stderr, "load_rom error: %s\n", errbuf);
        return 1;
    }

    RomCfg *rcfg = (RomCfg *)malloc(sizeof(RomCfg));
    InstrAccum *total_acc = (InstrAccum *)malloc(sizeof(InstrAccum));
    InstrAccum *run_acc = (InstrAccum *)malloc(sizeof(InstrAccum));
    if (!rcfg || !total_acc || !run_acc) return 1;

    instr_build_cfg(&rom, rcfg);
    instr_accum_init(total_acc);

    LiftConfig cfg = lift_default_config();

    for (int r = 0; r < n_pads; r++) {
        PadMovie movie;
        if (pad_load(pad_files[r], &movie, errbuf, sizeof(errbuf)) != 0) {
            fprintf(stderr, "pad_load error: %s\n", errbuf);
            free(rcfg); free(total_acc); free(run_acc);
            return 1;
        }
        instr_accum_init(run_acc);
        LiftState st;
        if (lift_init(&rom, &cfg, &st, NULL) != LIFT_OK) {
            fprintf(stderr, "init failed on %s\n", pad_files[r]);
            pad_free(&movie);
            free(rcfg); free(total_acc); free(run_acc);
            return 3;
        }
        for (size_t s = 0; s < movie.count; s++) {
            LiftError err = instr_step(&rom, rcfg, &cfg, &st,
                                       movie.frames[s].pad1, movie.frames[s].pad2,
                                       no_ipdom, run_acc);
            if (err != LIFT_OK) {
                fprintf(stderr, "instr_step error on %s step %zu: %s\n",
                        pad_files[r], s + 1, lift_error_name(err));
                pad_free(&movie);
                free(rcfg); free(total_acc); free(run_acc);
                return 3;
            }
        }
        Bitset2048 R_run;
        instr_compute_closure(run_acc, &seeds, &R_run);
        instr_accum_merge(total_acc, run_acc);
        Bitset2048 R_cum;
        instr_compute_closure(total_acc, &seeds, &R_cum);

        printf("run %s: steps=%zu live_in=%d ever_read=%d ever_written=%d |R_run|=%d |R_cum|=%d reg_live_in=0x%02X\n",
               pad_files[r], movie.count,
               bs_popcount(&run_acc->live_in),
               bs_popcount(&run_acc->ever_read),
               bs_popcount(&run_acc->ever_written),
               bs_popcount(&R_run),
               bs_popcount(&R_cum),
               run_acc->reg_live_in_mask);
        fflush(stdout);
        pad_free(&movie);
    }

    Bitset2048 R_total, comp_live, live_outside_R;
    instr_compute_closure(total_acc, &seeds, &R_total);
    bs_zero(&comp_live);
    bs_zero(&live_outside_R);
    for (int a = 0; a < LIFT_RAM_SIZE; a++) {
        int li = bs_test(&total_acc->live_in, (uint16_t)a);
        int inR = bs_test(&R_total, (uint16_t)a);
        if (!li) bs_set(&comp_live, (uint16_t)a);
        if (li && !inR) bs_set(&live_outside_R, (uint16_t)a);
    }

    printf("\n=== UNION SUMMARY (%d runs, %llu steps, no_ipdom=%d) ===\n",
           n_pads, (unsigned long long)total_acc->total_steps, no_ipdom);
    printf("branches=%llu tainted=%llu ipdom_rejoins=%llu return_rejoins=%llu ipdom_fallbacks=%llu max_ctop=%d indirect_jumps=%llu reg_live_in=0x%02X\n",
           (unsigned long long)total_acc->total_branches,
           (unsigned long long)total_acc->tainted_branches,
           (unsigned long long)total_acc->ipdom_rejoins,
           (unsigned long long)total_acc->return_rejoins,
           (unsigned long long)total_acc->ipdom_fallbacks,
           total_acc->max_ctop,
           (unsigned long long)total_acc->indirect_jumps,
           total_acc->reg_live_in_mask);
    printf("live_in=%d  complement=%d  ever_read=%d  ever_written=%d\n",
           bs_popcount(&total_acc->live_in), bs_popcount(&comp_live),
           bs_popcount(&total_acc->ever_read), bs_popcount(&total_acc->ever_written));
    printf("complement_ranges: "); bs_print_ranges(stdout, &comp_live); printf("\n");
    printf("|R|=%d (seeds=%d)\n", bs_popcount(&R_total), bs_popcount(&seeds));
    printf("R_ranges: "); bs_print_ranges(stdout, &R_total); printf("\n");
    printf("live_in_outside_R=%d\n", bs_popcount(&live_outside_R));
    printf("live_in_outside_R_ranges: "); bs_print_ranges(stdout, &live_outside_R); printf("\n");

    if (explain_addr >= 0 && explain_addr < LIFT_RAM_SIZE) {
        /* Shortest path in dep from explain_addr -> any seed */
        int prev[LIFT_RAM_SIZE];
        int q[LIFT_RAM_SIZE];
        for (int a = 0; a < LIFT_RAM_SIZE; a++) prev[a] = -2;
        int qh = 0, qt = 0;
        prev[explain_addr] = -1;
        q[qt++] = explain_addr;
        int hit = -1;
        while (qh < qt) {
            int u = q[qh++];
            if (bs_test(&seeds, (uint16_t)u)) { hit = u; break; }
            for (int v = 0; v < LIFT_RAM_SIZE; v++) {
                if (prev[v] == -2 && bs_test(&total_acc->dep[v], (uint16_t)u)) {
                    prev[v] = u;
                    q[qt++] = v;
                }
            }
        }
        printf("explain $%04X -> seed: ", explain_addr);
        if (hit < 0) {
            printf("NO PATH\n");
        } else {
            int path[LIFT_RAM_SIZE], pn = 0;
            for (int x = hit; x != -1; x = prev[x]) path[pn++] = x;
            for (int k = pn - 1; k >= 0; k--) {
                printf("%s$%04X", k == pn - 1 ? "" : " -> ", path[k]);
            }
            printf("\n");
        }
    }

    if (write_R_path) {
        FILE *f = fopen(write_R_path, "w");
        if (f) { bs_print_ranges(f, &R_total); fprintf(f, "\n"); fclose(f); }
    }
    if (write_live_path) {
        FILE *f = fopen(write_live_path, "w");
        if (f) { bs_print_ranges(f, &total_acc->live_in); fprintf(f, "\n"); fclose(f); }
    }

    free(rcfg); free(total_acc); free(run_acc);
    return 0;
}

static void bitset_to_byte_mask(const Bitset2048 *bs, uint8_t out[LIFT_RAM_SIZE]) {
    for (int a = 0; a < LIFT_RAM_SIZE; a++) {
        out[a] = bs_test(bs, (uint16_t)a) ? 0xFFu : 0x00u;
    }
}

static int apply_mask_byte_spec(const char *spec, uint8_t mask[LIFT_RAM_SIZE]) {
    unsigned int addr = 0, val = 0;
    if (sscanf(spec, "%x:%x", &addr, &val) != 2 || addr >= LIFT_RAM_SIZE || val > 0xFFu) {
        return -1;
    }
    mask[addr] &= (uint8_t)val;
    return 0;
}

static void print_btn_stats(const char *label, const uint32_t *arr, size_t nsteps) {
    uint32_t *s = (uint32_t *)malloc(nsteps * sizeof(uint32_t));
    memcpy(s, arr, nsteps * sizeof(uint32_t));
    qsort(s, nsteps, sizeof(uint32_t), cmp_u32);
    uint64_t sum = 0;
    for (size_t i = 0; i < nsteps; i++) sum += arr[i];
    printf("%s: min=%u p25=%u median=%u p75=%u p90=%u p99=%u max=%u mean=%.2f\n",
           label, s[0], s[nsteps/4], s[nsteps/2], s[nsteps*3/4],
           s[nsteps*9/10], s[nsteps*99/100], s[nsteps-1],
           (double)sum / (double)nsteps);
    printf("histogram_%s:\n", label);
    size_t i = 0;
    while (i < nsteps) {
        size_t j = i;
        while (j < nsteps && s[j] == s[i]) j++;
        printf("  distinct=%u count=%zu (%.2f%%)\n", s[i], j - i, 100.0 * (double)(j - i) / (double)nsteps);
        i = j;
    }
    free(s);
}

/* ==================== cmd_buttons ==================== */

static int cmd_buttons(int argc, char **argv) {
    if (argc < 2) {
        fprintf(stderr, "usage: lift-exact buttons ROM STEP_PAD --key MASK_OR_@FILE [--mask-byte A:M]\n"
                        "                          [--mask2-byte A:M] [--threads N] [--max-steps N] [--write-csv FILE]\n");
        return 2;
    }
    const char *rom_path = argv[0];
    const char *pad_path = argv[1];
    const char *key_spec = "all";
    const char *csv_path = NULL;
    const char *m1_specs[32]; int nm1 = 0;
    const char *m2_specs[32]; int nm2 = 0;
    int threads = 0;
    size_t max_steps = 0;

    for (int i = 2; i < argc; i++) {
        if (strcmp(argv[i], "--key") == 0 && i + 1 < argc) key_spec = argv[++i];
        else if (strcmp(argv[i], "--mask-byte") == 0 && i + 1 < argc && nm1 < 32) m1_specs[nm1++] = argv[++i];
        else if (strcmp(argv[i], "--mask2-byte") == 0 && i + 1 < argc && nm2 < 32) m2_specs[nm2++] = argv[++i];
        else if (strcmp(argv[i], "--threads") == 0 && i + 1 < argc) threads = atoi(argv[++i]);
        else if (strcmp(argv[i], "--max-steps") == 0 && i + 1 < argc) max_steps = (size_t)strtoull(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--write-csv") == 0 && i + 1 < argc) csv_path = argv[++i];
        else { fprintf(stderr, "unknown option '%s'\n", argv[i]); return 2; }
    }

    Bitset2048 key_bs;
    if (load_mask_spec_or_file(key_spec, &key_bs) != 0) {
        fprintf(stderr, "invalid --key '%s'\n", key_spec);
        return 2;
    }
    uint8_t mask1[LIFT_RAM_SIZE], mask2[LIFT_RAM_SIZE];
    bitset_to_byte_mask(&key_bs, mask1);
    for (int i = 0; i < nm1; i++) {
        if (apply_mask_byte_spec(m1_specs[i], mask1) != 0) {
            fprintf(stderr, "invalid --mask-byte '%s'\n", m1_specs[i]);
            return 2;
        }
    }
    memcpy(mask2, mask1, sizeof(mask2));
    for (int i = 0; i < nm2; i++) {
        if (apply_mask_byte_spec(m2_specs[i], mask2) != 0) {
            fprintf(stderr, "invalid --mask2-byte '%s'\n", m2_specs[i]);
            return 2;
        }
    }

    char errbuf[256];
    LiftRom rom;
    if (lift_load_rom(rom_path, &rom, errbuf, sizeof(errbuf)) != 0) {
        fprintf(stderr, "load_rom error: %s\n", errbuf);
        return 1;
    }
    PadMovie movie;
    if (pad_load(pad_path, &movie, errbuf, sizeof(errbuf)) != 0) {
        fprintf(stderr, "pad_load error: %s\n", errbuf);
        return 1;
    }

    LiftConfig cfg = lift_default_config();
    LiftState init_st;
    if (lift_init(&rom, &cfg, &init_st, NULL) != LIFT_OK) {
        pad_free(&movie);
        return 3;
    }

    size_t nsteps = (max_steps && max_steps < movie.count) ? max_steps : movie.count;
    uint8_t *p1 = (uint8_t *)malloc(nsteps);
    uint8_t *p2 = (uint8_t *)malloc(nsteps);
    uint32_t *d65 = (uint32_t *)calloc(nsteps, sizeof(uint32_t));
    uint32_t *d256 = (uint32_t *)calloc(nsteps, sizeof(uint32_t));
    uint32_t *d2_65 = nm2 ? (uint32_t *)calloc(nsteps, sizeof(uint32_t)) : NULL;
    uint32_t *d2_256 = nm2 ? (uint32_t *)calloc(nsteps, sizeof(uint32_t)) : NULL;
    for (size_t s = 0; s < nsteps; s++) {
        p1[s] = movie.frames[s].pad1;
        p2[s] = movie.frames[s].pad2;
    }

    double t0 = now_sec();
    int rc = buttons_sweep(&rom, &init_st, p1, p2, nsteps,
                           mask1, nm2 ? mask2 : NULL, threads,
                           d65, d256, d2_65, d2_256, stderr);
    double dt = now_sec() - t0;
    if (rc != 0) {
        fprintf(stderr, "buttons_sweep failed\n");
        free(p1); free(p2); free(d65); free(d256); free(d2_65); free(d2_256); pad_free(&movie);
        return 3;
    }

    if (csv_path) {
        FILE *f = fopen(csv_path, "w");
        if (f) {
            if (nm2) fprintf(f, "step,d65536_k1,d256_k1,d65536_k2,d256_k2\n");
            else fprintf(f, "step,d65536_k1,d256_k1\n");
            for (size_t s = 0; s < nsteps; s++) {
                if (nm2) fprintf(f, "%zu,%u,%u,%u,%u\n", s + 1, d65[s], d256[s], d2_65[s], d2_256[s]);
                else fprintf(f, "%zu,%u,%u\n", s + 1, d65[s], d256[s]);
            }
            fclose(f);
        }
    }

    size_t p2_diff_k1 = 0, p2_diff_k2 = 0;
    for (size_t s = 0; s < nsteps; s++) {
        if (d65[s] != d256[s]) p2_diff_k1++;
        if (nm2 && d2_65[s] != d2_256[s]) p2_diff_k2++;
    }

    printf("buttons_sweep: steps=%zu key1_bytes=%d elapsed=%.2fs pad2_diff_k1=%zu",
           nsteps, bs_popcount(&key_bs), dt, p2_diff_k1);
    if (nm2) printf(" pad2_diff_k2=%zu", p2_diff_k2);
    printf("\n");
    print_btn_stats("k1_65536", d65, nsteps);
    print_btn_stats("k1_256", d256, nsteps);
    if (nm2) {
        print_btn_stats("k2_65536", d2_65, nsteps);
        print_btn_stats("k2_256", d2_256, nsteps);
    }

    free(p1); free(p2); free(d65); free(d256); free(d2_65); free(d2_256);
    pad_free(&movie);
    return 0;
}

/* ==================== cmd_bfs ==================== */

static int cmd_bfs(int argc, char **argv) {
    if (argc < 2) {
        fprintf(stderr, "usage: lift-exact bfs ROM STEP_PAD --start-step S --key MASK_OR_@FILE\n"
                        "                      [--mask-byte A:M] --max-depth D [--max-mem-mb M] [--threads N]\n"
                        "                      [--budget-pos HI:LO --budget-W W]\n");
        return 2;
    }
    const char *rom_path = argv[0];
    const char *pad_path = argv[1];
    size_t start_step = 0;
    const char *key_spec = "all";
    const char *m_specs[32]; int nm = 0;
    BfsConfig bcfg;
    memset(&bcfg, 0, sizeof(bcfg));
    bcfg.max_depth = 20;
    bcfg.max_mem_bytes = 2048ULL * 1024ULL * 1024ULL;
    bcfg.num_threads = 0;
    bcfg.use_budget = 0;
    bcfg.budget_W = 0;

    for (int i = 2; i < argc; i++) {
        if (strcmp(argv[i], "--start-step") == 0 && i + 1 < argc) start_step = (size_t)strtoull(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--key") == 0 && i + 1 < argc) key_spec = argv[++i];
        else if (strcmp(argv[i], "--mask-byte") == 0 && i + 1 < argc && nm < 32) m_specs[nm++] = argv[++i];
        else if (strcmp(argv[i], "--max-depth") == 0 && i + 1 < argc) bcfg.max_depth = atoi(argv[++i]);
        else if (strcmp(argv[i], "--max-mem-mb") == 0 && i + 1 < argc) bcfg.max_mem_bytes = strtoull(argv[++i], NULL, 10) * 1024ULL * 1024ULL;
        else if (strcmp(argv[i], "--threads") == 0 && i + 1 < argc) bcfg.num_threads = atoi(argv[++i]);
        else if (strcmp(argv[i], "--budget-pos") == 0 && i + 1 < argc) {
            unsigned int hi = 0, lo = 0;
            if (sscanf(argv[++i], "%x:%x", &hi, &lo) != 2 || hi >= LIFT_RAM_SIZE || lo >= LIFT_RAM_SIZE) {
                fprintf(stderr, "bad --budget-pos (expected HEX:HEX)\n");
                return 2;
            }
            bcfg.pos_hi_addr = (uint16_t)hi;
            bcfg.pos_lo_addr = (uint16_t)lo;
            bcfg.use_budget = 1;
        } else if (strcmp(argv[i], "--budget-W") == 0 && i + 1 < argc) {
            bcfg.budget_W = atoi(argv[++i]);
        } else {
            fprintf(stderr, "unknown option '%s'\n", argv[i]);
            return 2;
        }
    }

    Bitset2048 key_bs;
    if (load_mask_spec_or_file(key_spec, &key_bs) != 0) {
        fprintf(stderr, "invalid --key '%s'\n", key_spec);
        return 2;
    }
    bitset_to_byte_mask(&key_bs, bcfg.key_byte_mask);
    for (int i = 0; i < nm; i++) {
        if (apply_mask_byte_spec(m_specs[i], bcfg.key_byte_mask) != 0) {
            fprintf(stderr, "invalid --mask-byte '%s'\n", m_specs[i]);
            return 2;
        }
    }

    char errbuf[256];
    LiftRom rom;
    if (lift_load_rom(rom_path, &rom, errbuf, sizeof(errbuf)) != 0) {
        fprintf(stderr, "load_rom error: %s\n", errbuf);
        return 1;
    }
    PadMovie movie;
    if (pad_load(pad_path, &movie, errbuf, sizeof(errbuf)) != 0) {
        fprintf(stderr, "pad_load error: %s\n", errbuf);
        return 1;
    }
    if (start_step > movie.count) {
        fprintf(stderr, "start-step %zu > movie count %zu\n", start_step, movie.count);
        pad_free(&movie);
        return 2;
    }

    LiftConfig cfg = lift_default_config();
    LiftState st;
    if (lift_init(&rom, &cfg, &st, NULL) != LIFT_OK) {
        pad_free(&movie);
        return 3;
    }
    for (size_t s = 0; s < start_step; s++) {
        if (lift_step_fast(&rom, &st, movie.frames[s].pad1, movie.frames[s].pad2) != LIFT_OK) {
            pad_free(&movie);
            return 3;
        }
    }
    LiftState start_st = st;

    uint16_t *ref_pos = NULL;
    if (bcfg.use_budget) {
        ref_pos = (uint16_t *)calloc((size_t)bcfg.max_depth + 1u, sizeof(uint16_t));
        LiftState rst = start_st;
        ref_pos[0] = (uint16_t)(((uint16_t)rst.ram[bcfg.pos_hi_addr] << 8) | rst.ram[bcfg.pos_lo_addr]);
        for (int d = 1; d <= bcfg.max_depth; d++) {
            size_t idx = start_step + (size_t)(d - 1);
            uint8_t p1 = idx < movie.count ? movie.frames[idx].pad1 : 0;
            uint8_t p2 = idx < movie.count ? movie.frames[idx].pad2 : 0;
            if (lift_step_fast(&rom, &rst, p1, p2) != LIFT_OK) break;
            ref_pos[d] = (uint16_t)(((uint16_t)rst.ram[bcfg.pos_hi_addr] << 8) | rst.ram[bcfg.pos_lo_addr]);
        }
        bcfg.ref_pos = ref_pos;
    }

    int rc = bfs_run(&rom, &start_st, &bcfg, stdout);
    free(ref_pos);
    pad_free(&movie);
    return rc == 0 ? 0 : 3;
}

int main(int argc, char **argv) {
    if (argc < 2) {
        fprintf(stderr, "usage: lift-exact <run|policy-check|bench|analyze|buttons|bfs> ...\n");
        return 2;
    }
    if (strcmp(argv[1], "run") == 0) return cmd_run(argc - 2, argv + 2);
    if (strcmp(argv[1], "policy-check") == 0) return cmd_policy_check(argc - 2, argv + 2);
    if (strcmp(argv[1], "bench") == 0) return cmd_bench(argc - 2, argv + 2);
    if (strcmp(argv[1], "analyze") == 0) return cmd_analyze(argc - 2, argv + 2);
    if (strcmp(argv[1], "buttons") == 0) return cmd_buttons(argc - 2, argv + 2);
    if (strcmp(argv[1], "bfs") == 0) return cmd_bfs(argc - 2, argv + 2);
    fprintf(stderr, "unknown subcommand '%s'\n", argv[1]);
    return 2;
}
