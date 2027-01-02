/* gpu.h: layers on a graphics card, through OpenCL 1.2. Part of beam.c. The library is looked up when it is
 * asked for, so nothing has to be installed to build this. https://registry.khronos.org/OpenCL/ */
#include <dlfcn.h>
#include <stdarg.h>

typedef struct _cl_platform_id *cl_platform_id;
typedef struct _cl_device_id *cl_device_id;
typedef struct _cl_context *cl_context;
typedef struct _cl_command_queue *cl_command_queue;
typedef struct _cl_program *cl_program;
typedef struct _cl_kernel *cl_kernel;
typedef struct _cl_mem *cl_mem;
typedef struct _cl_event *cl_event;
enum { CL_GPU = 4, CL_NAME = 0x102B, CL_LITTLE = 0x1026, CL_UNITS = 0x1002, CL_LOG = 0x1183, CL_DRIVER = 0x102D, CL_SIZES = 0x1165, CL_BINARIES = 0x1166, CL_RW = 1, CL_RO = 4, CL_WAIT = 1 };

#define CL_FUNCTIONS(F) \
    F(int, GetPlatformIDs, (unsigned, cl_platform_id *, unsigned *)) \
    F(int, GetDeviceIDs, (cl_platform_id, u64, unsigned, cl_device_id *, unsigned *)) \
    F(int, GetDeviceInfo, (cl_device_id, unsigned, size_t, void *, size_t *)) \
    F(cl_context, CreateContext, (const intptr_t *, unsigned, const cl_device_id *, void (*)(const char *, const void *, size_t, void *), void *, int *)) \
    F(cl_command_queue, CreateCommandQueue, (cl_context, cl_device_id, u64, int *)) \
    F(cl_program, CreateProgramWithSource, (cl_context, unsigned, const char **, const size_t *, int *)) \
    F(int, BuildProgram, (cl_program, unsigned, const cl_device_id *, const char *, void (*)(cl_program, void *), void *)) \
    F(int, GetProgramBuildInfo, (cl_program, cl_device_id, unsigned, size_t, void *, size_t *)) \
    F(cl_kernel, CreateKernel, (cl_program, const char *, int *)) \
    F(cl_mem, CreateBuffer, (cl_context, u64, size_t, void *, int *)) \
    F(int, SetKernelArg, (cl_kernel, unsigned, size_t, const void *)) \
    F(int, EnqueueNDRangeKernel, (cl_command_queue, cl_kernel, unsigned, const size_t *, const size_t *, const size_t *, unsigned, const cl_event *, cl_event *)) \
    F(int, EnqueueWriteBuffer, (cl_command_queue, cl_mem, unsigned, size_t, size_t, const void *, unsigned, const cl_event *, cl_event *)) \
    F(int, EnqueueReadBuffer, (cl_command_queue, cl_mem, unsigned, size_t, size_t, void *, unsigned, const cl_event *, cl_event *)) \
    F(int, GetProgramInfo, (cl_program, unsigned, size_t, void *, size_t *)) \
    F(cl_program, CreateProgramWithBinary, (cl_context, unsigned, const cl_device_id *, const size_t *, const unsigned char **, int *, int *)) \
    F(int, Finish, (cl_command_queue))

typedef struct {
#define F(type, name, args) type (*name) args;
    CL_FUNCTIONS(F)
#undef F
    cl_command_queue queue;
    cl_context ctx;
    cl_kernel play, whole; /* the program to search on; the whole one, if that is a reduced one */
#define CHOOSING(F) F(clear) F(used) F(look) F(goal_at) F(claim) F(first) F(unique) F(tally) F(narrow) F(set_groups) F(next_group) F(above) F(count) F(gather)
#define F(name) cl_kernel name;
    CHOOSING(F)
#if SEEK_SHARE
#define SHARING(F) F(crowd) F(offer) F(levels) F(note)
    SHARING(F)
    cl_mem had, niche, offers; /* as in choose.cl */
    u32 full;                  /* the table of niches has no room for new ones */
#endif
#undef F
    cl_mem rom, whole_rom, pads, states, next, child, pick, came;
    cl_mem table, slot, seen, state, group, bins, won, facts;
    size_t width, chunk, slots, seen_slots, seen_n;
    u32 quota, *counts;
} Gpu;
enum { F_FRAMES, F_ERRORS, F_GOALS, F_GOAL_SCORE, F_GOAL_AT, F_TWINS, F_OLD, F_TOP, F_LEFT, F_WON, F_LOST, F_COUNT }; /* as in choose.cl */

