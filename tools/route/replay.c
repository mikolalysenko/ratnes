/*
 * replay: plays a file of controller inputs on machine.h. The way to compare it with `ratnes`.
 *
 *   replay ROM.bin PADS [--dot-offset N] [--get-first 0|1] [--trace OUT] [--compare TRACE] [--cover OUT] [--repeat N] [--show N]
 *          [--forks N] [--hand FILE] [--carried OUT] [--once OUT] [--ways FILE [--then ROM.bin]]
 *
 * ROM.bin is lift.py's; PADS has one line a frame, "p1 p2" in hex, A in bit 0 to Right in bit 7. A trace
 * has 2,048 bytes of RAM a frame, as `ratnes` has them at the start of each vertical blank. --compare ends
 * with status 1 at the first frame that differs. --forks tries N other pads in every frame, once as a
 * whole frame and once from where the pads are latched, and ends with status 1 if the machines differ.
 * With RT_PLAIN the run begins after the frames of a --hand file (beam.c), not at power-on.
 * --carried: a byte for each place from 0 to 7FFF, 1 if a frame has read there what an earlier one wrote.
 * --once: which places a frame passes once, as three numbers for each: in how many frames it did, in how many it passed
 *          more often, and where in the frame that was, on average, in thousandths of the frame's instructions.
 * --ways: from the end of PADS, or from --hand, plays every way in FILE ("way", then two hex numbers for each frame), on
 * the program --then if that is given. --cover and --carried then speak of these ways alone. --cover adds up how often
 * each place of the program ran.
 */
#define RT_LATE
#define RT_COUNT
#ifdef COVER
#define RT_COVER
#define RT_TRACK
#endif
#include "machine.h"

#include "host.h"
#include <stdio.h>
#include <stdlib.h>

static RtRom rom;
static u32 cover[4u * RT_PRG]; /* by the 8 KiB slot it was seen in, then by place */

static void sample(const Ctx *c, u8 out[2048]) {
    memcpy(out, c->s->ram, 2048);
    for (u32 i = c->late; i > 0; i--) out[c->late_at[i - 1u]] = c->late_old[i - 1u];
}

static size_t split, unread, whole; /* frames by what became of the fork */
static u32 forks_agree(const RtState *from, unsigned n, u32 *seed) {
    static RtState mid, a, b;
    Ctx c, d;
    memset(&c, 0, sizeof c);
    mid = *from;
    rt_context(&c, &rom, &mid, 0, 0);
    c.fork = 1;
    rt_begin(&c);
    const u32 e = rt_go(&c);
    if (e == RT_NO_FORK) { whole++; return 1; }
    if (e == RT_FORKED) split++; else if (e == RT_OK) unread++;
    for (unsigned i = 0; i < n; i++) {
        *seed = *seed * 1664525u + 1013904223u;
        const u32 p1 = *seed >> 24, p2 = *seed >> 16 & 255u;
        memset(&d, 0, sizeof d);
        a = *from;
        rt_context(&d, &rom, &a, p1, p2);
        const u32 as_one = rt_frame(&d);
        b = mid;
        if (e == RT_FORKED) { d = c; d.s = &b; rt_choose(&d, p1, p2); }
        if (as_one != (e == RT_FORKED ? rt_go(&d) : e)) return 0;
        if (as_one) continue; /* with these pads the machine doesn't know how it goes on */
        if (e != RT_FORKED) { a.shift[0] = b.shift[0]; a.shift[1] = b.shift[1]; } /* latched but not yet let go, at most */
        if (memcmp(&a, &b, sizeof a)) return 0;
    }
    return 1;
}

static u32 wrote[0x8000];
static u8 carried[0x8000], ignored[0x8000];
static const char *carried_to, *once_to;
#ifdef COVER
static u32 once[4u * RT_PRG][3];
#endif
static int save_cover(const char *path, int status) {
    if (carried_to) {
        FILE *g = fopen(carried_to, "wb");
        if (!g || fwrite(carried, sizeof carried, 1, g) != 1 || fclose(g)) { fprintf(stderr, "cannot write %s\n", carried_to); return 2; }
    }
#ifdef COVER
    if (once_to) {
        for (size_t i = 0; i < 4u * RT_PRG; i++) if (once[i][0]) once[i][2] /= once[i][0];
        FILE *g = fopen(once_to, "wb");
        if (!g || fwrite(once, sizeof once, 1, g) != 1 || fclose(g)) { fprintf(stderr, "cannot write %s\n", once_to); return 2; }
    }
#endif
    if (!path) return status;
    FILE *f = fopen(path, "wb");
    if (!f || fwrite(cover, 4, 4u * RT_PRG, f) != 4u * RT_PRG || fclose(f)) { fprintf(stderr, "cannot write %s\n", path); return 2; }
    return status;
}

