/*
 * mend.h: a part of beam.c. A short search that begins in the middle of a run which is known, and looks for a way to be ahead of
 * it: --run FILE [--way FILE] --from N --window N [--marks FILE] [--hold N] [--lens BYTES]. improve.py puts many of them together.
 *
 * The files have inputs after the start, one line for each layer of the search. The search begins after the first N of --way, or
 * else of --run, and lasts for a window. A state is ahead of the run by L layers if its score is at least the highest that the
 * run has had L layers later. Behind the best of those in the last layer, one for each niche, the rest of the run is played: without
 * its next L inputs, or a few less, and as it is. If it arrives sooner, or at the same time with a higher score, that is the
 * answer. If it doesn't, because a timer or an enemy is elsewhere, it may still have stayed ahead for a while. The ways to the
 * state that was ahead the most, and to the last one that was ahead by half of that, go to OUT.most and OUT.last, for other
 * searches to begin from.
 *
 * So a state is as good as another here if the score says so and the rest of the run arrives from it. Its memory is not compared:
 * a counter of frames alone makes it different.
 *
 * A run that doesn't arrive yet is known up to its highest score. Whoever has a higher one is ahead.
 *
 * --marks: with --window 0 the run is only played, and the file gets what that brings and a state for every 32 layers. With a window
 * the search takes it from there and plays no more than the way from the last of these states to its beginning.
 *
 * --hold: states choose their input only in every Nth layer and keep it in between. --lens: other niches than the question's.
 */
#ifndef ROUTE_MEND_H
#define ROUTE_MEND_H

enum { TRIED_STATES = 16, BEHIND = 32 /* a rest that is behind the run for so many layers is given up */, LOOKS = 16 /* so often it looks who is ahead */, MARK = 32 };
static struct {
    u16 *pad;
    i32 *top;          /* the highest score after so many inputs or fewer */
    size_t n, from, window, hold;
    int arrives, niches; /* do they tell states apart? */
    u64 frames;        /* played here */
    const char *marks;
    size_t until, left_out, length; /* the answer: where the old run goes on, and how long the new one is */
    i32 ends;          /* its score at the goal */
} road = {.hold = 1};

