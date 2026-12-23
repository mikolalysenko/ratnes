/* walk.c: every way the player can move by itself through a few rooms, and from each such state the
 * least number of steps to a goal. The game's own code does the moving; its objects are taken out or held.
 *
 *   walk ROM --load STATE --key HEX,.. --play ADDR=VAL,.. --room ADDR --rooms HEX,.. --goal ADDR=VAL,..
 *        --pads HEX,.. --out FILE [--clear ADDR-ADDR ..] [--put ADDR=VAL,..] [--avoid ADDR=VAL ..] [--max STATES]
 *        [--miss-tile HEX] [--hit-row N] [--hit-col N]
 *
 * A state is the values of the key bytes (the room among them), put into the first state seen in that
 * room. --clear names RAM that is zeroed at each entry, such as the list of objects, and --put values
 * written there, such as an item that holds the objects still. The second is better where the game
 * does something once all objects are gone. Between two rooms the game runs without input until the
 * player has control again.
 * What the player can change must be in the key: an item that isn't would lie there again and again.
 * --avoid drops every state in which one of these bytes has that value, such as a second key.
 * FILE is a table for layers --go: records of 8 bytes of key hash and 4 bytes of steps, low byte first.
 * The numbers hold for the model with those bytes and inputs. They are an estimate for a search, not a bound.
 */
#include "banked.h"
#include "keys.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define NONE 0xFFFFFFFFu
#define ENDS 0xFFFFFFFEu
#define SCROLL_MAX 900

static BkRom rom;
static Keys k, play, goal, avoid, put;
static BkState *base[256];
static uint8_t allowed[256];
static uint8_t *node; /* k.n bytes each */
static uint32_t *table, slots, count, cap;
static struct { uint16_t lo, hi; } clear[8];
static int nclear;

static uint32_t find(const uint8_t *key, int *is_new) {
    uint32_t i = (uint32_t)(keys_hash_bytes(key, k.n) >> 9) & (slots - 1u);
    while (table[i] != NONE) {
        if (!memcmp(node + (size_t)table[i] * (size_t)k.n, key, (size_t)k.n)) { *is_new = 0; return table[i]; }
        i = (i + 1u) & (slots - 1u);
    }
    if (count == cap) return NONE;
    memcpy(node + (size_t)count * (size_t)k.n, key, (size_t)k.n);
    *is_new = 1;
    return table[i] = count++;
}

static void take(uint8_t *key, const uint8_t *m) { for (int i = 0; i < k.n; i++) key[i] = m[k.a[i]]; }

static void enter(BkState *s, uint8_t room) {
    for (int i = 0; i < nclear; i++) for (uint32_t a = clear[i].lo; a <= clear[i].hi; a++) s->ram[a] = 0;
    for (int i = 0; i < put.n; i++) s->ram[put.a[i]] = put.v[i];
    if (!base[room]) {
        base[room] = malloc(sizeof *s);
        if (!base[room]) { fprintf(stderr, "out of memory\n"); exit(1); }
        *base[room] = *s;
    }
}

