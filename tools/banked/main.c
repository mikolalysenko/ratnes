/*
 * banked: runs a game on the machine of banked.h.
 *
 *   banked run ROM [--pads FILE] [--steps N] [--lag FILE] [--trace FILE] [--until ADDR=VAL[,ADDR=VAL..]]
 *              [--ram FILE] [--wram FILE] [--dump FILE] [--peek ADDR[,ADDR..]] [--log N] [--hit-row N] [--hit-col N] [--miss-tile HEX]
 *              [--cover FILE] [--writers FILE] [--watch LO-HI] [--allow-ram-code] [--plain-loop]
 *              [--save FILE] [--load FILE --first N] [--stop-frame N]
 *
 * FILE of --pads has one line for each console frame: two hexadecimal bytes, controller 1 and 2, with
 * A in bit 0, then B, Select, Start, Up, Down, Left, Right. Frame 0 is the first frame after power-on.
 * --first N says which frame the first step reads; by default the tool counts the reset routine's frames.
 * --lag FILE lists the frames in which the console ran no handler, as recorded from an emulator; without
 * it the tool uses its own cycle count, which leaves out the DMC's DMA and so can be wrong by a frame.
 * --trace FILE holds 2,048 bytes for each console frame (the CPU's RAM at the start of vertical blank);
 * every step is compared with it and the first difference is reported. The trace also decides how many
 * frames a step took, where the tool's own count is off by one or two; --write-lag FILE writes the
 * frames without a handler of their own, for later runs with --lag. --show-late lists these steps.
 * --save writes the tool's whole state after the last step (its own bytes, for the same build only) and
 * --load goes on from there; --first then names the frame of the next step, which the tool prints.
 * Addresses are hexadecimal; $0000-$07FF and $6000-$7FFF can be named.
 */
#include "banked.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static BkRom rom;
static uint32_t g_step, g_frame;

static uint8_t at(const BkState *s, unsigned a) { return a < 0x2000 ? s->ram[a & 0x7FF] : a >= 0x6000 && a < 0x8000 ? s->wram[a - 0x6000] : 0; }

static uint8_t *slurp(const char *p, size_t *n) {
    FILE *f = fopen(p, "rb");
    if (!f) { fprintf(stderr, "banked: cannot open %s\n", p); exit(2); }
    fseek(f, 0, SEEK_END);
    long k = ftell(f);
    rewind(f);
    uint8_t *b = calloc((size_t)k + 1, 1);
    if (!b || fread(b, 1, (size_t)k, f) != (size_t)k) { fprintf(stderr, "banked: cannot read %s\n", p); exit(2); }
    fclose(f);
    *n = (size_t)k;
    return b;
}

static void show_place(FILE *f, uint32_t p) {
    if (p < rom.prg_len) {
        uint32_t b = p / 0x4000u, last = rom.prg_len / 0x4000u - 1u;
        fprintf(f, "%02X:%04X", b, (b == last ? 0xC000u : 0x8000u) + (p & 0x3FFFu));
    } else if (p >= BK_PHYS_RAM) fprintf(f, "ram:%04X", p - BK_PHYS_RAM);
    else fprintf(f, "wram:%04X", p - BK_PHYS_WRAM + 0x6000u);
}

static void on_watch(void *user, const BkState *s, uint16_t pc, uint16_t addr, uint8_t old, uint8_t val) {
    (void)user;
    printf("watch step %u frame %u ", g_step, g_frame);
    show_place(stdout, bk_phys(&rom, s, pc));
    printf(" writes %04X: %02X -> %02X  (a=%02X x=%02X y=%02X)\n", addr, old, val, s->a, s->x, s->y);
}

/* What the console did in a step, found by matching a trace. */
typedef struct { uint32_t took; int cut; } How;

static const uint8_t *g_trace;
static size_t g_ntrace;
static const uint8_t (*g_pads)[2];
static uint32_t g_npads;

static int same(const BkState *s, uint32_t frame) {
    size_t off = (size_t)frame * BK_RAM;
    return off + BK_RAM <= g_ntrace && !memcmp(g_trace + off, s->ram, BK_RAM);
}

