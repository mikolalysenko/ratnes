/*
 * reduce: which calls can a search leave out? Built by route.py with the goal.h of one question.
 *
 *   reduce ROM.bin START.pads RUNS FRAMES SEED PAD,PAD,.. bold|safe THREADS WAYS < CALLS
 *
 * With RT_PLAIN, START is a file of beam --hand. CALLS has the place of a JSR on each line, in the order to try
 * them. A call is replaced by three NOPs. It stays out if every run still shows the same: `safe` compares all
 * memory that the question doesn't ignore, `bold` only its score, goal, dead and niche. There are RUNS random ways
 * to press the pads, FRAMES long from the end of START, and those in the file WAYS: "way N", then two hex numbers
 * for each frame. The first N frames of such a way are played on the whole program, and only the rest is compared.
 * "test" instead of "way N": the way is played from its start when all calls have been tried. If it comes out wrong, it
 * becomes a way like the others, up to a second after the fault, and the calls that are out are tried again on it, for up
 * to ROUNDS_ times. If one of them has to come back, the calls that it leads to are tried in its place.
 *
 * A call matters only to the runs that come past it, so only those are played again.
 *
 * With RT_PLAIN and `bold` slice.h then looks for single instructions that can go, but not with RT_CLOCK, where the time
 * that they take counts. Its result is played on the runs and the tests in the same way.
 *
 * Prints the places it has tried, each with 1 if the call can go and 0 if it has to stay, then "= PLACE BYTE" for each
 * byte of the program that is another now, and on stderr the instructions a frame before and after.
 *
 * That is a test and no proof. Whatever a search finds with a reduced program is played on the whole one.
 */
#define RT_COUNT
#define RT_COVER
#if RT_PLAIN && !RT_CLOCK
#define RT_SLICE
#endif
#include "machine.h"
#ifdef RT_SLICE /* slice.h wants to know what the question looks at */
static u32 slice_saw(u32 at);
#define RAM_AT(a) s->ram[slice_saw((a) & 0x7FFu)]
#if RT_WRAM
#define WRAM_AT(a) s->wram[slice_saw(0x6000u | ((a) & (RT_WRAM - 1u))) & (RT_WRAM - 1u)]
#else
#define WRAM_AT(a) 0u
#endif
#endif
#include "layer.h"

#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>

#define CALLS_ 4096u
#define RUNS_ 65536u
#define WAYS_ (1u << 24)
#define ROUNDS_ 40u

static RtRom rom;
static RtState begin;
static u16 pads[256], *way;
static u32 inputs, runs, bold, threads;
/* A run: where its inputs are, how many, and how many of them come before the comparison; the state after those;
 * the instructions it took, takes on trial and took in the whole program; and whether it is played now. */
typedef struct { size_t at, n, before; RtState from; u64 took, takes, whole; u8 now; } Run;
static Run *run;
static u32 calls[CALLS_], calls_n;
enum { HIDDEN, OUT, NEEDED }; /* a call: no run has come to it, it is left out, or it was tried and has to stay */
static u8 how[CALLS_];
static Run *test; /* `takes` is then the frame of the first fault */
static u32 tests, next_test;
static RtRom entire;
static u8 *past, *passes; /* [run * CALLS_ + call]: does the run come past the call; the same for the program on trial */
static u64 *want;
static u32 next_run, failed;

/* What a frame shows, or 0 when the run ends there. */
static u64 seen(const RtState *s, u32 pad, u32 e) {
    if (e) return 2;
    if (seek_dead(s, pad)) return 0;
    if (bold) return (u64)(u32)seek_score(s, pad) << 32 | (seek_niche(s, pad) & 0xFFFFu) << 8 | (seek_goal(s, pad) ? 4u : 0u) | 1u;
    u32 key[2];
    Child c;
    judge(s, pad, 0, &c);
    memcpy(key, c.key, 8);
    /* The score and the niche may look at memory that doesn't count for the key. */
    return ((((u64)key[1] << 32 | key[0]) ^ ((u64)(u32)c.score << 32 | c.info)) * 0x9E3779B185EBCA87ull) | 1u;
}

/* A run ends before a frame that the whole program gives up, for example because its work doesn't fit into a frame. A
 * shorter program may well finish it. The search takes out such ways itself. */
