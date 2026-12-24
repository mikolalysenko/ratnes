/* layers.c: from saved states, input that reaches a goal early. It goes layer by layer and keeps the
 * best states of each layer (a beam search).
 *
 *   layers ROM --load STATE[@FRAMES] .. --key HEX[:MASK],.. --goal ADDR=VAL,.. --pads HEX,.. --max FRAMES
 *          [--width N] [--least ADDR=VAL,..] [--avoid ADDR=VAL ..] [--inside ADDR=VAL,..] [--play ADDR=VAL,..]
 *          [--go FILE --go-key HEX,.. [--go-alt ADDR=VAL,..] [--lost N]] [--then] [--again ADDR=VAL,..]
 *          [--best N [--vary HEX,..]] [--after N] [--niche HEX[:MASK],.. --per N] [--within N]
 *          [--set ADDR=VAL ..]
 *          [--miss-tile HEX] [--hit-row N] [--hit-col N] [--out PADS] [--save STATE] [--progress N] [--stop N]
 *
 * Layer t holds the states after t steps, one for each different value of the key bytes under their
 * masks: the one with the best rank stands for all others. So a run that it finds is real (it is
 * replayed from the start before it is reported), but "not reached" proves nothing.
 *
 * --load can be given up to 64 times; FRAMES is how much later than the first a start is.
 *
 * The goal: all --goal bytes have their values and all --least bytes are at least theirs. --avoid drops
 * a state in which one byte has its value, --inside one that is not the goal and in which not all bytes
 * have theirs: say one that leaves the room by another door. With --then the run goes on without input
 * until the player has control again (as --play says, or --again if that looks different there), and what
 * counts is the time until then plus the steps to go from there. After the first goal come --after more
 * layers, and a sum may then be that much worse than this goal's total even if --max is less. --best N
 * reports the N best goals that differ in the number of steps or in a byte of --vary; files then get
 * the endings .1, .2 and so on. With --apart two states that came from different starts are never taken
 * for the same: say if the game's objects do something else from each start and aren't in the key.
 *
 * The rank of a state, the lower the better, is the frames so far + the steps to go. Those come from
 * the table --go by walk.c, which leaves out the game's objects, by the bytes of --go-key. A state that
 * isn't in it is looked up again with the bytes of --go-alt. If that fails too, it keeps the sum of the
 * state before it for --lost steps with control (12 if not given), as when the player is pushed; after
 * that the sum grows by one a step. A state whose sum exceeds --max is dropped. A layer wider than
 * --width keeps the states with the best rank. With --niche at most --per states stay that agree in
 * those bytes: say in what the game's objects do, so that the search doesn't bet all on one course of
 * events that looks best for now. --within N drops states whose rank is more than N behind the best.
 *
 * What else has to be done, such as a fight, only the game's own file can say: build with
 * -DGAME='"file.inc"'. It defines the five functions that stand below with their plain meaning.
 *
 * --play says when the player has control; at other times the only input is the first of --pads, and
 * all of page zero is the key. Cartridge RAM may change only while the player has no control; the
 * replay checks that too. --progress prints every N steps the number of states and the best and the
 * worst rank kept. --stop N ends the search with layer N and reports its best state in place of a goal,
 * to see what the search holds for good.
 */
#include "banked.h"
#include "keys.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define MAX_STEPS 60000u
#define RANKS 65536u
#define WRAMS_MAX 4096u
#define THEN_MAX 1200u
#define STARTS_MAX 64
#define GOALS_MAX 64
#define NEVER 0xFFFFFFFFu
typedef struct {
    uint8_t ram[BK_RAM], rest[sizeof(BkState) - BK_RAM - BK_WRAM];
    uint32_t frames, sum, rank, from; /* sum: frames + steps to go */
    uint16_t lost, wram;
    uint8_t pad, start;
} Node;
typedef struct { uint64_t hash; uint32_t steps; } Go;
typedef struct { uint64_t hash; uint32_t at; } Slot;
typedef struct { uint64_t kind; uint32_t step, from, frames, wait, total; uint8_t pad; } Goal;