static BkError step_at(BkRun *r, BkState *s, uint32_t frame, int cut) {
    r->cut = cut;
    r->pads = &g_pads[frame < g_npads ? frame : g_npads];
    r->npads = frame < g_npads ? g_npads - frame : 0;
    return bk_step(&rom, r, s, 0, 0);
}

/* Finds a way for the step at `frame` to agree with the trace: a handler that ran to its end and then
 * matches a sample, or one that was cut, after which the next steps match. Returns the number of steps
 * that `how` describes, or 0. `r` must be quiet (no tables, no watch). */
static int match(const BkRun *r, const BkState *s, uint32_t frame, int depth, How *how) {
    static const int TRY[] = {0, 1, -1, 2, -2};
    BkRun q = *r;
    BkState t = *s;
    if (step_at(&q, &t, frame, BK_CUT_NEVER)) return 0;
    uint32_t took = q.frames;
    for (unsigned i = 0; i < 5; i++) {
        int k = (int)took + TRY[i];
        if (k >= 1 && same(&t, frame + (uint32_t)k - 1u)) { how[0] = (How){(uint32_t)k, BK_CUT_NEVER}; return 1; }
    }
    if (depth == 0) return 0;
    for (int cut = 0; cut <= 3; cut++) {
        q = *r;
        t = *s;
        if (step_at(&q, &t, frame, cut) || !q.was_cut) continue;
        for (uint32_t k = took > 1 ? took - 1 : 1; k <= took; k++) {
            q.late = 0;
            int n = match(&q, &t, frame + k, depth - 1, how + 1);
            if (n) { how[0] = (How){k, cut}; return n + 1; }
        }
    }
    return 0;
}

static const char *opt(int argc, char **argv, const char *name) {
    for (int i = 3; i + 1 < argc; i++) if (!strcmp(argv[i], name)) return argv[i + 1];
    return NULL;
}
static int has(int argc, char **argv, const char *name) {
    for (int i = 3; i < argc; i++) if (!strcmp(argv[i], name)) return 1;
    return 0;
}

static void tables(const BkRun *r, const char *cover, const char *writers) {
    if (cover) {
        FILE *f = fopen(cover, "w");
        for (uint32_t p = 0; p < BK_PHYS_SIZE; p++) if (r->exec[p]) { show_place(f, p); fprintf(f, " %u\n", r->exec[p]); }
        fclose(f);
    }
    if (writers) {
        FILE *f = fopen(writers, "w");
        for (uint32_t p = 0; p < BK_PHYS_SIZE; p++) if (r->wr_n[p]) { show_place(f, p); fprintf(f, " %04X-%04X %u\n", r->wr_lo[p], r->wr_hi[p], r->wr_n[p]); }
        fclose(f);
    }
}

