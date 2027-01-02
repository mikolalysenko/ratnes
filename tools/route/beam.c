/*
 * beam: looks for the inputs that reach a goal in the fewest frames. Built by route.py for one game and one
 * question (spec.h, goal.h, blocks.inc). Its answers don't depend on threads or on where it runs.
 *
 *   beam ROM.bin START.pads OUT.pads --pads 82,83,80 [--width N] [--frames N] [--quota N] [--threads N]
 *        [--whole ROM.bin --again LIBRARY --again-rom ROM.bin] [--patient] [--sample FILE] [--check] [--hand FILE] [--seen MB] [--more N] [--gpu] [--every N] [--dot-offset N] [--get-first 0|1]
 *        [--hold N] [--run FILE --from N --window N [--marks FILE] [--way FILE] [--lens BYTES]]
 *        [--tell FILE --told 86,57,ce] [--stall N]
 *
 * --check only plays OUT.pads, on the whole program, and ends with status 0 if its last frame reaches the goal. START.pads is
 * its beginning, before the search.
 * --hand writes the machine after OUT.pads for a search with RT_PLAIN, which begins from that file instead.
 * --whole: ROM.bin is a reduced program (reduce.c), and this the whole one. The reduced one only says which children are worth
 * keeping. The whole one, in the library that again.c makes, plays the start, the winners and the goal, so every state that is kept
 * is right. The ways to some of the children that came out otherwise go to OUT.pads.ways. If they are many, beam ends with
 * status 3, unless it is --patient: route.py then reduces less.
 * --run and what goes with it: mend.h. --hold: the states choose an input only in every Nth layer, and keep it in between.
 * --tell: writes to FILE what learn.c wants to know of every layer, with the bytes of memory at the places after --told. Only for
 * a search on the processor.
 * --stall: gives up when the best score of a layer hasn't been a new best one for N layers.
 * --sample: writes some of the states' ways to FILE every 64 layers, for a reduction to learn from, and more of them,
 * each with 100 random frames at its end, to test it on.
 *
 * Status: 0 the goal is reached, 4 and nothing was left out before; 1 it isn't, 5 and nothing was left out; 3 above; 2 a mistake.
 *
 * Each layer has two passes. The first plays every state on with every input and keeps 16 bytes (20 with `share`) of each
 * child (layer.h). Children with equal keys are one, those with a key of an earlier layer are dropped, no
 * niche gets more than its quota as long as others have some (with `share`, layer.h: it depends on earlier layers too), and the
 * best `width` win, by score and then by key (choose.cl has the same for the graphics card). The second pass plays the winners again, to have their machines.
 */
#include "machine.h"
#include "layer.h"

#include <fcntl.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

typedef struct { u64 key; i32 score; u32 at, niche, had; } Cand; /* at: the child's place in the layer; had: with `share`, below */
typedef struct { u32 parent, input; } Pick;

static RtRom rom, entire, blocks; /* the program to search on; the whole one, or the same; and that with the numbers of its blocks */
static u16 pads[256];
static u32 inputs, threads = 1;