static void *play(void *arg) {
    const int learn = arg != 0;
    u32 *cover = calloc(4u * RT_PRG, 4);
    if (!cover) exit(2);
    for (;;) {
        const u32 r = __atomic_fetch_add(&next_run, 1, __ATOMIC_RELAXED);
        if (r >= runs || __atomic_load_n(&failed, __ATOMIC_RELAXED)) break;
        if (!learn && !run[r].now) continue;
        Ctx c;
        memset(&c, 0, sizeof c);
        RtState s = learn ? begin : run[r].from;
        const size_t first = run[r].at + run[r].before, end = run[r].at + run[r].n;
        u64 started = 0;
        for (size_t f = learn ? run[r].at : first; f < end; f++) {
            if (f == first) { run[r].from = s; started = c.instrs; c.cover = cover; }
            const u32 pad = way[f];
            rt_context(&c, &rom, &s, pad & 255u, pad >> 8);
            const u32 e = rt_frame(&c);
            seek_on(&s, pad);
            const u64 v = seen(&s, pad, e);
            if (learn) want[f] = v;
            if (learn && v == 2) {
                run[r].n = f - run[r].at; want[f] = 0;
                if (f <= first) { run[r].before = 0; run[r].from = begin; started = 0; }
                break;
            } else if (v != want[f]) { __atomic_store_n(&failed, 1, __ATOMIC_RELAXED); break; }
            if (!v || v == 2) break;
        }
        run[r].takes = c.instrs - started;
        for (u32 k = 0; k < calls_n; k++) {
            u32 n = 0;
            for (u32 q = 0; q < 4u; q++) { n |= cover[q * RT_PRG + calls[k]]; cover[q * RT_PRG + calls[k]] = 0; }
            passes[(size_t)r * CALLS_ + k] = n != 0;
        }
    }
    free(cover);
    return 0;
}
/* The whole program and the reduced one side by side, on the tests. */
static void *check(void *arg) {
    (void)arg;
    for (;;) {
        const u32 r = __atomic_fetch_add(&next_test, 1, __ATOMIC_RELAXED);
        if (r >= tests) return 0;
        Ctx c, d;
        memset(&c, 0, sizeof c); memset(&d, 0, sizeof d);
        RtState s = begin, t = begin;
        test[r].takes = test[r].n;
        for (size_t f = 0; f < test[r].n; f++) {
            const u32 pad = way[test[r].at + f];
            rt_context(&c, &entire, &s, pad & 255u, pad >> 8);
            rt_context(&d, &rom, &t, pad & 255u, pad >> 8);
            const u32 e = rt_frame(&c), g = rt_frame(&d);
            seek_on(&s, pad); seek_on(&t, pad);
            const u64 v = seen(&s, pad, e);
            if (v == 2) break;
            if (v != seen(&t, pad, g)) { test[r].takes = f; break; }
            if (!v) break;
        }
    }
}
/* Moves up to 8 of the tests that come out wrong to the runs, those with the earliest faults. 0 if all are right. */
static u32 learn_more(void) {
    pthread_t t[256];
    u32 took = 0;
    next_test = 0;
    for (u32 i = 0; i < threads; i++) if (pthread_create(&t[i], 0, check, 0)) exit(2);
    for (u32 i = 0; i < threads; i++) pthread_join(t[i], 0);
    while (took < 8u && runs < RUNS_) {
        u32 k = tests;
        for (u32 r = 0; r < tests; r++) if (test[r].takes < test[r].n && (k == tests || test[r].takes < test[k].takes)) k = r;
        if (k == tests) break;
        run[runs] = test[k];
        run[runs].before = 0;
        if (test[k].takes + 60u < test[k].n) run[runs].n = test[k].takes + 60u;
        runs++; took++;
        test[k].takes = test[k].n;
    }
    return took;
}
/* Plays the runs that are marked; or all from number `from` on, to learn what is wanted. */
static int same(int learn, u32 from) {
    pthread_t t[256];
    next_run = from; failed = 0;
    for (u32 i = 0; i < threads; i++) if (pthread_create(&t[i], 0, play, learn ? &rom : 0)) exit(2);
    for (u32 i = 0; i < threads; i++) pthread_join(t[i], 0);
    return !failed;
}
static void keep(void) {
    for (u32 r = 0; r < runs; r++) if (run[r].now) { run[r].took = run[r].takes; memcpy(past + (size_t)r * CALLS_, passes + (size_t)r * CALLS_, calls_n); }
}
static void leave_out(u32 at) { rom.prg[at] = rom.prg[at + 1u] = rom.prg[at + 2u] = 0xEAu; }
static void put_back(u32 at) { memcpy(&rom.prg[at], &entire.prg[at], 3); }
static u64 all(void) { u64 n = 0; for (u32 r = 0; r < runs; r++) n += run[r].took; return n; }