int main(int argc, char **argv) {
    if (argc < 3 || strcmp(argv[1], "run")) { fprintf(stderr, "usage: banked run ROM [options]; see main.c\n"); return 2; }
    char err[128];
    if (bk_load(argv[2], &rom, err, sizeof err)) { fprintf(stderr, "banked: %s\n", err); return 2; }

    const char *o;
    static uint8_t pads[1 << 20][2];
    static uint8_t lag[1 << 20];
    uint32_t npads = 0;
    if ((o = opt(argc, argv, "--pads"))) {
        FILE *f = fopen(o, "r");
        unsigned a, b;
        if (!f) { fprintf(stderr, "banked: cannot open %s\n", o); return 2; }
        while (npads < (1u << 20) && fscanf(f, "%x %x", &a, &b) == 2) { pads[npads][0] = (uint8_t)a; pads[npads][1] = (uint8_t)b; npads++; }
        fclose(f);
    }
    int own_lag = 1;
    if ((o = opt(argc, argv, "--lag"))) {
        FILE *f = fopen(o, "r");
        unsigned a;
        if (!f) { fprintf(stderr, "banked: cannot open %s\n", o); return 2; }
        while (fscanf(f, "%u", &a) == 1) if (a < (1u << 20)) lag[a] = 1;
        fclose(f);
        own_lag = 0;
    }
    size_t ntrace = 0, n;
    uint8_t *trace = (o = opt(argc, argv, "--trace")) ? slurp(o, &ntrace) : NULL;
    uint8_t *ram = (o = opt(argc, argv, "--ram")) ? slurp(o, &n) : NULL;
    if (ram && n != BK_RAM) { fprintf(stderr, "banked: --ram needs 2048 bytes\n"); return 2; }
    uint8_t *wram = (o = opt(argc, argv, "--wram")) ? slurp(o, &n) : NULL;
    if (wram && n != BK_WRAM) { fprintf(stderr, "banked: --wram needs 8192 bytes\n"); return 2; }
    uint32_t steps = (o = opt(argc, argv, "--steps")) ? (uint32_t)strtoul(o, 0, 10) : npads ? npads : 600;
    uint32_t every = (o = opt(argc, argv, "--log")) ? (uint32_t)strtoul(o, 0, 10) : 0;
    uint32_t frame = (o = opt(argc, argv, "--first")) ? (uint32_t)strtoul(o, 0, 10) : 0;

    unsigned peek[64], npeek = 0, ua[8], uv[8], nu = 0;
    if ((o = opt(argc, argv, "--peek"))) for (char *q = (char *)o; *q && npeek < 64;) { peek[npeek++] = (unsigned)strtoul(q, &q, 16); if (*q == ',') q++; else break; }
    if ((o = opt(argc, argv, "--until"))) for (char *q = (char *)o; *q && nu < 8;) { ua[nu] = (unsigned)strtoul(q, &q, 16); if (*q != '=') break; uv[nu++] = (unsigned)strtoul(q + 1, &q, 16); if (*q == ',') q++; else break; }

    BkRun r;
    bk_run_default(&r);
    if ((o = opt(argc, argv, "--hit-row"))) r.hit_row = (uint32_t)strtoul(o, 0, 10);
    if ((o = opt(argc, argv, "--hit-col"))) r.hit_col = (uint32_t)strtoul(o, 0, 10);
    if ((o = opt(argc, argv, "--miss-tile"))) r.miss_tile = (int)strtoul(o, 0, 16);
    r.plain_loop = (uint8_t)has(argc, argv, "--plain-loop");
    r.allow_ram_code = (uint8_t)has(argc, argv, "--allow-ram-code");
    const char *cover = opt(argc, argv, "--cover"), *writers = opt(argc, argv, "--writers");
    if (cover) r.exec = calloc(BK_PHYS_SIZE, 4);
    if (writers) { r.wr_lo = calloc(BK_PHYS_SIZE, 2); r.wr_hi = calloc(BK_PHYS_SIZE, 2); r.wr_n = calloc(BK_PHYS_SIZE, 4); }
    if ((o = opt(argc, argv, "--watch"))) {
        char *q;
        r.watch_lo = (uint16_t)strtoul(o, &q, 16);
        r.watch_hi = *q == '-' ? (uint16_t)strtoul(q + 1, 0, 16) : r.watch_lo;
        r.watch = on_watch;
    }

    static BkState s;
    BkError e = bk_init(&rom, &r, &s, ram, wram);
    printf("init: %s, %llu instructions, idle at %04X, s=%02X\n", bk_error(e), (unsigned long long)r.instrs, e ? r.err_pc : s.idle_pc, s.s);
    if (e) return 1;
    if (!frame) frame = r.frames + 1u;
    if ((o = opt(argc, argv, "--load"))) {
        uint8_t *b = slurp(o, &n);
        if (n != sizeof s) { fprintf(stderr, "banked: --load needs a state of this build\n"); return 2; }
        memcpy(&s, b, sizeof s);
        free(b);
    }
    uint32_t stop = (o = opt(argc, argv, "--stop-frame")) ? (uint32_t)strtoul(o, 0, 10) : 0xFFFFFFFFu;
    printf("first step: frame %u (%llu cycles from power-on to the idle loop)\n", frame, (unsigned long long)r.cycles);
    unsigned long long instrs = 0, cycles = 0, lags = 0, fixes = 0, cuts = 0;
    How how[8];
    int nhow = 0, ihow = 0;
    g_trace = trace;
    g_ntrace = ntrace;
    g_pads = (const uint8_t (*)[2])pads;
    g_npads = npads;
    FILE *lagf = (o = opt(argc, argv, "--write-lag")) ? fopen(o, "w") : NULL;
    uint8_t min_s = 0xFF;
    int rc = 0;
    /* frame = the console frame whose vertical blank starts the next step */
    for (g_step = 1; g_step <= steps && frame < stop; g_step++) {
        g_frame = frame;
        int cut = BK_CUT_OWN;
        uint32_t forced = 0;
        if (trace) {
            if (((size_t)frame + 3u) * BK_RAM > ntrace) { printf("trace ends: every step up to frame %u is equal\n", frame - 1); break; }
            if (!nhow) {
                BkRun q = r;
                q.exec = q.wr_n = NULL;
                q.watch = NULL;
                nhow = match(&q, &s, frame, 3, how);
                ihow = 0;
                if (!nhow) {
                    printf("no match for step %u at frame %u\n", g_step, frame);
                    step_at(&q, &s, frame, BK_CUT_NEVER);
                    const uint8_t *t = trace + (size_t)(frame + q.frames - 1u) * BK_RAM;
                    for (unsigned i = 0, n1 = 0; i < BK_RAM && n1 < 24; i++) if (t[i] != s.ram[i]) { printf(" %04X:%02X/%02X", i, t[i], s.ram[i]); n1++; }
                    printf("  (console/here)\n");
                    rc = 1;
                    break;
                }
            }
            cut = how[ihow].cut;
            forced = how[ihow].took;
            if (++ihow == nhow) nhow = 0;
        }
        e = step_at(&r, &s, frame, cut);
        if (trace) r.late = 0;
        instrs += r.instrs;
        cycles += r.cycles;
        if (r.min_s < min_s) min_s = r.min_s;
        if (e) { printf("stop: %s at step %u, frame %u, pc %04X, %04X\n", bk_error(e), g_step, frame, r.err_pc, r.err_addr); rc = 1; break; }
        uint32_t took = r.frames;
        if (r.was_cut) { cuts++; if (every) printf("nested: step %u was cut at %04X in frame %u\n", g_step, s.pc, frame); }
        if (!own_lag) { took = 1; while (frame + took < (1u << 20) && lag[frame + took]) took++; }
        if (trace) {
            if (forced != took) {
                fixes++;
                if (has(argc, argv, "--show-late")) printf("late: step %u frame %u took %u, own count %u with %llu cycles\n", g_step, frame, forced, took, (unsigned long long)r.cycles);
            }
            took = forced;
        }
        for (uint32_t i = 1; i < took && lagf; i++) fprintf(lagf, "%u\n", frame + i);
        lags += took - 1;
        /* The RAM after this step is the console's at the end of the last frame that the step used. */
        frame += took;
        if (every && g_step % every == 0) {
            printf("step %u frame %u:", g_step, frame - 1);
            for (unsigned i = 0; i < npeek; i++) printf(" %04X=%02X", peek[i], at(&s, peek[i]));
            printf(" cycles %llu\n", (unsigned long long)r.cycles);
        }
        unsigned ok = nu > 0;
        for (unsigned i = 0; i < nu; i++) ok &= at(&s, ua[i]) == uv[i];
        if (ok) { printf("reached at step %u, frame %u\n", g_step, frame - 1); break; }
    }
    printf("end: step %u, frame %u, lag frames %llu, nested handlers %llu, instructions %llu, cycles %llu, lowest s %02X\n", g_step > steps ? steps : g_step, frame - 1, lags, cuts, instrs, cycles, min_s);
#ifdef BK_TRANSLATED
    printf("translated code: %llu of these instructions\n", (unsigned long long)r.in_blocks);
#endif
    if (trace) printf("the trace changed the length of %llu steps\n", fixes);
    if (lagf) fclose(lagf);
    if (npeek && !every) { for (unsigned i = 0; i < npeek; i++) printf(" %04X=%02X", peek[i], at(&s, peek[i])); printf("\n"); }
    if ((o = opt(argc, argv, "--save"))) { FILE *f = fopen(o, "wb"); fwrite(&s, sizeof s, 1, f); fclose(f); printf("saved: the next step is at frame %u\n", frame); }
    if ((o = opt(argc, argv, "--dump"))) { FILE *f = fopen(o, "wb"); fwrite(s.ram, 1, BK_RAM, f); fwrite(s.wram, 1, BK_WRAM, f); fclose(f); }
    tables(&r, cover, writers);
    return rc;
}