static void cl_ok(int e, const char *what) { if (e) { fprintf(stderr, "beam: the graphics card refuses to %s (%d)\n", what, e); exit(2); } }
static cl_mem gpu_buffer(Gpu *g, cl_context ctx, u64 how, size_t bytes, const void *from) {
    int e;
    cl_mem m = g->CreateBuffer(ctx, how, bytes ? bytes : 16, 0, &e);
    cl_ok(e, "give memory: try a smaller --width");
    if (from) cl_ok(g->EnqueueWriteBuffer(g->queue, m, CL_WAIT, 0, bytes, from, 0, 0, 0), "take data");
    return m;
}

/* Runs a kernel for each of n places. how: a letter for each argument, m a buffer and u a number. */
/* A driver puts lanes together only if their number divides well: a prime number of them ran ten times slower. */
enum { EVEN = 256 };
static void gpu_run(Gpu *g, cl_kernel k, size_t n, const char *how, ...) {
    va_list a;
    int e = 0;
    va_start(a, how);
    for (unsigned i = 0; how[i]; i++) {
        if (how[i] == 'm') { cl_mem m = va_arg(a, cl_mem); e |= g->SetKernelArg(k, i, sizeof m, &m); }
        else { const u32 v = va_arg(a, u32); e |= g->SetKernelArg(k, i, 4, &v); }
    }
    va_end(a);
    cl_ok(e, "take arguments");
    const size_t rest = n % EVEN, most = n - rest;
    if (most) cl_ok(g->EnqueueNDRangeKernel(g->queue, k, 1, 0, &most, 0, 0, 0, 0), "choose");
    if (rest) cl_ok(g->EnqueueNDRangeKernel(g->queue, k, 1, &most, &rest, 0, 0, 0, 0), "choose");
}

static cl_program gpu_kept(Gpu *g, cl_context ctx, cl_device_id dev, const char *path, const char *how) {
    FILE *f = fopen(path, "rb");
    if (!f) return 0;
    fseek(f, 0, SEEK_END);
    const size_t size = (size_t)ftell(f);
    unsigned char *b = malloc(size + 1);
    rewind(f);
    const int all = fread(b, 1, size, f) == size;
    fclose(f);
    int e = 0, one = 0;
    const unsigned char *bs[1] = {b};
    cl_program p = all && size ? g->CreateProgramWithBinary(ctx, 1, &dev, &size, bs, &one, &e) : 0;
    free(b);
    return p && !e && !one && !g->BuildProgram(p, 1, &dev, how, 0, 0) ? p : 0;
}
static void gpu_keep(Gpu *g, cl_program p, const char *path) {
    size_t size = 0;
    if (g->GetProgramInfo(p, CL_SIZES, sizeof size, &size, 0) || !size) return;
    unsigned char *b = malloc(size), *bs[1] = {b};
    FILE *f = g->GetProgramInfo(p, CL_BINARIES, sizeof bs, bs, 0) ? 0 : fopen(path, "wb");
    if (f) { const size_t n = fwrite(b, 1, size, f); if (fclose(f) || n != size) remove(path); }
    free(b);
}