static BkRom rom;
static BkRun run;
static Keys key, goal, least, avoid, inside, play, again, go_key, go_alt, vary, niche;
static BkState starts[STARTS_MAX];
static uint32_t start_frames[STARTS_MAX];
static Goal goals[GOALS_MAX];
static int nstarts, ngoals, goals_max = 1, then, apart, stopped_early;
static Go *go;
static uint32_t go_slots, lost_max = 12;
static uint8_t (*wrams)[BK_WRAM]; /* the different contents of cartridge RAM seen so far */
static uint32_t nwrams;
static uint8_t pads[64];
static int npads;

static int fail(const char *what) { fprintf(stderr, "%s\n", what); exit(1); }
static void *need(size_t n) { void *p = malloc(n); if (!p) fail("out of memory"); return p; }

static void pack(Node *d, const BkState *s) {
    memcpy(d->ram, s->ram, BK_RAM);
    memcpy(d->rest, (const uint8_t *)s + BK_RAM + BK_WRAM, sizeof d->rest);
}
static void unpack(BkState *s, const Node *d) {
    memcpy(s->ram, d->ram, BK_RAM);
    memcpy(s->wram, wrams[d->wram], BK_WRAM);
    memcpy((uint8_t *)s + BK_RAM + BK_WRAM, d->rest, sizeof d->rest);
}
static uint16_t wram_index(const uint8_t *w, uint32_t guess) {
    if (guess < nwrams && !memcmp(wrams[guess], w, BK_WRAM)) return (uint16_t)guess;
    for (uint32_t i = nwrams; i-- > 0;) if (!memcmp(wrams[i], w, BK_WRAM)) return (uint16_t)i;
    if (nwrams == WRAMS_MAX) fail("cartridge RAM takes too many values");
    memcpy(wrams[nwrams], w, BK_WRAM);
    return (uint16_t)nwrams++;
}

/* --- the table of steps to go */

static uint32_t slot_of(uint64_t h) {
    uint32_t k = (uint32_t)(h >> 9) & (go_slots - 1u);
    while (go[k].hash && go[k].hash != h) k = (k + 1u) & (go_slots - 1u);
    return k;
}
static int load_go(const char *path) {
    FILE *f = fopen(path, "rb");
    if (!f || fseek(f, 0, SEEK_END)) return 0;
    long len = ftell(f);
    rewind(f);
    if (len <= 0 || len % 12) return 0;
    go_slots = 1;
    while (go_slots < (uint32_t)(len / 12) * 2u) go_slots <<= 1;
    go = calloc(go_slots, sizeof *go);
    if (!go) return 0;
    uint8_t b[12];
    while (fread(b, 1, 12, f) == 12) {
        uint64_t h = 0;
        uint32_t v = 0;
        for (int i = 7; i >= 0; i--) h = h << 8 | b[i];
        for (int i = 3; i >= 0; i--) v = v << 8 | b[8 + i];
        uint32_t k = slot_of(h);
        if (!go[k].hash || v < go[k].steps) go[k] = (Go){h, v};
    }
    fclose(f);
    return 1;
}
static int to_go(const uint8_t *m, uint32_t *steps) {
    uint8_t b[KEYS_MAX];
    keys_take(&go_key, m, b);
    uint32_t k = slot_of(keys_hash_bytes(b, go_key.n));
    if (!go[k].hash && go_alt.n) {
        for (int i = 0; i < go_key.n; i++) for (int j = 0; j < go_alt.n; j++) if (go_key.a[i] == go_alt.a[j]) b[i] = go_alt.v[j];
        k = slot_of(keys_hash_bytes(b, go_key.n));
    }
    *steps = go[k].steps;
    return go[k].hash != 0;
}

/* --- what only the game's own file knows */

#ifdef GAME
#include GAME
#else
/* An option of its own: 1 if taken, 0 if unknown, -1 if its value is bad. */
static int game_option(const char *o, char *v) { (void)o; (void)v; return 0; }
/* More conditions for the goal, and for a state to be kept at all. */
static int game_goal(const uint8_t *ram) { (void)ram; return 1; }
static int game_keep(const uint8_t *ram) { (void)ram; return 1; }
/* Steps to go with all that is still to be done, given the steps to go without it; NEVER: drop the state. */
static uint32_t game_rest(const uint8_t *ram, uint32_t rest) { (void)ram; return rest; }
/* A few words about the best state of a layer, for --progress. */
static void game_show(const uint8_t *ram) { (void)ram; }
#endif

/* --- goal and rank */