/* The ways of --ways: where each begins, in frames. Threads take them one after another. */
static u8 (*way)[2];
static size_t *way_at, ways_n, next_way;
static u32 unmodelled; /* where a way stopped at something that the machine leaves out */
static const RtState *ways_from;
static void *play_some(void *arg) {
    (void)arg;
    u32 *cover_ = calloc(4u * RT_PRG, 4), *wrote_ = calloc(0x8000, 4);
    u8 *carried_ = calloc(0x8000, 1);
    if (!cover_ || !wrote_ || !carried_) exit(2);
#ifdef COVER
    /* Only a card needs the per-frame order of instruction visits. */
    u32 (*once_)[3] = NULL, *path = NULL;
    u8 *times = NULL;
    if (once_to) {
        once_ = calloc(4u * RT_PRG, sizeof *once_);
        path = malloc(RT_PATH * sizeof *path);
        times = calloc(4u * RT_PRG, 1);
        if (!once_ || !path || !times) exit(2);
    }
#endif
    for (size_t k; (k = __atomic_fetch_add(&next_way, 1, __ATOMIC_RELAXED)) < ways_n; ) {
        RtState s = *ways_from;
        Ctx c;
        memset(&c, 0, sizeof c);
        memset(wrote_, 0, 4 * 0x8000);
#ifdef COVER
        c.cover = cover_;
        c.wrote = wrote_;
        c.carried = carried_;
        c.path = path;
#endif
        for (size_t i = way_at[k]; i < way_at[k + 1]; i++) {
#ifdef COVER
            c.now = (u32)(i - way_at[k]) + 1u;
            c.path_n = 0;
#endif
            rt_context(&c, &rom, &s, way[i][0], way[i][1]);
            const u32 e = rt_frame(&c);
            if (e == RT_UNMODELLED || e == RT_PC_OPEN) __atomic_store_n(&unmodelled, c.err_at | 1u << 31, __ATOMIC_RELAXED);
            if (e) break;
#ifdef COVER
            if (!once_to) continue;
            for (size_t j = 0; j < c.path_n; j++) if (times[path[j]] < 2) times[path[j]]++;
            for (size_t j = 0; j < c.path_n; j++) {
                u32 *const o = once_[path[j]];
                if (times[path[j]] == 1) { o[0]++; o[2] += (u32)(1000 * j / c.path_n); } else if (times[path[j]]) o[1]++;
                times[path[j]] = 0;
            }
#endif
        }
    }
    static RtMutex one = RT_MUTEX_INIT;
    rt_lock(&one);
    for (size_t i = 0; i < 4u * RT_PRG; i++) cover[i] += cover_[i];
    for (size_t i = 0; i < 0x8000; i++) carried[i] |= carried_[i];
#ifdef COVER
    if (once_to) for (size_t i = 0; i < 4u * RT_PRG; i++) for (u32 j = 0; j < 3u; j++) once[i][j] += once_[i][j];
#endif
    rt_unlock(&one);
#ifdef COVER
    free(once_); free(path); free(times);
#endif
    free(cover_); free(wrote_); free(carried_);
    return 0;
}
static int play_ways(const char *path, const char *then, const RtState *from, const char *cov) {
    enum { MOST = 1u << 24, WAYS = 1u << 16, THREADS = 64 };
    FILE *f;
    if (then) {
        if (!(f = fopen(then, "rb")) || fread(&rom, sizeof rom, 1, f) != 1) { fprintf(stderr, "cannot read %s\n", then); return 2; }
        fclose(f);
    }
    way = malloc(2u * (size_t)MOST);
    way_at = malloc((WAYS + 1u) * sizeof *way_at);
    if (!way || !way_at || !(f = fopen(path, "r"))) { fprintf(stderr, "cannot read %s\n", path); return 2; }
    char line[64];
    size_t n = 0;
    while (fgets(line, sizeof line, f)) {
        unsigned p1, p2;
        if (!strncmp(line, "way", 3)) { if (ways_n == WAYS) break; way_at[ways_n++] = n; }
        else if (ways_n && n < MOST && sscanf(line, "%x %x", &p1, &p2) == 2) { way[n][0] = (u8)p1; way[n++][1] = (u8)p2; }
    }
    fclose(f);
    way_at[ways_n] = n;
    ways_from = from;
    RtThread t[THREADS];
    long k = rt_processors();
    if (k < 1) k = 1;
    if (k > THREADS) k = THREADS;
    if ((size_t)k > ways_n) k = (long)ways_n;
    for (long i = 0; i < k; i++) if (rt_start(&t[i], play_some, 0)) exit(2);
    for (long i = 0; i < k; i++) rt_join(t[i]);
    if (unmodelled) printf("a way ends at %04X, which the machine leaves out\n", unmodelled & 0xFFFFu);
    return save_cover(cov, 0);
}

static double now(void) { return rt_cpu_seconds(); }

