/* layers.c: from a saved state, the earliest step at which a goal can be reached, layer by layer.
 *
 *   layers ROM --load STATE --key HEX,.. --goal ADDR=VAL,.. --pads HEX,.. --max STEPS [--width N]
 *          [--avoid ADDR=VAL ..] [--play ADDR=VAL,..] [--go FILE --go-key HEX,.. [--lost N]] [--set ADDR=VAL ..]
 *          [--miss-tile HEX] [--hit-row N] [--hit-col N] [--out PADS] [--save STATE] [--progress N]
 *
 * --progress prints every N steps how many states there are, and their least sum.
 *
 * Layer t holds the states after t steps, one for each different value of the key bytes; the first
 * one found stands for all others with the same key. So a run that it finds is real (it is replayed
 * from the start before it is reported), but "not reached" proves nothing.
 *
 * --go is a table by walk.c: steps to the goal without the game's objects, by the bytes of --go-key.
 * A state whose steps so far + steps to go exceed --max is dropped. A state that is not in the table
 * keeps the sum of the state before it for --lost steps with control (12 if not given), as when the
 * player is pushed; after that its sum grows by one a step. A layer wider than --width keeps the
 * states with the least sum.
 * --play says when the player has control; at other times the only input is the first of --pads, and
 * all of page zero is the key.
 * Cartridge RAM may change only while the player has no control; the replay checks that too.
 */
#include "banked.h"
#include "keys.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define MAX_STEPS 60000u
typedef struct { uint8_t ram[BK_RAM]; uint8_t rest[sizeof(BkState) - BK_RAM - BK_WRAM]; } Small;
typedef struct { uint64_t hash; uint32_t steps; } Go;

static BkRom rom;
static Keys key, goal, avoid, play, go_key;
static Go *go;
static uint32_t go_slots;
static uint8_t (*wrams)[BK_WRAM]; /* the different contents of cartridge RAM seen so far */
static uint32_t nwrams;
#define WRAMS_MAX 4096u

static void pack(Small *d, const BkState *s) {
    memcpy(d->ram, s->ram, BK_RAM);
    memcpy(d->rest, (const uint8_t *)s + BK_RAM + BK_WRAM, sizeof d->rest);
}
static void unpack(BkState *s, const Small *d) {
    memcpy(s->ram, d->ram, BK_RAM);
    memcpy((uint8_t *)s + BK_RAM + BK_WRAM, d->rest, sizeof d->rest);
}
static uint64_t hash_of(const Keys *k, const uint8_t *m) {
    uint8_t b[KEYS_MAX];
    for (int i = 0; i < k->n; i++) b[i] = m[k->a[i]];
    return keys_hash_bytes(b, k->n);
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
        uint32_t k = (uint32_t)(h >> 9) & (go_slots - 1u);
        while (go[k].hash && go[k].hash != h) k = (k + 1u) & (go_slots - 1u);
        if (!go[k].hash || v < go[k].steps) go[k] = (Go){h, v};
    }
    fclose(f);
    return 1;
}
/* 0 if the state is not in the table */
static int to_go(const uint8_t *m, uint32_t *steps) {
    uint64_t h = hash_of(&go_key, m);
    uint32_t k = (uint32_t)(h >> 9) & (go_slots - 1u);
    while (go[k].hash && go[k].hash != h) k = (k + 1u) & (go_slots - 1u);
    *steps = go[k].steps;
    return go[k].hash != 0;
}
static uint32_t wram_index(const uint8_t *w, uint32_t guess) {
    if (!memcmp(wrams[guess], w, BK_WRAM)) return guess;
    for (uint32_t i = nwrams; i-- > 0;) if (!memcmp(wrams[i], w, BK_WRAM)) return i;
    if (nwrams == WRAMS_MAX) { fprintf(stderr, "cartridge RAM takes too many values\n"); exit(1); }
    memcpy(wrams[nwrams], w, BK_WRAM);
    return nwrams++;
}