/* The kernels of a file with everything in it, which the environment names. */
static cl_program gpu_program(Gpu *g, cl_context ctx, cl_device_id dev, const char name[256], const char *text_of) {
    const char *path = getenv(text_of);
    FILE *f = path ? fopen(path, "rb") : 0;
    int e;
    if (!f) die("no kernel text: set ROUTE_KERNEL, and ROUTE_KERNEL_WHOLE with --whole");
    fseek(f, 0, SEEK_END);
    const size_t size = (size_t)ftell(f);
    char *text = malloc(size + 1);
    rewind(f);
    if (fread(text, 1, size, f) != size) die("cannot read the kernel text");
    text[size] = 0;
    fclose(f);
    /* A card from NVIDIA gives a lane as many registers as it can use, and then has room for few lanes at a time. The text may begin
     * with a limit: https://registry.khronos.org/OpenCL/extensions/nv/cl_nv_compiler_options.txt */
    char how[64] = "-cl-std=CL1.2";
    u32 most = 0;
    if (sscanf(text, "/* registers: %u */", &most) == 1 && most && !strncmp(name, "NVIDIA", 6)) snprintf(how, sizeof how, "-cl-std=CL1.2 -cl-nv-maxrregcount=%u", most);
    /* Apple's Metal compiler can spend over 15 minutes at kernel creation
     * on the full picture machine and on large translations. Small lifts
     * compile in seconds with optimization. Let a newer driver try it on request. */
    if (!strncmp(name, "Apple ", 6) && (size > 256 * 1024 || !strstr(text, "#define RT_PLAIN 1\n"))
        && !getenv("ROUTE_APPLE_OPT"))
        strcpy(how, "-cl-std=CL1.2 -cl-opt-disable");
    /* The text, options, card and driver all belong in the cache key. */
    char driver[256] = "", kept[4096];
    g->GetDeviceInfo(dev, CL_DRIVER, sizeof driver - 1, driver, 0);
    u64 h = 0xCBF29CE484222325ull;
    for (size_t i = 0; i < size; i++) h = (h ^ (u8)text[i]) * 0x100000001B3ull;
    for (size_t i = 0; how[i]; i++) h = (h ^ (u8)how[i]) * 0x100000001B3ull;
    for (size_t i = 0; i < 256u; i++) h = ((h ^ (u8)name[i]) * 0x100000001B3ull ^ (u8)driver[i]) * 0x100000001B3ull;
    snprintf(kept, sizeof kept, "%s.%016llx", path, (unsigned long long)h);
    cl_program p = gpu_kept(g, ctx, dev, kept, how);
    if (!p) {
        const char *texts[1] = {text};
        p = g->CreateProgramWithSource(ctx, 1, texts, &size, &e); cl_ok(e, "take the kernels");
        if (g->BuildProgram(p, 1, &dev, how, 0, 0)) {
            static char log[1 << 16];
            g->GetProgramBuildInfo(p, dev, CL_LOG, sizeof log - 1, log, 0);
            fprintf(stderr, "%.4000s\n", log);
            die("the kernels don't compile");
        }
        gpu_keep(g, p, kept);
    }
    free(text);
    return p;
}
/* The image of a game with the card's own numbers for its blocks, if the environment names one. */
static cl_mem gpu_rom(Gpu *g, cl_context ctx, const RtRom *as, const char *file_of) {
    static RtRom card;
    card = *as;
    if (getenv(file_of)) {
        FILE *f = fopen(getenv(file_of), "rb");
        if (!f || fread(&card, sizeof card, 1, f) != 1) die("cannot read the card's ROM file");
        fclose(f);
    }
    return gpu_buffer(g, ctx, CL_RO, sizeof card, &card);
}