static size_t read_way(const char *path, u16 **way) {
    FILE *f = fopen(path, "r");
    size_t n = 0, space = 0;
    if (!f) die("cannot read the --run or --way file");
    for (unsigned a, b; fscanf(f, "%x %x", &a, &b) == 2; n++) {
        if (n == space && !(*way = realloc(*way, 2 * (space = 2 * space + 1024)))) die("not enough memory");
        (*way)[n] = (u16)(a | b << 8);
    }
    fclose(f);
    return n;
}
/* --lens 86:0,CE:3: niches by this memory instead of the question's, here without the lowest 3 bits of $CE. */
static void read_lens(char *v) {
    for (char *t = strtok(v, ","); t && lens.n < LENS_BYTES; t = strtok(0, ","), lens.n++)
        if (sscanf(t, "%x:%u", &lens.at[lens.n], &lens.less[lens.n]) != 2 || lens.less[lens.n] > 7u) die("a bad --lens");
}
/* One layer more on the whole program: what came_out says. */
static u32 play_on(const Layer *l, RtState *s, u16 pad) {
    static const Child nothing;
    (void)l;
    road.frames += SEEK_HOLD;
    follow(&rom, s, pad);
    return came_out(s, pad, &nothing);
}
typedef struct { u64 size, n, arrives, niches; int64_t ends; u64 none[3]; } Marks; /* then n + 1 highest scores, and the states from a multiple of 64 bytes on */
static size_t states_at(size_t n) { return (sizeof(Marks) + 4 * (n + 1) + 63) / 64 * 64; }
static void write_marks(const RtState *state) {
    const Marks m = {sizeof(RtState), road.n, (u64)road.arrives, (u64)road.niches, road.ends};
    FILE *f = fopen(road.marks, "wb");
    if (!f || fwrite(&m, sizeof m, 1, f) != 1 || fwrite(road.top, 4, road.n + 1, f) != road.n + 1 || fseek(f, (long)states_at(road.n), SEEK_SET)
        || fwrite(state, sizeof *state, road.n / MARK + 1, f) != road.n / MARK + 1 || fclose(f)) die("cannot write the --marks file");
}
static const Marks *read_marks(void) {
    size_t size = 0;
    const Marks *m = rt_map(road.marks, &size);
    if (!m || size < sizeof *m || m->size != sizeof(RtState) || size != states_at(m->n) + (m->n / MARK + 1) * sizeof(RtState)) die("the --marks file is not for this run");
    return m;
}
/* As play_known, with what was written when the run was played. */
static void take_known(const Layer *l, RtState *s, const u16 *way) {
    const Marks *m = read_marks();
    const RtState *state = (const RtState *)((const char *)m + states_at(m->n));
    if (m->n != road.n) die("the --marks file is not for this run");
    road.top = (i32 *)(m + 1); road.arrives = (int)m->arrives; road.ends = (i32)m->ends; road.length = road.n;
    road.niches = !lens.n && m->niches;
    for (size_t i = 1; i <= road.n / MARK && lens.n; i++) road.niches |= niche_of(&state[i], 0) != niche_of(&state[0], 0);
    size_t same = 0; /* so far the way is the run's */
    while (same < road.from && same < road.n && (!way || way[same] == road.pad[same])) same++;
    size_t i = same / MARK * MARK;
    *s = state[i / MARK];
    for (; i < road.from && (way || i < road.n); i++) if (play_on(l, s, (way ? way : road.pad)[i]) & (CAME_STOPPED | CAME_DEAD)) die("the --way stops");
}
/* Plays the run, and leaves in `s` the state from which the search begins. */
static void play_known(const Layer *l, RtState *s, const u16 *way) {
    RtState t = *s;
    const u32 niche = niche_of(&t, 0);
    if (!(road.top = malloc(4 * (road.n + 1)))) die("not enough memory");
    road.top[0] = seek_score(&t, 0);
    RtState *state = room((road.n / MARK + 1) * sizeof t);
    state[0] = t;
    for (size_t i = 0; i < road.n && !road.arrives; i++) {
        if (i == road.from && !way) *s = t;
        const u32 r = play_on(l, &t, road.pad[i]);
        if (r & (CAME_STOPPED | CAME_DEAD)) { road.n = i; break; }
        const i32 v = seek_score(&t, road.pad[i]);
        road.top[i + 1] = v > road.top[i] ? v : road.top[i];
        road.niches |= niche_of(&t, road.pad[i]) != niche;
        if ((i + 1) % MARK == 0) state[(i + 1) / MARK] = t;
        if (r & CAME_GOAL) { road.arrives = 1; road.n = i + 1; road.ends = v; }
    }
    if (road.from == road.n && !way) *s = t;
    road.length = road.n;
    if (road.marks) write_marks(state);
    if (way) for (size_t i = 0; i < road.from; i++) if (play_on(l, s, way[i]) & (CAME_STOPPED | CAME_DEAD)) die("the --way stops");
}
/* The highest score of the run by layer `at`. After its end it stands still. */
static i32 top_at(size_t at) { return road.top[at < road.n ? at : road.n]; }
/* By how many layers is a state with this score ahead at layer `at`? *near: where to look first, and what was found. Whoever
 * is further than a run that doesn't arrive is always ahead. */