int main(int argc, char **argv) {
    const char *trace = 0, *compare = 0, *cov = 0, *then = 0, *hand = 0;
    const char *ways = 0;
    unsigned dot = RT_DOT_OFFSET, get = RT_GET_FIRST, repeat = 1, show = 12, forks = 0;
    if (argc < 3) { fprintf(stderr, "usage: replay ROM.bin PADS [options]; see replay.c\n"); return 2; }
    for (int i = 3; i + 1 < argc; i += 2) {
        if (!strcmp(argv[i], "--dot-offset")) dot = (unsigned)atoi(argv[i + 1]);
        else if (!strcmp(argv[i], "--get-first")) get = (unsigned)atoi(argv[i + 1]);
        else if (!strcmp(argv[i], "--trace")) trace = argv[i + 1];
        else if (!strcmp(argv[i], "--compare")) compare = argv[i + 1];
        else if (!strcmp(argv[i], "--cover")) cov = argv[i + 1];
        else if (!strcmp(argv[i], "--repeat")) repeat = (unsigned)atoi(argv[i + 1]);
        else if (!strcmp(argv[i], "--then")) then = argv[i + 1];
        else if (!strcmp(argv[i], "--carried")) carried_to = argv[i + 1];
        else if (!strcmp(argv[i], "--once")) once_to = argv[i + 1];
        else if (!strcmp(argv[i], "--hand")) hand = argv[i + 1];
        else if (!strcmp(argv[i], "--ways")) ways = argv[i + 1];
        else if (!strcmp(argv[i], "--forks")) forks = (unsigned)atoi(argv[i + 1]);
        else if (!strcmp(argv[i], "--show")) show = (unsigned)atoi(argv[i + 1]);
        else { fprintf(stderr, "bad option %s\n", argv[i]); return 2; }
    }
    FILE *f = fopen(argv[1], "rb");
    if (!f || fread(&rom, sizeof rom, 1, f) != 1) { fprintf(stderr, "cannot read %s\n", argv[1]); return 2; }
    fclose(f);
    FILE *in = fopen(argv[2], "r"), *out = trace ? fopen(trace, "wb") : 0, *ref = compare ? fopen(compare, "rb") : 0;
    if (!in || (trace && !out) || (compare && !ref)) { fprintf(stderr, "cannot open a file\n"); return 2; }
    size_t n = 0, room = 1u << 20;
    u8 (*pads)[2] = malloc(room * 2u);
    unsigned p1, p2;
    while (n < room && fscanf(in, "%x %x", &p1, &p2) == 2) { pads[n][0] = (u8)p1; pads[n++][1] = (u8)p2; }
    static RtState s;
    Ctx c;
    memset(&c, 0, sizeof c);
#ifdef COVER
    c.cover = cover;
#endif
#if RT_PLAIN
    static u8 given[RT_HAND + 1];
    if (!hand || !(f = fopen(hand, "rb")) || !rt_hand_in(&s, given, fread(given, 1, sizeof given, f))) { fprintf(stderr, "no --hand file for this game\n"); return 2; }
    fclose(f);
    (void)dot; (void)get;
#endif
    const RtState first = s;
    u32 seed = 1;
    double began = now();
    size_t same = 0, frames = 0;
    for (unsigned r = 0; r < repeat; r++) for (size_t i = 0; i < n; i++) {
        u32 e;
#ifdef COVER
        c.cover = ways ? 0 : cover;
        c.now = (u32)i + 1u;
        c.wrote = wrote;
        c.carried = ways ? ignored : carried;
#endif
        if (forks && (i || RT_PLAIN) && !forks_agree(&s, forks, &seed)) { printf("frame %zu: a fork differs\n", i); return 1; }
        if (i == 0 && RT_PLAIN) s = first;
#if !RT_PLAIN
        if (i == 0) e = rt_init(&c, &rom, &s, 0, dot, get);
        else
#endif
        { rt_context(&c, &rom, &s, pads[i][0], pads[i][1]); e = rt_frame(&c); }
        if (e) { printf("frame %zu: error %u at %08X\n", i, e, c.err_at); if (out) fclose(out); return save_cover(cov, 3); }
        frames++;
        u8 have[2048], want[2048];
        if (out || ref) sample(&c, have);
        if (out) fwrite(have, 1, 2048, out);
        if (!ref) continue;
        if (fread(want, 1, 2048, ref) != 2048) { ref = 0; continue; }
        if (!memcmp(have, want, 2048)) { same++; continue; }
        unsigned bad = 0;
        printf("frame %zu differs (pc %04X):", i, s.pc);
        for (int k = 0; k < 2048; k++) if (have[k] != want[k] && bad++ < show) printf(" %04X=%02X/%02X", k, have[k], want[k]);
        printf(" (%u bytes, mine/theirs)\n", bad);
        return 1;
    }
    if (ways) return play_ways(ways, then, &s, cov);
    double sec = now() - began;
    printf("%zu frames, %.0f a second of processor time, %.0f instructions a frame, %.1f %% of them translated", frames, (double)frames / sec, (double)c.instrs / (double)frames, c.instrs ? 100.0 * (double)c.inside / (double)c.instrs : 0.0);
    if (compare) printf(", %zu frames equal", same);
    if (forks) printf(", forked in %zu, no pad read in %zu, read too early in %zu", split, unread, whole);
    printf("\n");
    return save_cover(cov, 0);
}