/* Leaves call k out if all is still well with the runs from number `from` on that come past it. */
static void try_without(u32 k, u32 from) {
    u64 took = 0, takes = 0;
    u32 some = 0;
    for (u32 r = 0; r < runs; r++) { run[r].now = r >= from && past[(size_t)r * CALLS_ + k]; if (run[r].now) { some = 1; took += run[r].took; } }
    if (!some) { if (how[k] == OUT) leave_out(calls[k]); return; }
    leave_out(calls[k]);
    const int ok = same(0, 0);
    for (u32 r = 0; r < runs; r++) if (run[r].now) takes += run[r].takes;
    if (ok && takes <= took) { how[k] = OUT; keep(); }
    else { how[k] = NEEDED; put_back(calls[k]); }
}

#ifdef RT_SLICE
#include "slice.h"
#endif

int main(int argc, char **argv) {
    if (argc != 10) { fprintf(stderr, "usage: see reduce.c\n"); return 2; }
    FILE *f = fopen(argv[1], "rb");
    if (!f || fread(&rom, sizeof rom, 1, f) != 1 || !(f = fopen(argv[2], "r"))) { fprintf(stderr, "reduce: cannot read a file\n"); return 2; }
    runs = (u32)atoi(argv[3]);
    const u32 frames = (u32)atoi(argv[4]);
    u32 seed = (u32)atoi(argv[5]);
    for (char *t = strtok(argv[6], ","); t && inputs < 256; t = strtok(0, ",")) pads[inputs++] = (u16)strtoul(t, 0, 16);
    bold = !strcmp(argv[7], "bold");
    threads = (u32)atoi(argv[8]);
    if (!inputs || !runs || runs > 1024u || !frames || frames > 4096u || !threads || threads > 256) return 2;
    Ctx c;
    unsigned a, b;
#if RT_PLAIN
    static u8 given[RT_HAND + 1];
    if (!rt_hand_in(&begin, given, fread(given, 1, sizeof given, f))) { fprintf(stderr, "reduce: the start is not for this game\n"); return 2; }
    (void)c; (void)a; (void)b;
#else
    memset(&c, 0, sizeof c); /* no counters yet */
    if (rt_init(&c, &rom, &begin, 0, RT_DOT_OFFSET, RT_GET_FIRST)) return 2;
    for (int first = 1; fscanf(f, "%x %x", &a, &b) == 2; first = 0) if (!first) { rt_context(&c, &rom, &begin, a, b); if (rt_frame(&c)) { fprintf(stderr, "reduce: the start stops\n"); return 2; } }
#endif
    while (calls_n < CALLS_ && scanf("%u", &calls[calls_n]) == 1) if (calls[calls_n] + 3u <= RT_PRG && rom.prg[calls[calls_n]] == 0x20u) calls_n++;
    size_t n = 0;
    way = malloc(2u * (size_t)WAYS_);
    run = malloc(RUNS_ * sizeof *run);
    if (!way || !run) return 2;
    for (u32 r = 0; r < runs; r++) {
        u32 left = 0, pad = 0;
        run[r].at = n; run[r].n = frames; run[r].before = 0;
        for (u32 i = 0; i < frames; i++, left--) {
            if (!left) { seed = seed * 1664525u + 1013904223u; pad = pads[(seed >> 8) % inputs]; seed = seed * 1664525u + 1013904223u; left = 1u + (seed >> 12) % (seed >> 28 < 8u ? 6u : 40u); }
            way[n++] = (u16)pad;
        }
    }
    if (!(f = fopen(argv[9], "r"))) { fprintf(stderr, "reduce: cannot read the ways\n"); return 2; }
    char line[64];
    test = malloc(RUNS_ * sizeof *test);
    Run *to = 0;
    while (fgets(line, sizeof line, f)) {
        unsigned x, y;
        const int is_test = !strncmp(line, "test", 4);
        if (is_test || !strncmp(line, "way", 3)) {
            if ((is_test ? tests : runs) == RUNS_) break;
            to = is_test ? &test[tests++] : &run[runs++];
            to->at = n; to->n = 0; to->before = is_test ? 0 : strtoull(line + 3, 0, 10);
        } else if (to && n < WAYS_ && sscanf(line, "%x %x", &x, &y) == 2) { way[n++] = (u16)(x | y << 8); to->n++; }
    }
    fclose(f);
    want = calloc(n, 8);
    entire = rom;
    past = calloc(RUNS_, CALLS_); passes = calloc(RUNS_, CALLS_);
    if (!want || !past || !passes) return 2;
#ifdef RT_SLICE
    static RtRom unsliced;
    u32 left_out = 0;
    u64 sliced = 0;
#endif
    u32 round_ = 0, known = 0; /* the runs before `known` are right with the calls that are out now */
    for (;; round_++) {
        for (u32 r = known; r < runs; r++) if (run[r].before >= run[r].n) run[r].before = 0;
        /* What is wanted of the new runs, from the whole program. Then the calls that are out are tried again, on them. */
        rom = entire;
        same(1, known);
        for (u32 r = 0; r < runs; r++) run[r].now = r >= known;
        keep();
        for (u32 r = known; r < runs; r++) run[r].whole = run[r].took;
        for (u32 k = 0; k < calls_n; k++) if (how[k] == OUT) try_without(k, known);
        for (u32 r = 0; r < runs; r++) run[r].now = 1;
        if (!same(0, 0)) {
            if (!known) { fprintf(stderr, "reduce: the program reads its own calls as data\n"); return 2; }
            known = 0; /* with some calls back in, an earlier run is wrong: everything again */
            memset(how, HIDDEN, sizeof how);
            continue;
        }
        keep();
        /* A call that came back may lead to others, which nobody has tried. */
        for (u32 k = 0; k < calls_n; k++) if (how[k] == HIDDEN) try_without(k, 0);
        known = runs;
#ifdef RT_SLICE
        if (bold && !RT_RAM_CODE && !getenv("ROUTE_NO_SLICE")) {
            unsliced = rom;
            left_out = slice();
            for (u32 r = 0; r < runs; r++) run[r].now = 1;
            if (!same(0, 0)) { fprintf(stderr, "reduce: single instructions can't be left out here\n"); if (getenv("ROUTE_SLICE_WRONG")) where_wrong(&unsliced); rom = unsliced; left_out = 0; }
            sliced = 0;
            for (u32 r = 0; r < runs; r++) sliced += run[r].takes;
        }
#endif
        if (!tests || round_ >= ROUNDS_ || !learn_more()) break;
    }
    u64 before = 0;
    size_t played = 0;
    for (u32 r = 0; r < runs; r++) { before += run[r].whole; for (size_t i = run[r].before; i < run[r].n; i++) played += want[run[r].at + i] != 0; }
    u32 out = 0, tried = 0;
    for (u32 k = 0; k < calls_n; k++) if (how[k] != HIDDEN) { printf("%u %d\n", calls[k], how[k] == OUT); tried++; out += how[k] == OUT; }
    fprintf(stderr, "%u of %u calls can be left out: %.0f instructions a frame instead of %.0f, over %zu frames of %u runs and %u tests, in %u rounds\n",
            out, tried, (double)all() / (double)played, (double)before / (double)played, played, runs, tests, round_ + 1u);
#ifdef RT_SLICE
    if (left_out) fprintf(stderr, "%u single instructions can be left out too: %.0f instructions a frame\n", left_out, (double)sliced / (double)played);
#endif
    for (u32 p = 0; p < RT_PRG; p++) if (rom.prg[p] != entire.prg[p]) printf("= %u %u\n", p, rom.prg[p]);
    return 0;
}