int main(int argc, char **argv) {
    char err[99];
    static BkState start, s;
    uint8_t pads[64];
    int npads = 0, loaded = 0;
    uint32_t max = 0, width = 20000, lost_max = 12, progress = 0;
    const char *out = 0, *save = 0, *table = 0;
    BkRun r;
    bk_run_default(&r);
    if (argc < 3 || bk_load(argv[1], &rom, err, sizeof err)) { fprintf(stderr, "layers ROM --load STATE ...; see layers.c\n"); return 2; }
    for (int i = 2; i + 1 < argc; i += 2) {
        const char *o = argv[i];
        char *v = argv[i + 1];
        int ok = 1;
        if (!strcmp(o, "--load")) ok = loaded = keys_load_state(v, &start);
        else if (!strcmp(o, "--key")) ok = keys_list(v, &key);
        else if (!strcmp(o, "--goal")) ok = keys_conditions(v, &goal);
        else if (!strcmp(o, "--avoid")) ok = keys_conditions(v, &avoid);
        else if (!strcmp(o, "--play")) ok = keys_conditions(v, &play);
        else if (!strcmp(o, "--go-key")) ok = keys_list(v, &go_key);
        else if (!strcmp(o, "--go")) table = v;
        else if (!strcmp(o, "--progress")) progress = (uint32_t)strtoul(v, 0, 10);
        else if (!strcmp(o, "--lost")) lost_max = (uint32_t)strtoul(v, 0, 10);
        else if (!strcmp(o, "--pads")) { for (char *p = strtok(v, ","); p && npads < 64; p = strtok(0, ",")) pads[npads++] = (uint8_t)strtoul(p, 0, 16); }
        else if (!strcmp(o, "--set")) { /* give --load first */
            Keys set = {.n = 0};
            ok = loaded && keys_conditions(v, &set);
            for (int j = 0; j < set.n; j++) start.ram[set.a[j]] = set.v[j];
        } else if (!strcmp(o, "--max")) max = (uint32_t)strtoul(v, 0, 10);
        else if (!strcmp(o, "--width")) width = (uint32_t)strtoul(v, 0, 10);
        else if (!strcmp(o, "--miss-tile")) r.miss_tile = (int)strtol(v, 0, 16);
        else if (!strcmp(o, "--hit-row")) r.hit_row = (uint32_t)atoi(v);
        else if (!strcmp(o, "--hit-col")) r.hit_col = (uint32_t)atoi(v);
        else if (!strcmp(o, "--out")) out = v;
        else if (!strcmp(o, "--save")) save = v;
        else ok = 0;
        if (!ok) { fprintf(stderr, "bad option %s\n", o); return 2; }
    }
    if (!loaded || !key.n || !goal.n || !npads || !max || max > MAX_STEPS || !width || width > 4000000u || lost_max > 65535u) { fprintf(stderr, "needs --load, --key, --goal, --pads and --max\n"); return 2; }
    if (table && (!go_key.n || !load_go(table))) { fprintf(stderr, "cannot use %s\n", table); return 2; }

    uint32_t room = width * 4u, slots = 1; /* a layer may grow to four times the width before it is cut */
    while (slots < room * 2u) slots <<= 1;
    Small *cur = malloc((size_t)room * sizeof *cur), *nxt = malloc((size_t)room * sizeof *nxt);
    uint16_t *cur_w = malloc((size_t)room * sizeof *cur_w), *nxt_w = malloc((size_t)room * sizeof *nxt_w);
    uint32_t *sum = malloc((size_t)room * sizeof *sum), *was = malloc((size_t)room * sizeof *was);
    uint16_t *lost = malloc((size_t)room * sizeof *lost), *lost_was = malloc((size_t)room * sizeof *lost_was);
    uint32_t *keep = malloc((size_t)room * sizeof *keep), *pick = malloc((size_t)room * sizeof *pick);
    uint64_t *seen = malloc((size_t)slots * sizeof *seen);
    uint32_t *bucket = malloc((max + 2u) * sizeof *bucket);
    uint32_t **from = calloc(max + 1u, sizeof *from);
    uint8_t **how = calloc(max + 1u, sizeof *how);
    wrams = malloc((size_t)WRAMS_MAX * BK_WRAM);
    if (!cur || !nxt || !cur_w || !nxt_w || !sum || !was || !lost || !lost_was || !keep || !pick || !seen || !bucket || !from || !how || !wrams) { fprintf(stderr, "out of memory\n"); return 1; }
    memcpy(wrams[nwrams++], start.wram, BK_WRAM);
    pack(&cur[0], &start);
    cur_w[0] = 0;
    keep[0] = 0;
    was[0] = 0;
    lost_was[0] = 0;
    if (go && !to_go(start.ram, &was[0])) was[0] = max;
    uint32_t n = 1, full = 0, found = 0, last = 0, widest = 1, least = 0;
    uint8_t lastpad = 0;
    uint64_t steps = 0, stopped = 0;
    s = start;
    for (uint32_t t = 1; t <= max && n && !found; t++) {
        uint32_t m = 0;
        memset(seen, 0, (size_t)slots * sizeof *seen);
        uint32_t *f_ = malloc((size_t)room * sizeof *f_);
        uint8_t *h_ = malloc(room);
        if (!f_ || !h_) { fprintf(stderr, "out of memory\n"); return 1; }
        for (uint32_t i = 0; i < n && !found; i++) {
            const uint32_t c = keep[i];
            const int k_pads = !play.n || keys_hold(&play, cur[c].ram) ? npads : 1;
            for (int p = 0; p < k_pads; p++) {
                memcpy(s.wram, wrams[cur_w[c]], BK_WRAM);
                unpack(&s, &cur[c]);
                r.late = 0;
                steps++;
                if (bk_step(&rom, &r, &s, pads[p], 0)) { stopped++; continue; }
                if (keys_hold(&goal, s.ram)) { found = t; last = i; lastpad = pads[p]; break; }
                if (keys_any(&avoid, s.ram)) continue;
                const int playing = !play.n || keys_hold(&play, s.ram);
                uint32_t all = was[c], more, away = lost_was[c];
                if (!go) all = t;
                else if (playing && to_go(s.ram, &more)) { all = t + more; away = 0; }
                else if (playing && ++away > lost_max) { away = lost_max; all++; }
                if (all > max) continue;
                uint64_t h = playing ? hash_of(&key, s.ram) : ~keys_hash_bytes(s.ram, 256);
                if (!h) h = 1;
                uint32_t k = (uint32_t)(h >> 9) & (slots - 1u);
                while (seen[k] && seen[k] != h) k = (k + 1u) & (slots - 1u);
                if (seen[k]) continue;
                if (m == room) { full++; continue; }
                seen[k] = h;
                pack(&nxt[m], &s);
                nxt_w[m] = (uint16_t)wram_index(s.wram, cur_w[c]);
                sum[m] = all;
                lost[m] = (uint16_t)away;
                f_[m] = i;
                h_[m++] = pads[p];
            }
        }
        if (found) { free(f_); free(h_); break; }
        if (m > widest) widest = m;
        /* Keep the first `width` by sum; with equal sums, in the order in which they were found. */
        memset(bucket, 0, (max + 2u) * sizeof *bucket);
        for (uint32_t i = 0; i < m; i++) bucket[sum[i] + 1u]++;
        for (uint32_t i = 0; i <= max; i++) bucket[i + 1u] += bucket[i];
        for (uint32_t i = 0; i < m; i++) pick[bucket[sum[i]]++] = i;
        n = m < width ? m : width;
        full += m - n;
        from[t] = malloc((n + 1u) * sizeof **from);
        how[t] = malloc(n + 1u);
        if (!from[t] || !how[t]) { fprintf(stderr, "out of memory\n"); return 1; }
        for (uint32_t i = 0; i < n; i++) { from[t][i] = f_[pick[i]]; how[t][i] = h_[pick[i]]; }
        if (n) least = sum[pick[0]];
        if (progress && (t % progress == 0 || !n)) { printf("step %u: %u states, least sum %u\n", t, n, least); fflush(stdout); }
        free(f_);
        free(h_);
        Small *q = cur; cur = nxt; nxt = q;
        uint16_t *w = cur_w; cur_w = nxt_w; nxt_w = w;
        w = lost_was; lost_was = lost; lost = w;
        uint32_t *u = was; was = sum; sum = u;
        u = keep; keep = pick; pick = u;
    }
    printf("%llu steps run, widest layer %u, %u states cut by the width, %llu stopped\n", (unsigned long long)steps, widest, full, (unsigned long long)stopped);
    if (!found) { printf("not reached within %u steps", max); if (go && n) printf("; least sum in the last layer %u", least); puts(""); return 3; }

    uint8_t *path = malloc(found + 1u);
    if (!path) return 1;
    path[found] = lastpad;
    for (uint32_t i = last, u = found - 1u; u; u--) { path[u] = how[u][i]; i = from[u][i]; }
    s = start;
    uint32_t frames = 0;
    uint32_t *took = calloc(found + 1u, sizeof *took);
    if (!took) return 1;
    r.late = 0;
    for (uint32_t u = 1; u <= found; u++) {
        BkError e = bk_step(&rom, &r, &s, path[u], 0);
        if (e) { printf("the replay stops: %s\n", bk_error(e)); return 1; }
        frames += took[u] = r.frames;
    }
    if (!keys_hold(&goal, s.ram)) { printf("the replay misses the goal\n"); return 1; }
    printf("reached after %u steps, %u frames\npads:", found, frames);
    for (uint32_t u = 1, c = 0; u <= found; u++) { c++; if (u == found || path[u + 1] != path[u]) { printf(" %02Xx%u", path[u], c); c = 0; } }
    puts("");
    if (out) {
        FILE *f = fopen(out, "w");
        if (!f) return 1;
        for (uint32_t u = 1; u <= found; u++) for (uint32_t i = 0; i < took[u]; i++) fprintf(f, "%02x 00\n", path[u]); /* one line a frame */
        if (fclose(f)) return 1;
    }
    if (save) {
        FILE *f = fopen(save, "wb");
        if (!f || fwrite(&s, 1, sizeof s, f) != sizeof s || fclose(f)) return 1;
    }
    return 0;
}