static int reached(const uint8_t *m) {
    if (!keys_hold(&goal, m)) return 0;
    for (int i = 0; i < least.n; i++) if (m[least.a[i]] < least.v[i]) return 0;
    return game_goal(m);
}
/* Sets frames, sum, lost and rank of a state that came from `old` in a step of `took` frames; 0: drop it. */
static int judge(Node *d, const Node *old, uint32_t took, int playing) {
    uint32_t more;
    d->frames = old->frames + took;
    d->sum = old->sum + took - 1u; /* a step counts as one frame in the table */
    d->lost = old->lost;
    d->rank = old->rank + took - 1u;
    if (!playing) return 1;
    if (!go) d->sum = d->frames;
    else if (to_go(d->ram, &more)) { d->sum = d->frames + more; d->lost = 0; }
    else if (++d->lost > lost_max) { d->lost = (uint16_t)lost_max; d->sum++; }
    more = game_rest(d->ram, d->sum - d->frames);
    if (more == NEVER) return 0;
    d->rank = d->frames + more < RANKS ? d->frames + more : RANKS - 1u;
    return 1;
}

/* --- goals */

/* From a goal state on without input until the player has control; the frames it took. */
static uint32_t go_on(BkState *s, uint32_t *steps) {
    uint32_t f = 0;
    *steps = 0;
    while (!keys_hold(&again, s->ram) && *steps < THEN_MAX) {
        run.late = 0;
        if (bk_step(&rom, &run, s, pads[0], 0)) break;
        f += run.frames;
        ++*steps;
    }
    return f;
}
static uint64_t kind_of(const uint8_t *m, uint32_t steps) {
    uint8_t b[KEYS_MAX + 4];
    for (int i = 0; i < 4; i++) b[i] = (uint8_t)(steps >> 8 * i);
    keys_take(&vary, m, b + 4);
    return keys_hash_bytes(b, vary.n + 4);
}
/* Takes a goal state into the list if it is among the best. */
static void add_goal(const BkState *found, uint32_t t, uint32_t from, uint32_t frames, uint8_t pad) {
    static uint64_t tried[1024];
    static uint32_t tried_frames[1024], tried_step, ntried;
    if (tried_step != t) { tried_step = t; ntried = 0; }
    const uint64_t first = kind_of(found->ram, 0);
    for (uint32_t i = 0; i < ntried; i++) if (tried[i] == first && frames >= tried_frames[i]) return;
    if (ntried < 1024u) { tried[ntried] = first; tried_frames[ntried++] = frames; }
    BkState s = *found;
    uint32_t steps = 0, more = 0, wait = 0;
    if (then) {
        wait = go_on(&s, &steps);
        if (!keys_hold(&again, s.ram)) return;
        if (go && !to_go(s.ram, &more)) more = 0;
    }
    const Goal g = {kind_of(s.ram, t + steps), t, from, frames, steps, frames + wait + more, pad};
    int at = ngoals;
    for (int i = 0; i < ngoals; i++) if (goals[i].kind == g.kind) at = i;
    if (at == ngoals && ngoals < goals_max) ngoals++;
    else {
        if (at == ngoals) at--;
        if (goals[at].total <= g.total) return;
    }
    for (; at && goals[at - 1].total > g.total; at--) goals[at] = goals[at - 1];
    goals[at] = g;
}

static int write_pads(const char *path, const uint8_t *p, const uint8_t *took, uint32_t n) {
    FILE *f = fopen(path, "w");
    if (!f) return 0;
    for (uint32_t u = 0; u < n; u++) for (uint32_t i = 0; i < took[u]; i++) fprintf(f, "%02x 00\n", p[u]); /* one line a frame */
    return !fclose(f);
}
static const char *name_of(const char *base, int i, char *buf, size_t n) {
    if (goals_max > 1) snprintf(buf, n, "%s.%d", base, i + 1);
    else snprintf(buf, n, "%s", base);
    return buf;
}