static void die(const char *what) { fprintf(stderr, "beam: %s\n", what); exit(2); }
static double now(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return (double)t.tv_sec + 1e-9 * (double)t.tv_nsec; }
static double cpu_now(void) { struct timespec t; clock_gettime(CLOCK_PROCESS_CPUTIME_ID, &t); return (double)t.tv_sec + 1e-9 * (double)t.tv_nsec; }
static void *room(size_t bytes) {
    void *p = mmap(0, bytes ? bytes : 1, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
    if (p == MAP_FAILED) die("not enough memory");
    return p;
}

/* ---- One team for the whole search. Only the main thread calls each().
 * A layer makes many small passes. Starting and joining a thread for each
 * pass used to cost more than the work in a narrow layer. */

typedef struct { void (*f)(size_t, void *); void *arg; size_t n; size_t next; } Job;
static struct {
    pthread_mutex_t lock;
    pthread_cond_t start, idle;
    Job *job;
    u32 busy, count;
    int stop;
    pthread_t helpers[255];
} team = {PTHREAD_MUTEX_INITIALIZER, PTHREAD_COND_INITIALIZER, PTHREAD_COND_INITIALIZER};

static void work(Job *j) {
    for (;;) {
        const size_t k = __atomic_fetch_add(&j->next, 1, __ATOMIC_RELAXED);
        if (k >= j->n) return;
        j->f(k, j->arg);
    }
}
static void *worker(void *unused) {
    (void)unused;
    pthread_mutex_lock(&team.lock);
    for (;;) {
        while (!team.job && !team.stop) pthread_cond_wait(&team.start, &team.lock);
        if (team.stop) break;
        Job *j = team.job;
        team.busy++;
        pthread_mutex_unlock(&team.lock);
        work(j);
        pthread_mutex_lock(&team.lock);
        /* All pieces have now been claimed. Late wakeups can skip this
         * pass. The caller waits for everyone who took a reference to j. */
        team.job = 0;
        if (!--team.busy) pthread_cond_signal(&team.idle);
    }
    pthread_mutex_unlock(&team.lock);
    return 0;
}
static void finish_team(void) {
    pthread_mutex_lock(&team.lock);
    team.stop = 1;
    pthread_cond_broadcast(&team.start);
    pthread_mutex_unlock(&team.lock);
    for (u32 i = 0; i < team.count; i++) pthread_join(team.helpers[i], 0);
}
static void each(size_t n, void (*f)(size_t, void *), void *arg) {
    if (threads == 1 || n < 2) {
        for (size_t k = 0; k < n; k++) f(k, arg);
        return;
    }
    Job j = {f, arg, n, 0};
    const u32 wanted = threads < n ? threads : (u32)n;
    while (team.count + 1 < wanted) {
        if (pthread_create(&team.helpers[team.count], 0, worker, 0)) die("no thread");
        team.count++;
    }
    pthread_mutex_lock(&team.lock);
    team.job = &j;
    pthread_cond_broadcast(&team.start);
    pthread_mutex_unlock(&team.lock);
    work(&j);
    pthread_mutex_lock(&team.lock);
    team.job = 0;
    while (team.busy) pthread_cond_wait(&team.idle, &team.lock);
    pthread_mutex_unlock(&team.lock);
}

/* ---- where layers are computed */

typedef struct {
    RtState *states, *next; /* the processor's; the graphics card has its own */
    size_t n;
    Child *child;
    Pick *pick;
    size_t picked;
    u32 (*again)(const RtRom *, RtState *, u32, const Child *); /* the whole program's step, if `rom` is a reduced one */
    u32 *came;  /* what it said of each winner */
    u8 *known;  /* winners that were played already, or 0 */
    const Pick *held; /* in this layer each state keeps its input: how it was reached, or 0 */
    u32 hold, phase;  /* for how many layers inputs are kept, and how far within that the children are */
    RtState *kept;    /* room for the only child of each state in such a layer, or 0: then the winners needn't be played again */
} Layer;
typedef struct { u64 frames, errors, goals, goal_at, twins, old, lost; i32 top; } Facts; /* about a layer's children */

enum { CHUNK = 256, FINE = 16 };
/* So many states a thread takes at a time: few in a narrow layer, or most threads would have nothing to do. */
static size_t chunk_of(size_t n) { return n < CHUNK * 16 ? FINE : CHUNK; }
/* --hold: a frame that doesn't read the pads gives one child for all inputs. If states keep the input that they choose here, a later
 * frame may read it, so there is a child for each, and they count as different. phase: how far the children are within the hold, 0 if
 * they choose again. States that keep different inputs and become equal later are still taken for one: keeping them all apart
 * filled the beam with near copies, and the runs got longer on three of four games. */
static void tell_held_apart(Child *out, int chosen, u32 phase) {
    if (!chosen || !phase || (out[0].info & CHILD_DROP)) return;
    for (u32 k = 1; k < inputs; k++) if (out[k].info & CHILD_SAME) {
        out[k] = out[0]; out[k].info |= CHILD_SAME;
        out[k].key[0] ^= mixed(k + 1u); out[k].key[1] ^= mixed(k + 77777u);
    }
}
static void cpu_expand_part(size_t k, void *arg) {
    Layer *l = arg;
    static _Thread_local RtState mid, s;
    const size_t some = chunk_of(l->n);
    for (size_t i = k * some; i < l->n && i < (k + 1) * some; i++) {
        Child *out = &l->child[i * inputs];
        const u32 one = l->held ? l->held[i].input : 0;
        if (l->held) no_children(inputs, out);
        if (l->held && l->kept) {
            RtState *to = &l->kept[i];
            expand(&rom, &l->states[i], &mid, &s, &pads[one], 1, 0, to);
            judge(to, pads[one], STAGE(to) == GONE, &out[one]);
            continue;
        }
        expand(&rom, &l->states[i], &mid, &s, &pads[one], l->held ? 1 : inputs, &out[one], 0);
        if (l->hold > 1u) tell_held_apart(out, !l->held, l->phase);
    }
}
static void cpu_follow_part(size_t k, void *arg) {
    Layer *l = arg;
    const size_t some = chunk_of(l->picked);
    for (size_t i = k * some; i < l->picked && i < (k + 1) * some; i++) {
        const Pick p = l->pick[i];
        if (l->known && l->known[i]) continue;
        if (l->held && l->kept) { l->next[i] = l->kept[p.parent]; continue; }
        l->next[i] = l->states[p.parent];
        if (l->again) l->came[i] = l->again(&blocks, &l->next[i], pads[p.input], &l->child[(size_t)p.parent * inputs + p.input]);
        else follow(&rom, &l->next[i], pads[p.input]);
    }
}

/* ---- choosing */

enum { PARTS = 256 };
typedef struct {
    const Child *child;
    size_t n;                   /* children */
    size_t count[PARTS + 1], used[PARTS], offset[PARTS];
    size_t *place;              /* per block of children and part */
    size_t *to;                 /* where each block's winners go */
    Cand *a, *b;                /* room for all children each */
    size_t cands;               /* in a, once equal ones are gone */
    Pick *pick;
    u64 *keys;
    i32 top;
    u64 *seen;                  /* keys of earlier layers; 0 is empty */
    size_t seen_mask, seen_n;
    u32 quota;
    size_t twins, old, lost;
    u8 *win;                    /* for each child: bit 0 it wins, bit 1 its niche is full, bit 2 it is in the last level that fits */
#if SEEK_SHARE
    u64 *had;                   /* for each niche: its key in the upper half, how many of it went on so far below; 0 is empty */
    size_t had_n;
    size_t had_new;             /* those that the last layer brought; -1 in had_n: no room for more */
    u64 offers[LEVELS];         /* how many the niches offer up to each level */
    u32 level;                  /* the first at which that is enough */
#endif
} Choice;
enum { BLOCK_ = 1 << 16, NOTES = 1 << 12 }; /* children, winners that one thread takes at a time */

static u64 key_at(const Child *c) { return (u64)c->key[1] << 32 | c->key[0]; }
static u64 rank_of(const Cand *c) { return (u64)((u32)c->score ^ 0x80000000u) << 32 | c->key >> 32; }

static void count_part(size_t k, void *arg) {
    Choice *q = arg;
    size_t *c = &q->place[k * PARTS];
    memset(c, 0, PARTS * sizeof *c);
    memset(q->win + k * BLOCK_, 0, q->n - k * BLOCK_ < BLOCK_ ? q->n - k * BLOCK_ : BLOCK_);
    for (size_t i = k * BLOCK_; i < q->n && i < (k + 1) * BLOCK_; i++) if (!(q->child[i].info & CHILD_DROP)) c[q->child[i].key[0] & (PARTS - 1)]++;
}
/* From counts in `place` to places: part after part, and in each of them block after block. */
static void places(Choice *q, size_t blocks) {
    size_t sum = 0;
    for (u32 p = 0; p < PARTS; p++) {
        q->count[p] = sum;
        for (size_t b = 0; b < blocks; b++) { const size_t c = q->place[b * PARTS + p]; q->place[b * PARTS + p] = sum; sum += c; }
    }
    q->count[PARTS] = sum;
}
static void deal_part(size_t k, void *arg) {
    Choice *q = arg;
    size_t *c = &q->place[k * PARTS];
    for (size_t i = k * BLOCK_; i < q->n && i < (k + 1) * BLOCK_; i++) {
        const Child *v = &q->child[i];
        if (v->info & CHILD_DROP) continue;
        Cand *o = &q->a[c[v->key[0] & (PARTS - 1)]++];
        o->key = key_at(v); o->score = v->score; o->at = (u32)i; o->niche = v->info & 0xFFFFu; o->had = 0;
    }
}
static int was_seen(const Choice *q, u64 key) {
    if (!q->seen) return 0;
    for (size_t p = (key >> 8) & q->seen_mask;; p = (p + 1) & q->seen_mask) { /* at most half full */
        const u64 v = __atomic_load_n(&q->seen[p], __ATOMIC_RELAXED);
        if (v == (key | 1)) return 1;
        if (!v) return 0;
    }
}
/* One of each key: the best score, then the first child. */
static void unique_part(size_t k, void *arg) {
    Choice *q = arg;
    Cand *a = q->a + q->count[k];
    const size_t n = q->count[k + 1] - q->count[k];
    size_t size = 16, m = 0, old = 0;
    while (size < 2 * n) size *= 2;
    if (!n) { q->used[k] = 0; return; }
    u32 small[512];
    u32 *t = small;
    if (size <= 512) memset(t, 0, size * sizeof *t);
    else {
        t = calloc(size, sizeof *t);
        if (!t) die("not enough memory");
    }
    for (size_t i = 0; i < n; i++) {
        if (q->seen && i + 12 < n) __builtin_prefetch(&q->seen[(a[i + 12].key >> 8) & q->seen_mask]);
        if (was_seen(q, a[i].key)) { old++; continue; }
        size_t p = (a[i].key >> 8) & (size - 1);
        while (t[p] && a[t[p] - 1].key != a[i].key) p = (p + 1) & (size - 1);
        if (!t[p]) { t[p] = (u32)m + 1; a[m++] = a[i]; }
        else { Cand *o = &a[t[p] - 1]; if (a[i].score > o->score) *o = a[i]; } /* `at` rises with i */
    }
    if (t != small) free(t);
    q->used[k] = m;
    __atomic_fetch_add(&q->old, old, __ATOMIC_RELAXED);
    __atomic_fetch_add(&q->twins, n - m - old, __ATOMIC_RELAXED);
}
/* The parts of `a` one after another into `b`. */
static void close_part(size_t k, void *arg) {
    Choice *q = arg;
    memcpy(q->b + q->offset[k], q->a + q->count[k], q->used[k] * sizeof(Cand));
}
/* The candidates by niche, as the children by key before. */
/* For a fixed high byte this permutes all 256 low bytes. Thus within one
 * part the high byte alone identifies a niche, even on a hash collision. */
static u32 niche_part(u32 niche) { return (niche ^ mixed(niche >> 8)) & 255u; }
static void count_niches(size_t k, void *arg) {
    Choice *q = arg;
    size_t *c = &q->place[k * PARTS];
    memset(c, 0, PARTS * sizeof *c);
    for (size_t i = k * BLOCK_; i < q->cands && i < (k + 1) * BLOCK_; i++) c[niche_part(q->a[i].niche)]++;
}
static void deal_niches(size_t k, void *arg) {
    Choice *q = arg;
    size_t *c = &q->place[k * PARTS];
    for (size_t i = k * BLOCK_; i < q->cands && i < (k + 1) * BLOCK_; i++) q->b[c[niche_part(q->a[i].niche)]++] = q->a[i];
}
static int by_niche(const void *x, const void *y) {
    const Cand *a = x, *b = y;
    if (a->niche != b->niche) return a->niche < b->niche ? -1 : 1;
    const u64 p = rank_of(a), q = rank_of(b);
    return p > q ? -1 : p < q;
}
/* With a small quota, keep just the best ranks up through the first to
 * miss the cut. Everyone tied with that first loser has to wait as well. */
enum { SMALL_QUOTA = 8 };
static void short_lists(Choice *q, const Cand *b, size_t n) {
    u64 ranks[256][SMALL_QUOTA + 1];
    u8 count[256] = {0};
    const u32 quota = q->quota;
    for (size_t i = 0; i < n; i++) {
        const u32 id = b[i].niche >> 8;
        const u64 score = rank_of(&b[i]);
        u64 *list = ranks[id];
        u32 j = count[id];
        if (j <= quota) count[id]++;
        else if (list[quota] >= score) continue;
        else j = quota;
        while (j && score > list[j - 1]) { list[j] = list[j - 1]; j--; }
        list[j] = score;
    }
    for (size_t i = 0; i < n; i++) {
        const u32 id = b[i].niche >> 8;
        if (count[id] > quota && rank_of(&b[i]) <= ranks[id][quota]) q->win[b[i].at] |= 2;
    }
}

/* The niches that fall in part k: all but the best `quota` of each get bit 1 in `win`, and wait. Equal ranks
 * win or lose together, here and in take(): then the order in which anybody looks at them doesn't matter. */
static void quota_part(size_t k, void *arg) {
    Choice *q = arg;
    Cand *b = q->b + q->count[k];
    const size_t n = q->count[k + 1] - q->count[k];
    if (n <= q->quota) return;
    if (q->quota <= SMALL_QUOTA) { short_lists(q, b, n); return; }
    qsort(b, n, sizeof *b, by_niche);
    size_t run = 0;
    for (size_t i = 0; i < n; i++) {
        run = i && b[i].niche == b[i - 1].niche ? run + 1 : 0;
        if (run != q->quota) continue;
        size_t j = i; /* the first that is too many: it goes, with its equals */
        while (j && b[j - 1].niche == b[i].niche && rank_of(&b[j - 1]) == rank_of(&b[i])) j--;
        for (; j < n && b[j].niche == b[i].niche; j++) q->win[b[j].at] |= 2;
        i = j - 1;
        run = 0;
    }
}

#if SEEK_SHARE
/* `share`, as layer.h has it. The niches are counted over all layers in one table, for card and processor of the same size, and
 * filled at most half. When it is full, new ones are no longer noted and stay new. */
enum { HAD_SLOTS = 1 << 22 };
static u32 had_of(const Choice *q, u32 niche) {
    const u32 key = niche_key(niche);
    for (size_t p = key >> 4 & (HAD_SLOTS - 1);; p = (p + 1) & (HAD_SLOTS - 1)) if (!q->had[p] || q->had[p] >> 32 == key) return (u32)q->had[p];
}
static void note_niches(size_t k, void *arg) {
    Choice *q = arg;
    const int new_ones = q->had_n != (size_t)-1;
    size_t n = 0;
    for (size_t i = k * NOTES; i < q->cands && i < (k + 1) * NOTES; i++) {
        const u32 key = niche_key(q->child[(size_t)q->pick[i].parent * inputs + q->pick[i].input].niche);
        for (size_t p = key >> 4 & (HAD_SLOTS - 1);; p = (p + 1) & (HAD_SLOTS - 1)) {
            u64 v = __atomic_load_n(&q->had[p], __ATOMIC_RELAXED);
            if (!v && !new_ones) break;
            if (!v && __atomic_compare_exchange_n(&q->had[p], &v, (u64)key << 32, 0, __ATOMIC_RELAXED, __ATOMIC_RELAXED)) { v = (u64)key << 32; n++; }
            if (v >> 32 != key) continue;
            __atomic_fetch_add(&q->had[p], 1, __ATOMIC_RELAXED);
            break;
        }
    }
    __atomic_fetch_add(&q->had_new, n, __ATOMIC_RELAXED);
}
/* The niches that fall in part k, each with its best first: how many they offer up to each level. */
static void offer_part(size_t k, void *arg) {
    Choice *q = arg;
    Cand *b = q->b + q->count[k];
    const size_t n = q->count[k + 1] - q->count[k];
    u64 offers[LEVELS] = {0};
    for (size_t i = 0; i < n; i++) b[i].had = had_of(q, q->child[b[i].at].niche);
    qsort(b, n, sizeof *b, by_niche);
    for (size_t i = 0, j; i < n; i = j) {
        u32 had = 0;
        for (j = i; j < n && b[j].niche == b[i].niche; j++) had = b[j].had > had ? b[j].had : had; /* two niches with the same 16 bits are one here */
        for (size_t l = i; l < j; l++) b[l].had = had;
        for (u32 l = 0; l < LEVELS; l++) { const u32 o = offered(had, q->quota, l); offers[l] += o < j - i ? o : j - i; }
    }
    for (u32 l = 0; l < LEVELS; l++) __atomic_fetch_add(&q->offers[l], offers[l], __ATOMIC_RELAXED);
}
/* From the states i to j of one niche, all but the best `want` get the mark. Equal ranks have it together. */
static void behind(Choice *q, const Cand *b, size_t i, size_t j, u32 want, u8 mark) {
    if (want >= j - i) return;
    size_t k = i + want;
    while (k > i && rank_of(&b[k - 1]) == rank_of(&b[i + want])) k--;
    for (; k < j; k++) q->win[b[k].at] = mark;
}
/* Who is below the last level that fits, who is in it (4), and who waits (2). */
static void level_part(size_t k, void *arg) {
    Choice *q = arg;
    const Cand *b = q->b + q->count[k];
    const size_t n = q->count[k + 1] - q->count[k];
    for (size_t i = 0, j; i < n; i = j) {
        for (j = i; j < n && b[j].niche == b[i].niche; ) j++;
        behind(q, b, i, j, q->level ? offered(b[i].had, q->quota, q->level - 1u) : 0u, 4);
        behind(q, b, i, j, offered(b[i].had, q->quota, q->level), 2);
    }
}
#endif

/* The rank that `want` of the candidates reach, 16 bits of it at a time, or 8 if they are few. */
typedef struct { const Cand *a; size_t n; const u8 *win; u8 must; int shift, bits; u64 prefix; u32 *hist; } Hist;
static void hist_part(size_t k, void *arg) {
    Hist *h = arg;
    const u32 size = 1u << h->bits;
    u32 *mine = calloc(size, 4);
    if (!mine) die("not enough memory");
    for (size_t i = k * BLOCK_; i < h->n && i < (k + 1) * BLOCK_; i++) {
        if ((h->win[h->a[i].at] & 6) != h->must) continue;
        const u64 r = rank_of(&h->a[i]);
        if (h->shift + h->bits < 64 && r >> (h->shift + h->bits) != h->prefix) continue;
        mine[r >> h->shift & (size - 1u)]++;
    }
    for (u32 i = 0; i < size; i++) if (mine[i]) __atomic_fetch_add(&h->hist[i], mine[i], __ATOMIC_RELAXED);
    free(mine);
}
typedef struct { const Cand *a; size_t n; u8 *win; u8 must; u64 cut; int all; size_t won; } Mark;
static void mark_part(size_t k, void *arg) {
    Mark *m = arg;
    size_t won = 0;
    for (size_t i = k * BLOCK_; i < m->n && i < (k + 1) * BLOCK_; i++)
        if ((m->win[m->a[i].at] & 6) == m->must && (m->all || rank_of(&m->a[i]) > m->cut)) { m->win[m->a[i].at] |= 1; won++; }
    __atomic_fetch_add(&m->won, won, __ATOMIC_RELAXED);
}

/* A single block needs neither atomic histograms nor a succession of
 * scans of the whole layer. Retain only ranks in the bucket that still
 * straddles the cut. The prefix ends at the first rank that cannot fit. */
static size_t take_block(const Cand *a, size_t n, u8 *win, u8 must, size_t want) {
    static u64 ranks[BLOCK_]; /* only the caller of each() uses this */
    size_t left = 0;
    for (size_t i = 0; i < n; i++)
        if ((win[a[i].at] & 6) == must) ranks[left++] = rank_of(&a[i]);
    Mark m = {a, n, win, must, 0, left <= want, 0};
    for (int shift = 56; !m.all && shift >= 0; shift -= 8) {
        u32 bins[256] = {0};
        for (size_t i = 0; i < left; i++) bins[(ranks[i] >> shift) & 255u]++;
        u32 bucket = 255;
        while (bins[bucket] <= want) want -= bins[bucket--];
        m.cut |= (u64)bucket << shift;
        if (!want) { m.cut |= (1ull << shift) - 1; break; }
        if (bins[bucket] == left) continue;
        size_t kept = 0;
        for (size_t i = 0; i < left; i++)
            if (((ranks[i] >> shift) & 255u) == bucket) ranks[kept++] = ranks[i];
        left = kept;
    }
    mark_part(0, &m);
    return m.won;
}
static size_t take(const Cand *a, size_t n, u8 *win, u8 must, size_t want) {
    static u32 *hist;
    if (!want || !n) return 0;
    if (n <= BLOCK_) return take_block(a, n, win, must, want);
    if (!hist) hist = room(4u << 16);
    const int bits = 16;
    Hist h = {a, n, win, must, 64 - bits, bits, 0, hist};
    const size_t blocks = (n + BLOCK_ - 1) / BLOCK_;
    size_t above = 0;
    int all = 0;
    for (; h.shift >= 0; h.shift -= bits) {
        memset(hist, 0, (size_t)4 << bits);
        each(blocks, hist_part, &h);
        i32 v = (1 << bits) - 1;
        while (v >= 0 && above + hist[v] <= want) above += hist[v--];
        if (v < 0) { all = 1; break; } /* no more than wanted: only in the first round */
        h.prefix = h.prefix << bits | (u32)v;
    }
    Mark m = {a, n, win, must, h.prefix, all, 0};
    each(blocks, mark_part, &m);
    return m.won;
}

static void count_winners(size_t k, void *arg) {
    Choice *q = arg;
    size_t n = 0;
    for (size_t i = k * BLOCK_; i < q->n && i < (k + 1) * BLOCK_; i++) n += q->win[i] & 1;
    q->to[k] = n;
}
static void list_winners(size_t k, void *arg) {
    Choice *q = arg;
    size_t m = q->to[k];
    i32 top = -2147483647 - 1;
    for (size_t i = k * BLOCK_; i < q->n && i < (k + 1) * BLOCK_; i++) {
        if (!(q->win[i] & 1)) continue;
        q->pick[m].parent = (u32)(i / inputs); q->pick[m].input = (u32)(i % inputs);
        q->keys[m++] = key_at(&q->child[i]);
        if (q->child[i].score > top) top = q->child[i].score;
    }
    for (i32 v = __atomic_load_n(&q->top, __ATOMIC_RELAXED); top > v && !__atomic_compare_exchange_n(&q->top, &v, top, 0, __ATOMIC_RELAXED, __ATOMIC_RELAXED); ) {}
}
static void note_part(size_t k, void *arg) {
    Choice *q = arg;
    for (size_t i = k * NOTES; i < q->cands && i < (k + 1) * NOTES; i++) {
        if (i + 12 < q->cands) __builtin_prefetch(&q->seen[(q->keys[i + 12] >> 8) & q->seen_mask], 1);
        for (size_t p = (q->keys[i] >> 8) & q->seen_mask;; p = (p + 1) & q->seen_mask) {
            u64 empty = 0;
            if (__atomic_compare_exchange_n(&q->seen[p], &empty, q->keys[i] | 1, 0, __ATOMIC_RELAXED, __ATOMIC_RELAXED)) break;
        }
    }
}

/* Fills picks in the order of the children and returns how many. */
static size_t choose(Choice *q, Pick *pick, size_t width) {
    const size_t blocks = (q->n + BLOCK_ - 1) / BLOCK_;
    const u32 all = threads;
    if (q->n < BLOCK_ / 4) threads = 1; /* sooner done than shared */
    q->twins = q->old = 0;
    each(blocks, count_part, q);
    places(q, blocks);
    each(blocks, deal_part, q);
    each(PARTS, unique_part, q);
    size_t n = 0;
    for (u32 p = 0; p < PARTS; p++) { q->offset[p] = n; n += q->used[p]; }
    each(PARTS, close_part, q);
    Cand *const swap = q->a; q->a = q->b; q->b = swap;
    q->cands = n;
    size_t won;
    if (n <= width) {
        Mark all_fit = {q->a, n, q->win, 0, 0, 1, 0};
        each((n + BLOCK_ - 1) / BLOCK_, mark_part, &all_fit);
        won = n;
    }
    else if (!q->quota) won = take(q->a, n, q->win, 0, width);
    else {
        const size_t rows = (n + BLOCK_ - 1) / BLOCK_;
        each(rows, count_niches, q);
        places(q, rows);
        each(rows, deal_niches, q);
#if SEEK_SHARE
        memset(q->offers, 0, sizeof q->offers);
        each(PARTS, offer_part, q);
        for (q->level = 0; q->level < LEVELS - 1 && q->offers[q->level] < width; ) q->level++;
        each(PARTS, level_part, q);
#else
        each(PARTS, quota_part, q);
#endif
        won = take(q->b, n, q->win, 0, width);
        if (SEEK_SHARE && won < width) won += take(q->b, n, q->win, 4, width - won);
        if (won < width) won += take(q->b, n, q->win, 2, width - won);
    }
    size_t m = 0;
    each(blocks, count_winners, q);
    for (size_t b = 0; b < blocks; b++) { const size_t c = q->to[b]; q->to[b] = m; m += c; }
    if (m != won) die("the choice doesn't add up");
    q->pick = pick;
    q->top = -2147483647 - 1;
    each(blocks, list_winners, q);
    q->lost = n - m;
    q->cands = m;
    if (q->seen && q->seen_n + m <= (q->seen_mask + 1) / 2) { q->seen_n += m; each((m + NOTES - 1) / NOTES, note_part, q); } /* else half full: this layer isn't noted */
#if SEEK_SHARE
    q->had_new = 0;
    if (q->had_n != (size_t)-1 && q->had_n + m > HAD_SLOTS / 2) q->had_n = (size_t)-1;
    each((m + NOTES - 1) / NOTES, note_niches, q);
    if (q->had_n != (size_t)-1) q->had_n += q->had_new;
#endif
    threads = all;
    return m;
}

/* What to know about a layer's children. Goals leave the race. */
typedef struct { Child *child; size_t n; Facts all; pthread_mutex_t one; } Look;
static void look_part(size_t k, void *arg) {
    Look *l = arg;
    u64 frames = 0, errors = 0, goals = 0, at = 0;
    for (size_t i = k * BLOCK_; i < l->n && i < (k + 1) * BLOCK_; i++) {
        Child *v = &l->child[i];
        frames += !(v->info & CHILD_SAME);
        errors += (v->info >> 24) != 0;
        if ((v->info & (CHILD_DROP | CHILD_GOAL)) != CHILD_GOAL) continue;
        if (!goals++ || v->score > l->child[at].score) at = i;
        v->info |= CHILD_DROP | CHILD_WON;
    }
    pthread_mutex_lock(&l->one);
    Facts *f = &l->all;
    f->frames += frames; f->errors += errors;
    if (goals && (!f->goals || l->child[at].score > l->child[f->goal_at].score || (l->child[at].score == l->child[f->goal_at].score && at < f->goal_at))) f->goal_at = at;
    f->goals += goals;
    pthread_mutex_unlock(&l->one);
}
static void look(Child *child, size_t n, Facts *f) {
    Look l = {child, n, {0}, PTHREAD_MUTEX_INITIALIZER};
    each((n + BLOCK_ - 1) / BLOCK_, look_part, &l);
    *f = l.all;
}
#include "gpu.h"

/* ---- how each state was reached: layers of (parent, input), from time to time without the dead ends */

typedef struct { Pick *p; size_t n; } Past;
static Past *past;
static size_t depth;

static void prune(void) {
    size_t n = past[depth - 1].n;
    u8 *live = malloc(n);
    memset(live, 1, n);
    u32 *to = 0;
    size_t kept = n;
    for (size_t d = depth; d-- > 0;) {
        const size_t up = d ? past[d - 1].n : 1;
        u8 *next = calloc(up, 1);
        size_t m = 0;
        for (size_t i = 0; i < past[d].n; i++) if (live[i]) { past[d].p[m] = past[d].p[i]; next[past[d].p[m++].parent] = 1; }
        past[d].n = kept = m;
        past[d].p = realloc(past[d].p, (m ? m : 1) * sizeof(Pick));
        to = malloc(4 * up);
        u32 k = 0;
        for (size_t i = 0; i < up; i++) { to[i] = k; k += next[i]; }
        for (size_t i = 0; i < m; i++) past[d].p[i].parent = to[past[d].p[i].parent];
        const int same = k == up;
        free(to); free(live);
        live = next;
        if (same && d) break;
    }
    (void)kept;
    free(live);
}
/* The inputs that led to state `at` of the layer `layers`, one for each layer. */
static void way_to(size_t layers, u32 at, u16 *way) {
    for (size_t d = layers; d-- > 0;) { way[d] = pads[past[d].p[at].input]; at = past[d].p[at].parent; }
}
static void put_way(FILE *f, const u16 *way, size_t n) {
    for (size_t i = 0; i < n; i++) for (u32 h = 0; h < SEEK_HOLD; h++) fprintf(f, "%02x %02x\n", way[i] & 255, way[i] >> 8);
}
/* The ways of three states of the layer that was just reached: the first, one in the middle, the last. And those of 24
 * more, as tests. */
static void sample(FILE *f, size_t n) {
    static u32 seed = 1;
    u16 *way = malloc(2 * depth + 2);
    for (size_t k = 0; k < 3 && k < n; k++) {
        way_to(depth, (u32)(k * (n - 1) / 2), way);
        fprintf(f, "way %zu\n", depth * SEEK_HOLD > 128 ? depth * SEEK_HOLD - 128 : 0);
        put_way(f, way, depth);
    }
    for (size_t k = 0; k < 24 && k < n; k++) {
        way_to(depth, (u32)(k * n / 24 % n), way);
        fprintf(f, "test\n");
        put_way(f, way, depth);
        for (u32 i = 0, left = 0, pad = 0; i < 100u; i++, left--) {
            if (!left) { seed = seed * 1664525u + 1013904223u; pad = pads[(seed >> 8) % inputs]; left = 1u + (seed >> 20) % 24u; }
            fprintf(f, "%02x %02x\n", pad & 255u, pad >> 8);
        }
    }
    free(way);
}
/* A layer for learn.c: how many states it began with and how many won; the best score among each one's children; and of
 * each winner its parent's place, its score and the bytes in question. */
static struct { FILE *f; u32 at[64], n; } told;
static u8 told_byte(const RtState *s, u32 a) { (void)s; return (u8)(a < 0x800u ? RAM_AT(a) : WRAM_AT(a)); }
static void tell(const Layer *l) {
    const u32 head[2] = {(u32)l->n, (u32)l->picked};
    fwrite(head, 4, 2, told.f);
    for (size_t i = 0; i < l->n; i++) {
        i32 best = -2147483647 - 1;
        for (u32 k = 0; k < inputs; k++) {
            const Child *v = &l->child[i * inputs + k];
            if ((!(v->info & CHILD_DROP) || (v->info & CHILD_WON)) && v->score > best) best = v->score;
        }
        fwrite(&best, 4, 1, told.f);
    }
    for (size_t i = 0; i < l->picked; i++) {
        const i32 row[2] = {(i32)l->pick[i].parent, l->child[(size_t)l->pick[i].parent * inputs + l->pick[i].input].score};
        u8 byte[64];
        for (u32 k = 0; k < told.n; k++) byte[k] = told_byte(&l->next[i], told.at[k]);
        fwrite(row, 4, 2, told.f);
        fwrite(byte, 1, told.n, told.f);
    }
    if (ferror(told.f)) die("cannot write the --tell file");
}
#include "mend.h"
/* Plays the winners of a layer: `next` is then their machines. */
static void go_on(Layer *l, Gpu *g) { if (g) gpu_again(g, l); else each((l->picked + chunk_of(l->picked) - 1) / chunk_of(l->picked), cpu_follow_part, l); }

/* Children that came out otherwise when the whole program played them, for reduce.c to learn from: a few of each layer, and
 * of those what is shown after the last input only. */
static struct { FILE *f; const char *out; size_t ways, layer, last; } other;
static void put_other(Pick p) {
    if (other.ways == 64u || (other.last == depth + 1u && other.layer == 4u)) return;
    if (!other.f) {
        char name[4096];
        snprintf(name, sizeof name, "%s.ways", other.out);
        if (!(other.f = fopen(name, "w"))) die("cannot write the ways");
    }
    if (other.last != depth + 1u) { other.last = depth + 1u; other.layer = 0; }
    other.ways++; other.layer++;
    u16 *way = malloc(2 * (depth + 1));
    if (!way) die("not enough memory");
    way_to(depth, p.parent, way);
    way[depth] = pads[p.input];
    fprintf(other.f, "way %zu\n", depth * SEEK_HOLD);
    put_way(other.f, way, depth + 1);
    fflush(other.f);
    free(way);
}
static size_t stopped, others, played_again; /* winners that are gone; that came out otherwise; all */
/* Counts what became of the winners that `go_on` played. The place of one that is at the goal, or `picked`. */
static size_t look_again(const Layer *l) {
    size_t goal = l->picked;
    for (size_t i = 0; i < l->picked; i++) {
        if (l->known && l->known[i]) continue;
        played_again++;
        const u32 r = l->came[i];
        if (r & CAME_STOPPED) stopped++;
        if (r & CAME_OTHER) { others++; put_other(l->pick[i]); }
        if ((r & CAME_GOAL) && goal == l->picked) goal = i;
    }
    return goal;
}
/* Others for the winners that are gone, as long as there are any: the next in the order, with the rest of the places as `width`.
 * Returns what `look_again` does. */
static size_t refill(Layer *l, Gpu *g, Choice *q, size_t goal) {
    Pick *const pick = l->pick, *more = 0;
    const size_t picked = l->picked;
    u8 *known = 0;
    for (;;) {
        size_t gone = 0, k = 0;
        for (size_t i = 0; i < picked; i++) gone += (!known || !known[i]) && (l->came[i] & (CAME_STOPPED | CAME_DEAD));
        if (!gone) break;
        if (!known && (!(known = malloc(picked)) || !(more = malloc((picked + 1) * sizeof(Pick))))) die("not enough memory");
        for (size_t i = 0; i < picked; i++) known[i] = !(l->came[i] & (CAME_STOPPED | CAME_DEAD));
        if (g) gpu_used(g, l); else for (size_t i = 0; i < picked; i++) l->child[(size_t)pick[i].parent * inputs + pick[i].input].info |= CHILD_DROP;
        l->pick = more;
        gone = 0;
        for (size_t i = 0; i < picked; i++) gone += !known[i];
        Facts facts;
        if (g) gpu_choose(g, l, gone, &facts); else l->picked = choose(q, more, gone);
        for (size_t i = 0; i < picked; i++) if (!known[i]) { if (k < l->picked) pick[i] = more[k++]; else known[i] = 1; }
        l->pick = pick; l->picked = picked;
        if (g) gpu_pick(g, l);
        if (!k) break;
        l->known = known;
        go_on(l, g);
        const size_t late = look_again(l);
        if (goal == picked) goal = late;
        l->known = 0;
    }
    free(known); free(more);
    return goal;
}
/* A child that the reduced program has at the goal and the whole one too: the best, or if that isn't, any other. */
static int one_goal(Layer *l, Gpu *g, size_t goals, size_t width, Pick *best) {
    Pick *const pick = l->pick, *all = 0;
    const size_t picked = l->picked;
    size_t at = 0, n = 1;
    int found = 0;
    l->pick = best;
    for (;;) {
        l->picked = n - at < width ? n - at : width;
        if (g) gpu_pick(g, l);
        go_on(l, g);
        const size_t i = look_again(l);
        if (i < l->picked) { const Pick p = l->pick[i]; *best = p; found = 1; break; }
        at += l->picked;
        if (!all) {
            Child *child = g ? gpu_children(g, l->n * inputs) : l->child;
            if (!(all = malloc((goals + 1) * sizeof(Pick)))) die("not enough memory");
            at = n = 0;
            for (size_t k = 0; k < l->n * inputs; k++) if (child[k].info & CHILD_WON) all[n++] = (Pick){(u32)(k / inputs), (u32)(k % inputs)};
            if (g) free(child);
        }
        if (at == n) break;
        l->pick = all + at;
    }
    free(all);
    l->pick = pick; l->picked = picked;
    if (g) gpu_pick(g, l);
    return found;
}
/* Children at which the reduced program stopped, with an error or because their work didn't fit into a frame: does the whole
 * one stop there too? Up to 64 of the layer's are tried. Returns how many of them go on. */
static size_t stopped_alone(Layer *l, Gpu *g, size_t width, size_t errors) {
    enum { TRIED = 64 };
    static Pick few[TRIED];
    Pick *const pick = l->pick;
    const size_t picked = l->picked, n = l->n * inputs, step = errors / TRIED + 1;
    Child *child = g ? gpu_children(g, n) : l->child;
    size_t k = 0, seen = 0, alone = 0;
    for (size_t i = 0; i < n && k < TRIED && k < width; i++)
        if (child[i].info >> 24 && seen++ % step == 0) few[k++] = (Pick){(u32)(i / inputs), (u32)(i % inputs)};
    if (g) free(child);
    l->pick = few; l->picked = k;
    if (g) gpu_pick(g, l);
    go_on(l, g);
    for (size_t i = 0; i < k; i++) if (!(l->came[i] & (CAME_STOPPED | CAME_DEAD))) { alone++; put_other(few[i]); }
    l->pick = pick; l->picked = picked;
    if (g) gpu_pick(g, l);
    return alone;
}
static void write_path(const char *path, const u8 (*start)[2], size_t before, u32 parent, u32 input, size_t frames_last) {
    u16 *way = malloc(2 * (depth + 1) * SEEK_HOLD);
    size_t n = (depth + 1) * SEEK_HOLD;
    for (u32 h = 0; h < SEEK_HOLD; h++) way[depth * SEEK_HOLD + h] = pads[input];
    for (size_t d = depth; d-- > 0;) {
        for (u32 h = 0; h < SEEK_HOLD; h++) way[d * SEEK_HOLD + h] = pads[past[d].p[parent].input];
        parent = past[d].p[parent].parent;
    }
    n -= SEEK_HOLD - frames_last;
    FILE *f = fopen(path, "w");
    if (!f) die("cannot write the result");
    for (size_t i = 0; i < before; i++) fprintf(f, "%02x %02x\n", start[i][0], start[i][1]);
    for (size_t i = 0; i < n; i++) fprintf(f, "%02x %02x\n", way[i] & 255, way[i] >> 8);
    fclose(f);
    free(way);
}

int main(int argc, char **argv) {
    size_t width = 10000, frames = 1000, every = 10, more = 0, seen_mb = 256, stall = 0, rose = 0;
    i32 highest = -2147483647 - 1;
    const char *whole = 0, *again = 0, *again_rom = 0, *hand = 0;
    int patient = 0;
    FILE *samples = 0;
    const char *run = 0, *way = 0;
    u32 check = 0, quota = 0, dot = RT_DOT_OFFSET, get = RT_GET_FIRST, use_gpu = 0;
    if (argc < 4) die("usage: beam ROM.bin START.pads OUT.pads --pads 82,83 [options]; see beam.c");
    threads = (u32)sysconf(_SC_NPROCESSORS_ONLN);
    for (int i = 4; i < argc; i++) {
        const char *o = argv[i];
        if (!strcmp(o, "--gpu")) { use_gpu = 1; continue; }
        if (!strcmp(o, "--check")) { check = 1; continue; }
        if (!strcmp(o, "--patient")) { patient = 1; continue; }
        if (i + 1 >= argc) die("an option without its value");
        char *v = argv[++i];
        if (!strcmp(o, "--pads")) for (char *t = strtok(v, ","); t; t = strtok(0, ",")) { if (inputs == 256) die("more than 256 inputs"); pads[inputs++] = (u16)strtoul(t, 0, 16); }
        else if (!strcmp(o, "--width")) width = strtoull(v, 0, 0);
        else if (!strcmp(o, "--frames")) frames = strtoull(v, 0, 0);
        else if (!strcmp(o, "--quota")) quota = (u32)atoi(v);
        else if (!strcmp(o, "--threads")) threads = (u32)atoi(v);
        else if (!strcmp(o, "--seen")) seen_mb = strtoull(v, 0, 0);
        else if (!strcmp(o, "--whole")) whole = v;
        else if (!strcmp(o, "--hand")) hand = v;
        else if (!strcmp(o, "--sample")) { if (!(samples = fopen(v, "w"))) die("cannot write the --sample file"); }
        else if (!strcmp(o, "--tell")) { if (!(told.f = fopen(v, "wb"))) die("cannot write the --tell file"); }
        else if (!strcmp(o, "--told")) for (char *t = strtok(v, ","); t; t = strtok(0, ",")) { if (told.n == 64) die("more than 64 places after --told"); told.at[told.n++] = (u32)strtoul(t, 0, 16); }
        else if (!strcmp(o, "--stall")) stall = strtoull(v, 0, 0);
        else if (!strcmp(o, "--again")) again = v;
        else if (!strcmp(o, "--run")) run = v;
        else if (!strcmp(o, "--marks")) road.marks = v;
        else if (!strcmp(o, "--lens")) read_lens(v);
        else if (!strcmp(o, "--way")) way = v;
        else if (!strcmp(o, "--hold")) road.hold = strtoull(v, 0, 0);
        else if (!strcmp(o, "--from")) road.from = strtoull(v, 0, 0);
        else if (!strcmp(o, "--window")) road.window = strtoull(v, 0, 0);
        else if (!strcmp(o, "--again-rom")) again_rom = v;
        else if (!strcmp(o, "--more")) more = strtoull(v, 0, 0);
        else if (!strcmp(o, "--every")) every = strtoull(v, 0, 0);
        else if (!strcmp(o, "--dot-offset")) dot = (u32)atoi(v);
        else if (!strcmp(o, "--get-first")) get = (u32)atoi(v);
        else die("an option that beam doesn't know");
    }
    if (!inputs) die("no --pads");
    if (told.f && use_gpu) die("--tell is for a search on the processor");
    if (!threads || threads > 256) die("bad --threads");
    if (!width || width * inputs > 700000000u) die("--width times the inputs has to be below 700 million"); /* the card's table has 1.5 slots or more for each, and counts words in 32 bits */
    FILE *f = fopen(argv[1], "rb");
    if (!f || fread(&rom, sizeof rom, 1, f) != 1) die("cannot read the ROM file");
    fclose(f);
    entire = rom;
    if (whole) {
        if (!(f = fopen(whole, "rb")) || fread(&entire, sizeof entire, 1, f) != 1) die("cannot read the whole ROM file");
        fclose(f);
    }
    if (!(f = fopen(argv[check || (hand && !RT_PLAIN) ? 3 : 2], "r"))) die("cannot read the inputs");
    static u8 start[1 << 20][2];
    size_t before = 0;
    for (unsigned a, b; before < 1 << 20 && fscanf(f, "%x %x", &a, &b) == 2; before++) { start[before][0] = (u8)a; start[before][1] = (u8)b; }
    fclose(f);
    size_t known = 0; /* with --check: how many of the inputs are the start's, before the search */
    if (check) {
        if (!(f = fopen(argv[2], "r"))) die("cannot read the start's inputs");
        for (unsigned a, b; fscanf(f, "%x %x", &a, &b) == 2; ) known++;
        fclose(f);
    }
    Layer l = {0};
    RtState first;
    Ctx c;
#if RT_PLAIN
    static u8 given[RT_HAND + 1];
    if (!hand || !(f = fopen(hand, "rb"))) die("a plain search begins with --hand FILE");
    if (!rt_hand_in(&first, given, fread(given, 1, sizeof given, f))) die("the --hand file is not for this game");
    fclose(f);
    (void)c; (void)dot; (void)get; (void)check; (void)known;
#else
    i32 hits = 0; /* for clock.h: how far behind the place of sprite 0 its last hit was */
    const int marked = run && road.marks && road.window; /* then the start was played before */
    if (!marked && rt_init(&c, &entire, &first, 0, dot, get)) die("the machine stops at power-on");
    for (size_t i = 1; i < before && !marked; i++) {
        rt_context(&c, &entire, &first, start[i][0], start[i][1]);
        const u32 e = rt_frame(&c);
        if (e) { fprintf(stderr, "beam: error %u at %08X in frame %zu of the start\n", e, c.err_at, i); return 2; }
        if (hand && first.hit) hits = c.hit_dot - first.sprite[0] * (i32)LINE - first.sprite[3];
        if (check && i >= known) {
            const u32 pad = start[i][0] | (u32)start[i][1] << 8;
            seek_on(&first, pad);
            if (seek_dead(&first, pad)) return 1;
        }
    }
    if (check) {
        const u32 pad = before ? start[before - 1][0] | (u32)start[before - 1][1] << 8 : 0u;
        return seek_goal(&first, pad) && !seek_dead(&first, pad) ? 0 : 1;
    }
    if (hand) {
        static u8 given[RT_HAND];
        rt_hand_out(&first, hits, given);
        if (!(f = fopen(hand, "wb")) || fwrite(given, sizeof given, 1, f) != 1 || fclose(f)) die("cannot write the --hand file");
        return 0;
    }
#endif
    size_t slots = 1;
    while (seen_mb && slots * 16 <= seen_mb << 20) slots *= 2;
    Gpu *g = use_gpu ? gpu_open(width, quota, seen_mb ? slots : 0, whole != 0) : 0;
    if (g) gpu_put(g, &first);
    else { l.states = room(width * sizeof(RtState)); l.next = room(width * sizeof(RtState)); l.states[0] = first; }
    l.n = 1;
    l.pick = room((width + 1) * sizeof(Pick));
    if (whole) {
        void *lib = again ? dlopen(again, RTLD_NOW) : 0;
        if (!lib || !(l.again = (u32 (*)(const RtRom *, RtState *, u32, const Child *))dlsym(lib, "play_again"))) die("--whole needs the library that again.c makes: --again");
        if (!again_rom || !(f = fopen(again_rom, "rb")) || fread(&blocks, sizeof blocks, 1, f) != 1) die("cannot read the --again-rom file");
        fclose(f);
        l.came = room((width + 1) * 4);
        other.out = argv[3];
    }
    Choice q = {0};
    u64 total = 0, errors = 0;
    size_t doubt = 0; /* from this layer on, the next errors are looked at */
    if (!g) {
        q.child = l.child = room(width * inputs * sizeof(Child));
        q.quota = quota;
        q.a = room(width * inputs * sizeof(Cand));
        q.b = room(width * inputs * sizeof(Cand));
        q.win = room(width * inputs);
        q.place = room((width * inputs / BLOCK_ + 1) * PARTS * sizeof(size_t));
        q.to = room((width * inputs / BLOCK_ + 1) * sizeof(size_t));
        q.keys = room((width + 1) * 8);
        if (seen_mb) { q.seen = room(slots * 8); q.seen_mask = slots - 1; }
#if SEEK_SHARE
        q.had = room(HAD_SLOTS * sizeof(u64));
#endif
    }
    if (!road.hold || (g && road.hold > 1)) die("bad --hold: it is for the processor");
    if (road.hold > 1 && !whole) l.kept = room(width * sizeof(RtState));
    if (run) {
        u16 *other_way = 0;
        if (g || whole) die("--run is for the processor, and a program without a reduction");
        road.n = read_way(run, &road.pad);
        if (way && read_way(way, &other_way) < road.from) die("--from is behind the end of --way");
        if (road.marks && road.window) take_known(&l, &first, other_way); else play_known(&l, &first, other_way);
        printf("run: %zu inputs, score %d, %s\n", road.n, road.arrives ? road.ends : road.top[road.n], road.arrives ? "arrives" : "doesn't arrive");
        if (!road.window) {
            printf("top:");
            for (size_t i = 0; i <= road.n; i++) printf(" %d", road.top[i]);
            printf("\n0 layers, %llu frames\n", (unsigned long long)road.frames);
            return 0;
        }
        if (!way && road.from > road.n) die("--from is behind the end of --run");
        l.states[0] = first;
        before = 0; /* the result begins at --from */
        if (road.arrives) frames = road.from + 1 < road.n ? road.n - road.from - 1 : 0; /* only what arrives sooner */
    }
    past = calloc(frames + 1, sizeof *past);
    const double c0 = cpu_now();
    double t0 = now(), t_expand = 0, t_choose = 0, t_follow = 0;
    size_t found = 0, answer = 0;
    int exact = !whole && !run && road.hold == 1;
    for (depth = 0; depth < frames && l.n; ) {
        double t = now();
        l.held = depth % road.hold ? past[depth - 1].p : 0;
        l.hold = (u32)road.hold; l.phase = (u32)((depth + 1) % road.hold);
        if (g) gpu_expand(g, &l); else each((l.n + chunk_of(l.n) - 1) / chunk_of(l.n), cpu_expand_part, &l);
        t_expand += now() - t; t = now();
        Facts facts;
        if (g) gpu_choose(g, &l, width, &facts);
        else {
            q.n = l.n * inputs;
            look(l.child, q.n, &facts);
            l.picked = choose(&q, l.pick, width);
            facts.twins = q.twins; facts.old = q.old; facts.lost = q.lost; facts.top = q.top;
        }
        total += facts.frames * SEEK_HOLD;
        errors += facts.errors;
        if (facts.goals && !found) {
            Pick best = {(u32)(facts.goal_at / inputs), (u32)(facts.goal_at % inputs)};
            if (whole && !one_goal(&l, g, facts.goals, width, &best)) facts.goals = 0;
            else write_path(argv[3], (const u8 (*)[2])start, before, best.parent, best.input, SEEK_HOLD);
        }
        if (facts.goals && !found) {
            found = facts.goals; answer = depth + 1;
            printf("goal after %zu inputs, frame %zu from power-on, in %zu ways%s%s\n", answer, before + answer * SEEK_HOLD, found, exact ? "; nothing was left out, so no way with these inputs is shorter, if states with the same memory go on alike" : "", exact && RT_PLAIN ? " and the lift is right" : "");
            fflush(stdout);
        }
        if (found && depth + 1 >= answer + more) { t_choose += now() - t; depth++; break; }
        const size_t m = l.picked;
        if (facts.lost || facts.errors) exact = 0; /* somebody was left out */
        if (whole && !patient && facts.errors && (facts.errors * 8 >= l.n * inputs || depth >= doubt)) {
            doubt = depth + 16;
            const size_t alone = stopped_alone(&l, g, width, facts.errors);
            if (alone) {
                printf("the reduced program stops at frame %zu where the whole one goes on: in %zu of at most 64 tries, for %llu children\n", before + (depth + 1) * SEEK_HOLD, alone, (unsigned long long)facts.errors);
                return 3;
            }
        }
        t_choose += now() - t; t = now();
        go_on(&l, g);
        if (whole) {
            const size_t late = refill(&l, g, &q, look_again(&l)); /* a goal that the reduced program didn't see */
            if (late < m && !found) {
                found = 1; answer = depth + 1;
                write_path(argv[3], (const u8 (*)[2])start, before, l.pick[late].parent, l.pick[late].input, SEEK_HOLD);
                printf("goal after %zu inputs, frame %zu from power-on, seen only by the whole program\n", answer, before + answer * SEEK_HOLD);
                fflush(stdout);
            }
            if (!patient && others > 64u + played_again / 256u) {
                printf("the reduced program differs from the whole one: %zu of %zu winners by frame %zu\n", others, played_again, before + (depth + 1) * SEEK_HOLD);
                return 3;
            }
        }
        if (told.f) tell(&l);
        past[depth].p = malloc((m ? m : 1) * sizeof(Pick)); past[depth].n = m;
        memcpy(past[depth].p, l.pick, m * sizeof(Pick));
        if (g) gpu_swap(g); else { RtState *x = l.states; l.states = l.next; l.next = x; }
        t_follow += now() - t;
        l.n = m;
        depth++;
        if (found && depth >= answer + more) break;
        if (run && (depth == road.window || depth % LOOKS == 0)) {
            if (mend(&l, argv[3])) {
                printf("mended: %zu inputs, score %d, from %zu to %zu, %zu left out\n", road.length, road.ends, road.from, road.until, road.left_out);
                found = 1;
            }
            if (found || depth == road.window) break;
        }
        if (facts.top > highest) { highest = facts.top; rose = depth; }
        if (stall && depth >= rose + stall) break;
        if (samples && m && depth % 64 == 0) sample(samples, m);
        if (m && depth % 64 == 0) prune();
        if (every && depth % every == 0) {
            const double s = now() - t0;
            fprintf(stderr, "%5zu: %zu states, %llu equal, %llu seen before, best score %d, %.0f frames/s\n", depth, m, (unsigned long long)facts.twins, (unsigned long long)facts.old, facts.top, (double)total / s);
        }
    }
    total += road.frames;
    if (run && !found) for (u32 i = 0; i < 2u; i++) {
        const Reach *r = i ? &last : &most;
        if (!r->by || (i && last.at == most.at)) continue;
        printf("ahead: by %zu after %zu inputs, score %d\n", r->by, r->at, r->score);
        write_run(argv[3], i ? ".last" : ".most", r->way, r->n, 0, 0);
    }
    const double s = now() - t0, cs = cpu_now() - c0;
    printf("%zu layers, %llu frames in %.2f s: %.0f frames/s, %.0f per second of processor time (playing on %.2f s, choosing %.2f s, playing the winners again %.2f s)\n", depth, (unsigned long long)total, s, (double)total / s, (double)total / cs, t_expand, t_choose, t_follow);
    if (errors) printf("%llu children were dropped because the machine doesn't model what they do%s\n", (unsigned long long)errors, RT_TIMED ? "" : ", or because their work doesn't fit into a frame, which lift = clock would play (not on an MMC3)");
    if (others) printf("%zu of %zu winners came out otherwise in the whole program, which decided\n", others, played_again);
    if (stopped) printf("%zu winners were given up: the whole program stops there, or its work doesn't fit into the frame\n", stopped);
    if (!found) printf(l.n ? "no goal in %zu layers\n" : "no goal: nothing was left to try after %zu layers\n", depth);
    if (told.f && fclose(told.f)) die("cannot write the --tell file");
    if (g) gpu_close(g);
    if (team.count) finish_team();
    return found ? exact ? 4 : 0 : exact ? 5 : 1;
}