/* `whole`: the program to search on is a reduced one, and `entire` plays the winners. */
static Gpu *gpu_open(size_t width, u32 quota, size_t seen_slots, int whole) {
    Gpu *g = calloc(1, sizeof *g);
    void *lib = dlopen("libOpenCL.so.1", RTLD_NOW);
    if (!lib) lib = dlopen("/System/Library/Frameworks/OpenCL.framework/OpenCL", RTLD_NOW);
    if (!lib) die("no OpenCL library here");
#define F(type, name, args) if (!(g->name = (type (*) args)dlsym(lib, "cl" #name))) die("the OpenCL library lacks cl" #name);
    CL_FUNCTIONS(F)
#undef F
    cl_platform_id platform[8];
    cl_device_id dev = 0;
    unsigned n = 0, one = 0;
    cl_ok(g->GetPlatformIDs(8, platform, &n), "say what it is");
    for (unsigned i = 0; i < n && i < 8 && !dev; i++) if (g->GetDeviceIDs(platform[i], CL_GPU, 1, &dev, &one)) dev = 0;
    if (!dev) die("no graphics card with OpenCL");
    char name[256] = "";
    int e, little = 0;
    g->GetDeviceInfo(dev, CL_NAME, sizeof name - 1, name, 0);
    g->GetDeviceInfo(dev, CL_LITTLE, sizeof little, &little, 0);
    if (!little) die("the graphics card has another byte order");
    cl_context ctx = g->CreateContext(0, 1, &dev, 0, 0, &e); cl_ok(e, "start");
    g->queue = g->CreateCommandQueue(ctx, dev, 0, &e); cl_ok(e, "start");
    const double t = now();
    const cl_program p = gpu_program(g, ctx, dev, name, "ROUTE_KERNEL"), all_of_it = whole ? gpu_program(g, ctx, dev, name, "ROUTE_KERNEL_WHOLE") : p;
    const double built = now();
    g->play = g->CreateKernel(p, "play_all", &e); cl_ok(e, "find a kernel");
    g->whole = g->CreateKernel(all_of_it, "play_all", &e); cl_ok(e, "find a kernel");
#define F(name) g->name = g->CreateKernel(p, #name, &e); cl_ok(e, "find a kernel");
    CHOOSING(F)
#if SEEK_SHARE
    SHARING(F)
#endif
#undef F
    fprintf(stderr, "beam: %s, kernels ready after %.1f s (built in %.1f s)\n", name, now() - t, built - t);
    g->width = width;
    /* As many states at once as keep the whole card busy: every call ends with a wait for its slowest lanes. */
    const char *chunk = getenv("ROUTE_CHUNK");
    u32 units = 1;
    g->GetDeviceInfo(dev, CL_UNITS, sizeof units, &units, 0);
    for (g->chunk = 32768; g->chunk < 4096 * (size_t)units && g->chunk < 1048576; ) g->chunk *= 2;
    if (chunk) g->chunk = strtoull(chunk, 0, 0);
    g->rom = gpu_rom(g, ctx, &rom, "ROUTE_CARD_ROM");
    g->whole_rom = whole ? gpu_rom(g, ctx, &entire, "ROUTE_CARD_ROM_WHOLE") : g->rom;
    g->pads = gpu_buffer(g, ctx, CL_RO, sizeof pads, pads);
    g->states = gpu_buffer(g, ctx, CL_RW, width * sizeof(RtState), 0);
    g->next = gpu_buffer(g, ctx, CL_RW, width * sizeof(RtState), 0);
    const size_t all = width * inputs;
    g->child = gpu_buffer(g, ctx, CL_RW, all * sizeof(Child), 0);
    g->pick = gpu_buffer(g, ctx, CL_RW, width * sizeof(Pick), 0);
    g->came = gpu_buffer(g, ctx, CL_RW, width * 4, 0);
    for (g->slots = 1024; 2 * g->slots < 3 * all; ) g->slots *= 2;
    g->table = gpu_buffer(g, ctx, CL_RW, g->slots * 16, 0);
    g->slot = gpu_buffer(g, ctx, CL_RW, all * 4, 0);
    g->state = gpu_buffer(g, ctx, CL_RW, all, 0);
    g->seen_slots = seen_slots;
    g->seen = gpu_buffer(g, ctx, CL_RW, seen_slots * 8, 0);
    g->quota = quota;
    g->group = gpu_buffer(g, ctx, CL_RW, (quota ? 65536u : 1u) * 16u, 0);
    g->bins = gpu_buffer(g, ctx, CL_RW, (quota ? 1u << 20 : 256u) * 4u, 0);
    g->won = gpu_buffer(g, ctx, CL_RW, (all / 256 + 1) * 4, 0);
    g->facts = gpu_buffer(g, ctx, CL_RW, F_COUNT * 4, 0);
    g->counts = room((all / 256 + 1) * 4);
    gpu_run(g, g->clear, seen_slots * 2, "mu", g->seen, 0u);
    gpu_run(g, g->clear, quota ? 1u << 20 : 256u, "mu", g->bins, 0u);
#if SEEK_SHARE
    g->had = gpu_buffer(g, ctx, CL_RW, HAD_SLOTS * 8ul, 0);
    g->niche = gpu_buffer(g, ctx, CL_RW, 65536u * 8u, 0);
    g->offers = gpu_buffer(g, ctx, CL_RW, (LEVELS + 1u) * 4u, 0);
    gpu_run(g, g->clear, HAD_SLOTS * 2u, "mu", g->had, 0u);
    gpu_run(g, g->clear, LEVELS + 1u, "mu", g->offers, 0u);
#endif
    return g;
}
static void gpu_put(Gpu *g, const RtState *s) { cl_ok(g->EnqueueWriteBuffer(g->queue, g->states, CL_WAIT, 0, sizeof *s, s, 0, 0, 0), "take the start"); }