/* Replays goal i from its start and reports it. */
static int report(int i, uint32_t **from, uint8_t **how, const char *out, const char *save) {
    const Goal *g = &goals[i];
    const uint32_t found = g->step, all = found + g->wait;
    uint8_t *path = need(all + 1u), *took = need(all + 1u);
    uint32_t at = g->from;
    memset(path + found, pads[0], g->wait + 1u);
    path[found - 1u] = g->pad;
    for (uint32_t u = found - 1u; u; u--) { path[u - 1u] = how[u][at]; at = from[u][at]; }
    at = from[0][at];
    BkState s = starts[at];
    uint32_t frames = start_frames[at], there = 0;
    for (uint32_t u = 0; u < all; u++) {
        run.late = 0;
        BkError e = bk_step(&rom, &run, &s, path[u], 0);
        if (e) { printf("the replay stops: %s\n", bk_error(e)); return 0; }
        frames += run.frames;
        took[u] = (uint8_t)run.frames;
        if (u + 1u == found) { there = frames; if (!stopped_early && !reached(s.ram)) { printf("the replay misses the goal\n"); return 0; } }
    }
    if (goals_max > 1) printf("%d: from start %u, ", i + 1, at + 1u);
    printf("reached after %u steps, %u frames", found, there);
    if (then) printf("; control again after %u steps, %u frames, and with the steps to go from there %u", all, frames, g->total);
    printf("\npads:");
    for (uint32_t u = 0, c = 0; u < found; u++) { c++; if (u + 1u == found || path[u + 1u] != path[u]) { printf(" %02Xx%u", path[u], c); c = 0; } }
    puts("");
    char buf[1024];
    int ok = !out || write_pads(name_of(out, i, buf, sizeof buf), path, took, all);
    if (save) {
        FILE *f = fopen(name_of(save, i, buf, sizeof buf), "wb");
        if (!f || fwrite(&s, 1, sizeof s, f) != sizeof s || fclose(f)) ok = 0;
    }
    free(path);
    free(took);
    if (!ok) printf("cannot write the files\n");
    return ok;
}

/* --- the search */

/* Of the m states in the order of `pick`, keeps the first `per` of each niche; uses `seen` for counting. */
static uint32_t thin(const Node *nodes, uint32_t *pick, uint32_t m, uint32_t per, Slot *seen, uint32_t slots) {
    uint32_t left = 0;
    memset(seen, 0, (size_t)slots * sizeof *seen);
    for (uint32_t i = 0; i < m; i++) {
        uint8_t b[KEYS_MAX];
        keys_take(&niche, nodes[pick[i]].ram, b);
        const uint64_t h = keys_hash_bytes(b, niche.n);
        uint32_t k = (uint32_t)(h >> 9) & (slots - 1u);
        while (seen[k].hash && seen[k].hash != h) k = (k + 1u) & (slots - 1u);
        seen[k].hash = h;
        if (seen[k].at++ < per) pick[left++] = pick[i];
    }
    return left;
}

static int add_start(char *v) {
    char *at = strrchr(v, '@');
    if (nstarts == STARTS_MAX) return 0;
    if (at) { *at = 0; start_frames[nstarts] = (uint32_t)strtoul(at + 1, 0, 10); }
    return keys_load_state(v, &starts[nstarts++]);
}