static size_t ahead_by(i32 score, size_t at, size_t *near) {
    size_t k = *near > at ? *near : at;
    if (!road.arrives && score > road.top[road.n]) return at < road.n ? road.n - at + 1 : 1;
    if (k > road.n) k = road.n;
    while (k > at && top_at(k) > score) k--;
    while (k < road.n && top_at(k + 1) <= score) k++;
    *near = k;
    return k > at && top_at(k) <= score ? k - at : 0;
}
/* The states that are worth going on from: that which is ahead the most, and the last one that is ahead by half of that. */
typedef struct { size_t by, at, n; i32 score; u16 *way; } Reach;
static Reach most, last;
/* Beyond the end of a run that doesn't arrive the score counts, and then the time. */
static int beyond(i32 score) { return !road.arrives && score > road.top[road.n]; }
static int is_more(size_t by, size_t at, i32 score) {
    if (!most.by) return 1;
    if (beyond(score) || beyond(most.score)) return score > most.score || (score == most.score && at < most.at);
    return by > most.by || (by == most.by && at > most.at);
}
static void keep_reach(Reach *r, size_t by, i32 score, u32 k, size_t less, size_t rest) {
    r->by = by; r->score = score; r->n = depth + rest; r->at = road.from + r->n;
    if (!(r->way = realloc(r->way, 2 * r->n + 2))) die("not enough memory");
    way_to(depth, k, r->way);
    for (size_t i = 0; i < rest; i++) { const size_t g = road.from + depth + i + less; r->way[depth + i] = road.pad[g < road.n ? g : road.n - 1]; }
}
static void reached(size_t by, i32 score, u32 k, size_t less, size_t rest) {
    const size_t at = road.from + depth + rest;
    if (!by) return;
    if (is_more(by, at, score)) keep_reach(&most, by, score, k, less, rest);
    if (2 * last.by < most.by || (2 * by >= most.by && at > last.at)) keep_reach(&last, by, score, k, less, rest);
}
/* The rest of the run from state k of this layer, without the next `less` inputs. Is it the best so far? */
static int rest_fits(const Layer *l, u32 k, size_t less) {
    const size_t at = road.from + depth;
    RtState s = l->states[k];
    size_t near = at, by[2] = {0, 0}, n[2] = {0, 0};
    i32 score[2] = {0, 0};
    for (size_t i = at, behind = 0; i < road.length && behind < BEHIND; i++) {
        const u16 pad = road.pad[i + less < road.n ? i + less : road.n - 1];
        const u32 r = play_on(l, &s, pad);
        if (r & (CAME_STOPPED | CAME_DEAD)) break;
        const i32 v = seek_score(&s, pad);
        if (r & CAME_GOAL) {
            if (i + 1 == road.length && v <= road.ends) return 0;
            road.length = i + 1; road.ends = v; road.until = at; road.left_out = less;
            return 1;
        }
        const size_t b = ahead_by(v, i + 1, &near);
        behind = v < top_at(i + 1) ? behind + 1 : 0;
        if (b && b >= by[0]) { by[0] = b; n[0] = i + 1 - at; score[0] = v; }
        if (b && 2 * b >= by[0]) { by[1] = b; n[1] = i + 1 - at; score[1] = v; }
    }
    for (u32 i = 0; i < 2u; i++) reached(by[i], score[i], k, less, n[i]);
    return 0;
}
/* The states of the layer that was just reached, the best first. */
typedef struct { i32 score; u32 niche, at; } Front;
static int by_front(const void *x, const void *y) {
    const Front *a = x, *b = y;
    return a->score != b->score ? (a->score > b->score ? -1 : 1) : a->at < b->at ? -1 : a->at > b->at;
}
static void write_run(const char *path, const char *end, const u16 *way, size_t n, size_t rest, size_t length) {
    char name[4096];
    snprintf(name, sizeof name, "%s%s", path, end);
    FILE *f = fopen(name, "w");
    if (!f) die("cannot write the result");
    for (size_t i = 0; i < n; i++) fprintf(f, "%x %x\n", way[i] & 255, way[i] >> 8);
    for (size_t i = rest; i < length; i++) { const u16 p = road.pad[i + road.left_out < road.n ? i + road.left_out : road.n - 1]; fprintf(f, "%x %x\n", p & 255, p >> 8); }
    fclose(f);
}
/* Who is ahead in this layer? In the last one it tries the rest of the run behind the best states. Is one the answer? Then it is
 * written to `out`. */
static int mend(const Layer *l, const char *out) {
    const size_t at = road.from + depth;
    Front *all = malloc((l->n + 1) * sizeof *all);
    if (!all) die("not enough memory");
    for (size_t i = 0; i < l->n; i++) {
        const u32 pad = pads[past[depth - 1].p[i].input];
        all[i] = (Front){seek_score(&l->states[i], pad), niche_of(&l->states[i], pad), (u32)i};
    }
    qsort(all, l->n, sizeof *all, by_front);
    size_t near = at, tried = 0, best = l->n;
    if (l->n) reached(ahead_by(all[0].score, at, &near), all[0].score, all[0].at, 0, 0);
    u32 niche[TRIED_STATES];
    for (size_t i = 0; depth == road.window && road.arrives && i < l->n && tried < TRIED_STATES && all[i].score > top_at(at); i++) {
        size_t k = 0;
        while (k < tried && niche[k] != all[i].niche) k++;
        if (road.niches && k < tried) continue;
        niche[tried++] = all[i].niche;
        const size_t by = ahead_by(all[i].score, at, &near);
        for (size_t less = by; ; less--) {
            if (rest_fits(l, all[i].at, less)) best = all[i].at;
            if (!less || less + 2 == by) break;
        }
        if (by > 2 && rest_fits(l, all[i].at, 0)) best = all[i].at;
    }
    free(all);
    if (best == l->n) return 0;
    u16 *way = malloc(2 * depth);
    if (!way) die("not enough memory");
    way_to(depth, (u32)best, way);
    write_run(out, "", way, depth, at, road.length);
    free(way);
    return 1;
}
#endif