/* The children of n states; or n winners again (1), on the whole program if there are two (2). */
static void gpu_play(Gpu *g, size_t n, u32 again) {
    const cl_kernel k = again == 2u ? g->whole : g->play;
    gpu_run(g, k, 0, "mmmumummmu", again == 2u ? g->whole_rom : g->rom, g->states, g->pads, inputs, g->child, again, g->pick, g->next, g->came, (u32)n);
    for (size_t at = 0; at < n; at += g->chunk) {
        const size_t some = n - at < g->chunk ? (n - at + EVEN - 1) / EVEN * EVEN : g->chunk; /* the lanes past n return at once */
        cl_ok(g->EnqueueNDRangeKernel(g->queue, k, 1, &at, &some, 0, 0, 0, 0), "play states on");
        cl_ok(g->Finish(g->queue), "finish");
    }
}
static void gpu_expand(Gpu *g, Layer *l) { gpu_play(g, l->n, 0); }
/* The rank that `need` of a group's children are above. */
static void gpu_cut(Gpu *g, u32 n, u32 which, u32 niches, u32 bits) {
    for (u32 shift = 64; shift; ) {
        shift -= bits;
        gpu_run(g, g->tally, n, "mmuuuumm", g->child, g->state, which, niches, shift, bits, g->group, g->bins);
        gpu_run(g, g->narrow, niches ? 65536u : 1u, "uumm", shift, bits, g->group, g->bins);
    }
}
#if SEEK_SHARE
/* What offer_part and level_part in beam.c do: the states below the last level that fits stay 1, those in it get 7, the others 2.
 * Returns how many niches the table has. */