int main(int argc, char **argv) {
    char err[99];
    static BkState s;
    static Node hold;
    uint32_t max = 0, width = 20000, after = 0, progress = 0, per = 0, within = RANKS, stop = 0;
    const char *out = 0, *save = 0, *table = 0;
    bk_run_default(&run);
    if (argc < 3 || bk_load(argv[1], &rom, err, sizeof err)) { fprintf(stderr, "layers ROM --load STATE ...; see layers.c\n"); return 2; }
    for (int i = 2; i < argc; i += 2) {
        const char *o = argv[i];
        if (!strcmp(o, "--then")) { then = 1; i--; continue; }
        if (!strcmp(o, "--apart")) { apart = 1; i--; continue; }
        char *v = i + 1 < argc ? argv[i + 1] : "";
        int ok = 1;
        if (!strcmp(o, "--load")) ok = add_start(v);
        else if (!strcmp(o, "--key")) ok = keys_list(v, &key);
        else if (!strcmp(o, "--goal")) ok = keys_conditions(v, &goal);
        else if (!strcmp(o, "--least")) ok = keys_conditions(v, &least);
        else if (!strcmp(o, "--avoid")) ok = keys_conditions(v, &avoid);
        else if (!strcmp(o, "--inside")) ok = keys_conditions(v, &inside);
        else if (!strcmp(o, "--play")) ok = keys_conditions(v, &play);
        else if (!strcmp(o, "--again")) ok = keys_conditions(v, &again);
        else if (!strcmp(o, "--go-key")) ok = keys_list(v, &go_key);
        else if (!strcmp(o, "--go-alt")) ok = keys_conditions(v, &go_alt);
        else if (!strcmp(o, "--vary")) ok = keys_list(v, &vary);
        else if (!strcmp(o, "--niche")) ok = keys_list(v, &niche);
        else if (!strcmp(o, "--per")) per = (uint32_t)strtoul(v, 0, 10);
        else if (!strcmp(o, "--stop")) stop = (uint32_t)strtoul(v, 0, 10);
        else if (!strcmp(o, "--within")) within = (uint32_t)strtoul(v, 0, 10);
        else if (!strcmp(o, "--go")) table = v;
        else if (!strcmp(o, "--lost")) lost_max = (uint32_t)strtoul(v, 0, 10);
        else if (!strcmp(o, "--best")) goals_max = atoi(v);
        else if (!strcmp(o, "--after")) after = (uint32_t)strtoul(v, 0, 10);
        else if (!strcmp(o, "--progress")) progress = (uint32_t)strtoul(v, 0, 10);
        else if (!strcmp(o, "--pads")) { for (char *p = strtok(v, ","); p && npads < 64; p = strtok(0, ",")) pads[npads++] = (uint8_t)strtoul(p, 0, 16); }
        else if (!strcmp(o, "--set")) { /* changes the starts given so far */
            Keys set = {.n = 0};
            ok = nstarts && keys_conditions(v, &set);
            for (int j = 0; j < set.n; j++) for (int n = 0; n < nstarts; n++) starts[n].ram[set.a[j]] = set.v[j];
        } else if (!strcmp(o, "--max")) max = (uint32_t)strtoul(v, 0, 10);
        else if (!strcmp(o, "--width")) width = (uint32_t)strtoul(v, 0, 10);
        else if (!strcmp(o, "--miss-tile")) run.miss_tile = (int)strtol(v, 0, 16);
        else if (!strcmp(o, "--hit-row")) run.hit_row = (uint32_t)atoi(v);
        else if (!strcmp(o, "--hit-col")) run.hit_col = (uint32_t)atoi(v);
        else if (!strcmp(o, "--out")) out = v;
        else if (!strcmp(o, "--save")) save = v;
        else ok = game_option(o, v) > 0;
        if (!ok) { fprintf(stderr, "bad option %s\n", o); return 2; }
    }
    if (!nstarts || !key.n || !goal.n || !npads || !max || max > MAX_STEPS || after > MAX_STEPS || !width || width > 1000000u || lost_max > 60000u
        || (then && !play.n) || goals_max < 1 || goals_max > GOALS_MAX || !niche.n != !per) {
        fprintf(stderr, "needs --load, --key, --goal, --pads and --max, --play with --then, --per with --niche, and --best from 1 to %d\n", GOALS_MAX);
        return 2;
    }
    if (!again.n) again = play;
    if (table && (!go_key.n || !load_go(table))) { fprintf(stderr, "cannot use %s\n", table); return 2; }

    const uint32_t room = width < STARTS_MAX ? STARTS_MAX * 4u : width * 4u; /* a layer may grow to four times the width before it is cut */
    uint32_t slots = 1;
    while (slots < room * 2u) slots <<= 1;
    Node *cur = need((size_t)room * sizeof *cur), *nxt = need((size_t)room * sizeof *nxt);
    uint32_t *keep = need((size_t)room * sizeof *keep), *pick = need((size_t)room * sizeof *pick);
    Slot *seen = need((size_t)slots * sizeof *seen);
    uint32_t *bucket = need((RANKS + 1u) * sizeof *bucket);
    uint32_t **from = calloc(max + after + 1u, sizeof *from);
    uint8_t **how = calloc(max + after + 1u, sizeof *how);
    if (!from || !how) fail("out of memory");
    wrams = need((size_t)WRAMS_MAX * BK_WRAM);
    from[0] = need((size_t)nstarts * sizeof **from);
    uint32_t n = 0, full = 0, widest = 1, best_rank = 0, last = max, limit = max, first = 0;
    uint64_t steps = 0, stopped = 0;
    for (; n < (uint32_t)nstarts; n++) {
        Node *d = &cur[n];
        uint32_t more = 0;
        pack(d, &starts[n]);
        d->wram = wram_index(starts[n].wram, 0);
        d->lost = 0;
        d->start = (uint8_t)n;
        d->frames = start_frames[n];
        if (go && !to_go(d->ram, &more)) more = max - d->frames;
        d->sum = d->rank = d->frames + more;
        from[0][n] = keep[n] = n;
    }
    for (uint32_t t = 1; t <= last && n; t++) {
        uint32_t m = 0;
        memset(seen, 0, (size_t)slots * sizeof *seen);
        for (uint32_t i = 0; i < n; i++) {
            const Node *old = &cur[keep[i]];
            const int k_pads = !play.n || keys_hold(&play, old->ram) ? npads : 1;
            for (int p = 0; p < k_pads; p++) {
                unpack(&s, old);
                run.late = 0;
                steps++;
                if (bk_step(&rom, &run, &s, pads[p], 0)) { stopped++; continue; }
                if (keys_any(&avoid, s.ram) || !game_keep(s.ram)) continue;
                const uint32_t took = run.frames;
                if (reached(s.ram)) { add_goal(&s, t, i, old->frames + took, pads[p]); continue; }
                if (!keys_hold(&inside, s.ram)) continue;
                const int playing = !play.n || keys_hold(&play, s.ram);
                uint8_t b[KEYS_MAX];
                keys_take(&key, s.ram, b);
                uint64_t h = playing ? keys_hash_bytes(b, key.n) : ~keys_hash_bytes(s.ram, 256);
                if (apart) h ^= (old->start + 1u) * 0x9E3779B97F4A7C15ull;
                if (!h) h = 1;
                uint32_t k = (uint32_t)(h >> 9) & (slots - 1u);
                while (seen[k].hash && seen[k].hash != h) k = (k + 1u) & (slots - 1u);
                if (!seen[k].hash && m == room) { full++; continue; }
                Node *d = seen[k].hash ? &hold : &nxt[m];
                memcpy(d->ram, s.ram, BK_RAM);
                if (!judge(d, old, took, playing) || d->sum > limit || (seen[k].hash && d->rank >= nxt[seen[k].at].rank)) continue;
                pack(d, &s);
                d->wram = wram_index(s.wram, old->wram);
                d->from = i;
                d->pad = pads[p];
                d->start = old->start;
                if (seen[k].hash) { nxt[seen[k].at] = hold; continue; }
                seen[k].hash = h;
                seen[k].at = m++;
            }
        }
        if (ngoals && after) {
            if (!first) { first = t; last = t + after; }
            if (goals[0].total + after > limit) limit = goals[0].total + after;
        }
        if (m > widest) widest = m;
        memset(bucket, 0, (RANKS + 1u) * sizeof *bucket);
        for (uint32_t i = 0; i < m; i++) bucket[nxt[i].rank + 1u]++;
        for (uint32_t i = 0; i < RANKS; i++) bucket[i + 1u] += bucket[i];
        for (uint32_t i = 0; i < m; i++) pick[bucket[nxt[i].rank]++] = i;
        while (m && nxt[pick[m - 1u]].rank > nxt[pick[0]].rank + within) m--;
        if (per && m > per) m = thin(nxt, pick, m, per, seen, slots);
        n = m < width ? m : width;
        full += m - n;
        from[t] = need((n + 1u) * sizeof **from);
        how[t] = need(n + 1u);
        for (uint32_t i = 0; i < n; i++) { from[t][i] = nxt[pick[i]].from; how[t][i] = nxt[pick[i]].pad; }
        if (n) best_rank = nxt[pick[0]].rank;
        if (progress && (t % progress == 0 || !n)) {
            printf("step %u: %u states, ranks %u to %u", t, n, best_rank, n ? nxt[pick[n - 1u]].rank : 0u);
            if (n) game_show(nxt[pick[0]].ram);
            puts("");
            fflush(stdout);
        }
        if (t == stop && n) {
            const Node *d = &nxt[pick[0]];
            goals[0] = (Goal){0, t, from[t][0], d->frames, 0, d->rank, how[t][0]};
            ngoals = goals_max = stopped_early = 1;
            break;
        }
        Node *q = cur; cur = nxt; nxt = q;
        uint32_t *u = keep; keep = pick; pick = u;
    }
    printf("%llu steps run, widest layer %u, %u states cut by the width, %llu stopped\n", (unsigned long long)steps, widest, full, (unsigned long long)stopped);
    if (!ngoals) { printf("not reached within %u frames; best rank in the last layer %u\n", max, best_rank); return 3; }
    for (int i = 0; i < ngoals; i++) if (!report(i, from, how, out, save)) return 1;
    return 0;
}