int main(int argc, char **argv) {
    char err[99];
    static BkState s;
    uint8_t pads[64], key[KEYS_MAX];
    int npads = 0, loaded = 0, room_at = -1, room_key = -1;
    const char *out = 0;
    BkRun r;
    bk_run_default(&r);
    cap = 3000000u;
    if (argc < 3 || bk_load(argv[1], &rom, err, sizeof err)) { fprintf(stderr, "walk ROM --load STATE ...; see walk.c\n"); return 2; }
    for (int i = 2; i + 1 < argc; i += 2) {
        const char *o = argv[i];
        char *v = argv[i + 1];
        int ok = 1;
        if (!strcmp(o, "--load")) ok = loaded = keys_load_state(v, &s);
        else if (!strcmp(o, "--key")) ok = keys_list(v, &k);
        else if (!strcmp(o, "--play")) ok = keys_conditions(v, &play);
        else if (!strcmp(o, "--goal")) ok = keys_conditions(v, &goal);
        else if (!strcmp(o, "--put")) ok = keys_conditions(v, &put);
        else if (!strcmp(o, "--avoid")) ok = keys_conditions(v, &avoid);
        else if (!strcmp(o, "--room")) room_at = (int)strtol(v, 0, 16) & 0x7FF;
        else if (!strcmp(o, "--rooms")) { for (char *p = strtok(v, ","); p; p = strtok(0, ",")) allowed[strtoul(p, 0, 16) & 0xFFu] = 1; }
        else if (!strcmp(o, "--pads")) { for (char *p = strtok(v, ","); p && npads < 64; p = strtok(0, ",")) pads[npads++] = (uint8_t)strtoul(p, 0, 16); }
        else if (!strcmp(o, "--clear")) {
            unsigned a, b;
            ok = nclear < 8 && sscanf(v, "%x-%x", &a, &b) == 2 && a <= b && b < BK_RAM;
            if (ok) { clear[nclear].lo = (uint16_t)a; clear[nclear++].hi = (uint16_t)b; }
        } else if (!strcmp(o, "--max")) cap = (uint32_t)strtoul(v, 0, 10);
        else if (!strcmp(o, "--miss-tile")) r.miss_tile = (int)strtol(v, 0, 16);
        else if (!strcmp(o, "--hit-row")) r.hit_row = (uint32_t)atoi(v);
        else if (!strcmp(o, "--hit-col")) r.hit_col = (uint32_t)atoi(v);
        else if (!strcmp(o, "--out")) out = v;
        else ok = 0;
        if (!ok) { fprintf(stderr, "bad option %s\n", o); return 2; }
    }
    for (int i = 0; i < k.n; i++) if (k.a[i] == room_at) room_key = i;
    if (!loaded || room_key < 0 || !play.n || !goal.n || !npads || !out || !cap) { fprintf(stderr, "needs --load, --key with the --room byte in it, --play, --goal, --pads and --out\n"); return 2; }
    uint32_t before = 0; /* steps without input until the player has control */
    while (!keys_hold(&play, s.ram) && before < SCROLL_MAX) { if (bk_step(&rom, &r, &s, 0, 0)) break; before++; }
    if (!keys_hold(&play, s.ram)) { fprintf(stderr, "the state never comes to play\n"); return 2; }

    slots = 1;
    while (slots < cap * 2u) slots <<= 1;
    node = malloc((size_t)cap * (size_t)k.n);
    table = malloc((size_t)slots * sizeof *table);
    uint32_t *next = malloc((size_t)cap * (size_t)npads * sizeof *next);
    uint16_t *cost = malloc((size_t)cap * (size_t)npads * sizeof *cost);
    if (!node || !table || !next || !cost) { fprintf(stderr, "out of memory\n"); return 1; }
    memset(table, 0xFF, (size_t)slots * sizeof *table);
    int is_new = 0;
    enter(&s, s.ram[room_at]);
    take(key, s.ram);
    find(key, &is_new);
    uint32_t full = 0, stopped = 0, left = 0, goals = 0;
    uint32_t seen_in[256] = {0};
    for (uint32_t i = 0; i < count; i++) {
        const uint8_t room = node[(size_t)i * (size_t)k.n + (size_t)room_key];
        seen_in[room]++;
        for (int p = 0; p < npads; p++) {
            size_t e = (size_t)i * (size_t)npads + (size_t)p;
            next[e] = NONE;
            cost[e] = 1;
            s = *base[room];
            for (int j = 0; j < k.n; j++) s.ram[k.a[j]] = node[(size_t)i * (size_t)k.n + (size_t)j];
            r.late = 0;
            if (bk_step(&rom, &r, &s, pads[p], 0)) { stopped++; continue; }
            uint32_t n = 1;
            while (!keys_hold(&goal, s.ram) && !keys_hold(&play, s.ram) && n < SCROLL_MAX) { if (bk_step(&rom, &r, &s, 0, 0)) break; n++; }
            cost[e] = (uint16_t)n;
            if (keys_hold(&goal, s.ram)) { next[e] = ENDS; goals++; continue; }
            if (!keys_hold(&play, s.ram) || !allowed[s.ram[room_at]] || keys_any(&avoid, s.ram)) { left++; continue; }
            if (n > 1) enter(&s, s.ram[room_at]);
            else if (s.ram[room_at] != room) { left++; continue; }
            take(key, s.ram);
            uint32_t to = find(key, &is_new);
            if (to == NONE) full++;
            next[e] = to;
        }
    }
    printf("%u states, %u ways to the goal, %u ways out of the rooms, %u stopped%s\n", count, goals, left, stopped, full ? "; LIMIT reached" : "");
    for (int i = 0; i < 256; i++) if (seen_in[i]) printf("  room %02X: %u states\n", (unsigned)i, seen_in[i]);

    /* Backwards from the goal: lists of the edges into each state, then buckets by steps. */
    size_t edges = (size_t)count * (size_t)npads;
    uint32_t *first = calloc((size_t)count + 2u, sizeof *first), *into = malloc((edges + 1u) * sizeof *into);
    uint32_t *dist = malloc(((size_t)count + 1u) * sizeof *dist), *link = malloc((edges + 1u) * sizeof *link);
    uint32_t *head = malloc(65536u * sizeof *head), *item = malloc((edges + 1u) * sizeof *item);
    if (!first || !into || !dist || !link || !head || !item) { fprintf(stderr, "out of memory\n"); return 1; }
    for (size_t e = 0; e < edges; e++) if (next[e] < count) first[next[e] + 1u]++;
    for (uint32_t i = 0; i < count; i++) first[i + 1u] += first[i];
    uint32_t *fill = malloc(((size_t)count + 1u) * sizeof *fill);
    if (!fill) { fprintf(stderr, "out of memory\n"); return 1; }
    memcpy(fill, first, (size_t)count * sizeof *fill);
    for (size_t e = 0; e < edges; e++) if (next[e] < count) into[fill[next[e]]++] = (uint32_t)e;
    memset(dist, 0xFF, (size_t)count * sizeof *dist);
    memset(head, 0xFF, 65536u * sizeof *head);
    uint32_t used = 0;
#define PUT(n_, d_) do { uint32_t q_ = (d_); if (q_ < 65536u && q_ < dist[n_]) { dist[n_] = q_; item[used] = (n_); link[used] = head[q_]; head[q_] = used++; } } while (0)
    for (size_t e = 0; e < edges; e++) if (next[e] == ENDS) PUT((uint32_t)(e / (size_t)npads), cost[e]);
    for (uint32_t d = 0; d < 65536u; d++) while (head[d] != NONE) {
        uint32_t at = item[head[d]];
        head[d] = link[head[d]];
        if (dist[at] != d) continue;
        for (uint32_t j = first[at]; j < first[at + 1u]; j++) PUT(into[j] / (uint32_t)npads, d + cost[into[j]]);
    }
    FILE *f = fopen(out, "wb");
    if (!f) { fprintf(stderr, "cannot write %s\n", out); return 1; }
    uint32_t written = 0;
    for (uint32_t i = 0; i < count; i++) if (dist[i] != NONE) {
        uint64_t h = keys_hash_bytes(node + (size_t)i * (size_t)k.n, k.n);
        uint8_t b[12];
        for (int j = 0; j < 8; j++) b[j] = (uint8_t)(h >> 8 * j);
        for (int j = 0; j < 4; j++) b[8 + j] = (uint8_t)(dist[i] >> 8 * j);
        written += fwrite(b, 1, 12, f) == 12;
    }
    if (fclose(f)) return 1;
    if (dist[0] == NONE) printf("no way from the start to the goal\n");
    else printf("from the start: %u + %u steps without objects; %u states lead to the goal\n", before, dist[0], written);
    return dist[0] == NONE ? 3 : 0;
}