static u32 gpu_levels(Gpu *g, u32 n, size_t width) {
    u32 offers[LEVELS + 1], level = 0;
    gpu_run(g, g->clear, 65536u * 2u, "mu", g->niche, 0u);
    gpu_run(g, g->clear, LEVELS, "mu", g->offers, 0u);
    gpu_run(g, g->crowd, n, "mmmum", g->child, g->state, g->had, HAD_SLOTS - 1u, g->niche);
    gpu_run(g, g->offer, 65536u, "mum", g->niche, g->quota, g->offers);
    cl_ok(g->EnqueueReadBuffer(g->queue, g->offers, CL_WAIT, 0, sizeof offers, offers, 0, 0, 0), "say what the niches offer");
    while (level < LEVELS - 1u && offers[level] < width) level++;
    if (level) {
        gpu_run(g, g->levels, 65536u, "muuum", g->niche, g->quota, level - 1u, 0u, g->group);
        gpu_cut(g, n, 1u, 1u, 4u);
        gpu_run(g, g->above, n, "mmuuuum", g->child, g->state, 1u, 1u, 1u, 7u, g->group);
    }
    gpu_run(g, g->levels, 65536u, "muuum", g->niche, g->quota, level, 1u, g->group);
    gpu_cut(g, n, level ? 7u : 1u, 1u, 4u);
    gpu_run(g, g->above, n, "mmuuuum", g->child, g->state, level ? 7u : 1u, 1u, level ? 7u : 1u, 2u, g->group);
    return offers[LEVELS];
}
#endif
static void gpu_choose(Gpu *g, Layer *l, size_t width, Facts *out) {
    const u32 n = (u32)(l->n * inputs), blocks = (n + 255u) / 256u, mask = (u32)g->slots - 1u;
    u32 v[F_COUNT] = {0};
    v[F_GOAL_AT] = 0xFFFFFFFFu;
    cl_ok(g->EnqueueWriteBuffer(g->queue, g->facts, CL_WAIT, 0, sizeof v, v, 0, 0, 0), "take data");
    gpu_run(g, g->look, blocks, "mum", g->child, n, g->facts);
    gpu_run(g, g->clear, g->slots * 4, "mu", g->table, 0u);
    gpu_run(g, g->claim, n, "mmum", g->child, g->table, mask, g->slot);
    gpu_run(g, g->first, n, "mmm", g->child, g->table, g->slot);
    gpu_run(g, g->unique, n, "mmmmum", g->child, g->table, g->slot, g->seen, g->seen_slots ? (u32)g->seen_slots - 1u : 0u, g->state);
#if SEEK_SHARE
    const u32 niches = gpu_levels(g, n, width);
    static const u32 order[] = {1u, 7u, 2u};
    const u32 orders = 3u;
#else
    static const u32 order[] = {1u, 2u};
    const u32 orders = g->quota ? 2u : 1u;
    if (g->quota) {
        gpu_run(g, g->set_groups, 65536u, "mu", g->group, g->quota);
        gpu_cut(g, n, 1u, 1u, 4u);
        gpu_run(g, g->above, n, "mmuuuum", g->child, g->state, 1u, 1u, 1u, 2u, g->group);
    }
#endif
    gpu_run(g, g->set_groups, 1u, "mu", g->group, (u32)width);
    for (u32 k = 0; k < orders; k++) {
        const u32 which = order[k];
        if (k) gpu_run(g, g->next_group, 1u, "mmu", g->group, g->facts, 0u);
        gpu_cut(g, n, which, 0u, 8u);
        gpu_run(g, g->above, n, "mmuuuum", g->child, g->state, which, 0u, 5u, 6u, g->group);
    }
    gpu_run(g, g->count, blocks, "mmumm", g->child, g->state, n, g->won, g->facts);
    cl_ok(g->EnqueueReadBuffer(g->queue, g->won, 0, 0, blocks * 4u, g->counts, 0, 0, 0), "say who won");
    cl_ok(g->EnqueueReadBuffer(g->queue, g->facts, CL_WAIT, 0, sizeof v, v, 0, 0, 0), "say who won");
    if (v[F_GOALS]) {
        gpu_run(g, g->goal_at, n, "mm", g->child, g->facts);
        cl_ok(g->EnqueueReadBuffer(g->queue, g->facts, CL_WAIT, 0, sizeof v, v, 0, 0, 0), "say who won");
    }
    u32 sum = 0;
    for (u32 i = 0; i < blocks; i++) { const u32 c = g->counts[i]; g->counts[i] = sum; sum += c; }
    if (sum != v[F_WON] || sum > width) die("the card's choice doesn't add up");
    u32 seen = g->seen_slots ? (u32)g->seen_slots - 1u : 0u;
    if (g->seen_n + sum > g->seen_slots / 2) seen = 0; else g->seen_n += sum;
    if (sum) {
        cl_ok(g->EnqueueWriteBuffer(g->queue, g->won, CL_WAIT, 0, blocks * 4u, g->counts, 0, 0, 0), "take data");
        gpu_run(g, g->gather, blocks, "mmumummu", g->child, g->state, n, g->won, inputs, g->pick, g->seen, seen);
        cl_ok(g->EnqueueReadBuffer(g->queue, g->pick, CL_WAIT, 0, sum * sizeof(Pick), l->pick, 0, 0, 0), "say who won");
    }
#if SEEK_SHARE
    if (niches + sum > HAD_SLOTS / 2u) g->full = 1;
    gpu_run(g, g->note, n, "mmmuum", g->child, g->state, g->had, HAD_SLOTS - 1u, !g->full, g->offers);
#endif
    l->picked = sum;
    out->frames = v[F_FRAMES]; out->errors = v[F_ERRORS]; out->goals = v[F_GOALS]; out->goal_at = v[F_GOAL_AT];
    out->lost = v[F_LOST]; out->twins = v[F_TWINS]; out->old = v[F_OLD]; out->top = (i32)(v[F_TOP] ^ 0x80000000u);
}
static void gpu_again(Gpu *g, Layer *l) {
    gpu_play(g, l->picked, l->came ? 2u : 1u);
    if (l->came && l->picked) cl_ok(g->EnqueueReadBuffer(g->queue, g->came, CL_WAIT, 0, l->picked * 4u, l->came, 0, 0, 0), "say what became of the winners");
}
static void gpu_used(Gpu *g, const Layer *l) { gpu_run(g, g->used, l->picked, "mum", g->child, inputs, g->pick); }
static void gpu_swap(Gpu *g) { cl_mem x = g->states; g->states = g->next; g->next = x; }
/* The processor's picks in place of the card's. */
static void gpu_pick(Gpu *g, const Layer *l) {
    if (l->picked) cl_ok(g->EnqueueWriteBuffer(g->queue, g->pick, CL_WAIT, 0, l->picked * sizeof(Pick), l->pick, 0, 0, 0), "take data");
}
static Child *gpu_children(Gpu *g, size_t n) {
    Child *child = malloc(n * sizeof(Child));
    if (!child) die("not enough memory");
    cl_ok(g->EnqueueReadBuffer(g->queue, g->child, CL_WAIT, 0, n * sizeof(Child), child, 0, 0, 0), "say who won");
    return child;
}
static void gpu_close(Gpu *g) { g->Finish(g->queue); free(g); }
