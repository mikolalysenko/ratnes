/* walk.c: every way the player can move by itself through a few rooms, and from each such state the
 * least number of steps to a goal. The game's own code does the moving; its objects are taken out or held.
 *
 *   walk ROM --load STATE --key HEX,.. --play ADDR=VAL,.. --room ADDR --rooms HEX,.. --goal ADDR=VAL,..
 *        --pads HEX,.. --out FILE [--clear ADDR-ADDR ..] [--put ADDR=VAL,..] [--avoid ADDR=VAL ..] [--max STATES]
 *        [--base STATE[@ADDR:MASK=VAL] ..] [--from STATE ..] [--must ROOM:ADDR=VAL ..] [--enter ROOM:ADDR=VAL ..]
 *        [--map FILE --at HEX,HEX]
 *        [--miss-tile HEX] [--hit-row N] [--hit-col N]
 *
 * A state is the values of the key bytes (the room among them), put into the first state seen in that
 * room, or into the --base state for it: say one from a run that has opened the doors. A base with a
 * condition stands for the states whose key byte ADDR has these bits, so that a room can look different
 * once its lock is open or its block has been pushed (these bytes have to be in the key). The walk starts
 * at --load and, if given, also at each --from. --clear names RAM that is zeroed at each entry, such as
 * the list of objects, and --put values written there, such as an item that holds the objects still. The
 * second is better where the game does something once all objects are gone. Between two rooms the game
 * runs without input until the player has control again.
 * What the player can change must be in the key: an item that isn't would lie there again and again. A
 * byte of --key can be tied to another one (keys.h): 7B?64=0B counts only while byte 64, which has to be
 * in the key too, is 0B, and stays as it is in the base else.
 * --avoid drops every state in which one of these bytes has that value, such as a second key. --must
 * drops each way out of a room, the goal included, from a state in which the byte has another value: say
 * one in which the room's item still lies there. --enter sets a byte whenever the player comes into that
 * room: say what a fight there will have changed, such as an item that comes only after it.
 * --out writes a table for layers --go: records of 8 bytes of key hash and 4 bytes of steps, low byte
 * first. --map writes the least steps from each place: records of the room, the two bytes named by --at,
 * a zero and 4 bytes of steps.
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
typedef struct { BkState s; uint16_t addr; uint8_t mask, val; } Phase; /* a room once something in it has changed */
static Phase phases[64];
static uint8_t allowed[256];
static uint8_t *node; /* k.n bytes each */
static uint32_t *table, slots, count, cap;
static struct { uint16_t lo, hi; } clear[8];
typedef struct { uint16_t addr; uint8_t room, val; } InRoom;
static InRoom must[64], entry[64];
static int nclear, nmust, nentry, nphases;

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

/* The least steps from each place of each room. */
static int write_map(const char *path, const uint32_t *dist, int room_key, const int *at_key) {
    FILE *f = fopen(path, "wb");
    uint32_t *least = malloc(65536u * sizeof *least);
    int ok = f && least;
    for (int room = 0; ok && room < 256; room++) {
        if (!allowed[room]) continue;
        memset(least, 0xFF, 65536u * sizeof *least);
        for (uint32_t i = 0; i < count; i++) {
            const uint8_t *b = node + (size_t)i * (size_t)k.n;
            uint32_t *to = &least[b[at_key[0]] << 8 | b[at_key[1]]];
            if (b[room_key] == room && dist[i] < *to) *to = dist[i];
        }
        for (uint32_t p = 0; p < 65536u; p++) if (least[p] != NONE) {
            const uint8_t b[8] = {(uint8_t)room, (uint8_t)(p >> 8), (uint8_t)p, 0, (uint8_t)least[p], (uint8_t)(least[p] >> 8), (uint8_t)(least[p] >> 16), (uint8_t)(least[p] >> 24)};
            ok &= fwrite(b, 1, 8, f) == 8;
        }
    }
    free(least);
    if (f && fclose(f)) ok = 0;
    return ok;
}

static const BkState *base_of(uint8_t room, uint32_t room_at, const uint8_t *key) {
    for (int i = 0; i < nphases; i++) if (phases[i].s.ram[room_at] == room)
        for (int j = 0; j < k.n; j++) if (k.a[j] == phases[i].addr && (key[j] & phases[i].mask) == phases[i].val) return &phases[i].s;
    return base[room];
}
static int add_phase(char *v) { /* STATE@ADDR:MASK=VAL */
    char *at = strrchr(v, '@');
    unsigned a, m, x;
    if (nphases == 64 || sscanf(at + 1, "%x:%x=%x", &a, &m, &x) != 3 || a >= BK_RAM || m > 255 || x > 255) return 0;
    *at = 0;
    Phase *p = &phases[nphases++];
    p->addr = (uint16_t)a;
    p->mask = (uint8_t)m;
    p->val = (uint8_t)x;
    return keys_load_state(v, &p->s);
}
/* May the player leave the room from this state? */
static int may_leave(uint8_t room, const uint8_t *key) {
    for (int i = 0; i < nmust; i++) if (must[i].room == room)
        for (int j = 0; j < k.n; j++) if (k.a[j] == must[i].addr && key[j] != must[i].val) return 0;
    return 1;
}

static int in_room(const char *v, InRoom *list, int *n) { /* ROOM:ADDR=VAL */
    unsigned a, b, c;
    if (*n == 64 || sscanf(v, "%x:%x=%x", &a, &b, &c) != 3 || a > 255 || b >= BK_RAM || c > 255) return 0;
    list[(*n)++] = (InRoom){(uint16_t)b, (uint8_t)a, (uint8_t)c};
    return 1;
}

static void change(BkState *s) {
    for (int i = 0; i < nclear; i++) for (uint32_t a = clear[i].lo; a <= clear[i].hi; a++) s->ram[a] = 0;
    for (int i = 0; i < put.n; i++) s->ram[put.a[i]] = put.v[i];
}

static void enter(BkState *s, uint8_t room) {
    change(s);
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
    int npads = 0, loaded = 0, room_at = -1, room_key = -1, nbases = 0, nfrom = 0;
    static BkState bases[32], from[64];
    const char *out = 0, *map = 0;
    Keys at = {.n = 0};
    BkRun r;
    bk_run_default(&r);
    cap = 3000000u;
    if (argc < 3 || bk_load(argv[1], &rom, err, sizeof err)) { fprintf(stderr, "walk ROM --load STATE ...; see walk.c\n"); return 2; }
    for (int i = 2; i + 1 < argc; i += 2) {
        const char *o = argv[i];
        char *v = argv[i + 1];
        int ok = 1;
        if (!strcmp(o, "--load")) ok = loaded = keys_load_state(v, &s);
        else if (!strcmp(o, "--base") && strchr(v, '@')) ok = add_phase(v);
        else if (!strcmp(o, "--base")) ok = nbases < 32 && keys_load_state(v, &bases[nbases++]);
        else if (!strcmp(o, "--from")) ok = nfrom < 64 && keys_load_state(v, &from[nfrom++]);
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
        } else if (!strcmp(o, "--must")) ok = in_room(v, must, &nmust);
        else if (!strcmp(o, "--enter")) ok = in_room(v, entry, &nentry);
        else if (!strcmp(o, "--max")) cap = (uint32_t)strtoul(v, 0, 10);
        else if (!strcmp(o, "--miss-tile")) r.miss_tile = (int)strtol(v, 0, 16);
        else if (!strcmp(o, "--hit-row")) r.hit_row = (uint32_t)atoi(v);
        else if (!strcmp(o, "--hit-col")) r.hit_col = (uint32_t)atoi(v);
        else if (!strcmp(o, "--out")) out = v;
        else if (!strcmp(o, "--map")) map = v;
        else if (!strcmp(o, "--at")) ok = keys_list(v, &at) && at.n == 2;
        else ok = 0;
        if (!ok) { fprintf(stderr, "bad option %s\n", o); return 2; }
    }
    for (int i = 0; i < k.n; i++) {
        if (k.a[i] == room_at) room_key = i;
        if (k.v[i] != 0xFFu) { fprintf(stderr, "walk takes no masks in --key\n"); return 2; }
        int in = !k.when[i];
        for (int j = 0; j < k.n; j++) in |= k.a[j] == k.when[i] - 1 && !k.when[j];
        if (!in) { fprintf(stderr, "a byte with a condition needs the other one in --key, without one\n"); return 2; }
    }
    for (int j = 0; j < nmust; j++) {
        int in = 0;
        for (int i = 0; i < k.n; i++) in |= k.a[i] == must[j].addr;
        if (!in) { fprintf(stderr, "--must needs its byte in --key\n"); return 2; }
    }
    int at_key[2] = {-1, -1};
    for (int j = 0; j < at.n; j++) for (int i = 0; i < k.n; i++) if (k.a[i] == at.a[j]) at_key[j] = i;
    if (map && (at_key[0] < 0 || at_key[1] < 0)) { fprintf(stderr, "--map needs --at with two bytes of --key\n"); return 2; }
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
    for (int i = 0; i < nphases; i++) {
        int in = 0;
        for (int j = 0; j < k.n; j++) in |= k.a[j] == phases[i].addr;
        if (!in) { fprintf(stderr, "a condition of --base needs its byte in --key\n"); return 2; }
        change(&phases[i].s);
    }
    for (int i = 0; i < nbases; i++) enter(&bases[i], bases[i].ram[room_at]);
    enter(&s, s.ram[room_at]);
    keys_take(&k, s.ram, key);
    find(key, &is_new);
    for (int i = 0; i < nfrom; i++) {
        if (!keys_hold(&play, from[i].ram)) { fprintf(stderr, "a --from state is not in play\n"); return 2; }
        enter(&from[i], from[i].ram[room_at]);
        keys_take(&k, from[i].ram, key);
        find(key, &is_new);
    }
    uint32_t full = 0, stopped = 0, left = 0, goals = 0;
    uint32_t seen_in[256] = {0};
    for (uint32_t i = 0; i < count; i++) {
        const uint8_t room = node[(size_t)i * (size_t)k.n + (size_t)room_key];
        seen_in[room]++;
        for (int p = 0; p < npads; p++) {
            size_t e = (size_t)i * (size_t)npads + (size_t)p;
            next[e] = NONE;
            cost[e] = 1;
            s = *base_of(room, (uint32_t)room_at, node + (size_t)i * (size_t)k.n);
            for (int tied = 0; tied < 2; tied++) for (int j = 0; j < k.n; j++) if ((k.when[j] != 0) == tied && keys_count(&k, j, s.ram)) s.ram[k.a[j]] = node[(size_t)i * (size_t)k.n + (size_t)j];
            r.late = 0;
            if (bk_step(&rom, &r, &s, pads[p], 0)) { stopped++; continue; }
            uint32_t n = 1;
            while (!keys_hold(&goal, s.ram) && !keys_hold(&play, s.ram) && n < SCROLL_MAX) { if (bk_step(&rom, &r, &s, 0, 0)) break; n++; }
            cost[e] = (uint16_t)n;
            if ((n > 1 || keys_hold(&goal, s.ram)) && !may_leave(room, node + (size_t)i * (size_t)k.n)) { left++; continue; }
            if (keys_hold(&goal, s.ram)) { next[e] = ENDS; goals++; continue; }
            if (!keys_hold(&play, s.ram) || !allowed[s.ram[room_at]] || keys_any(&avoid, s.ram)) { left++; continue; }
            if (n > 1) {
                enter(&s, s.ram[room_at]);
                for (int j = 0; j < nentry; j++) if (entry[j].room == s.ram[room_at]) s.ram[entry[j].addr] = entry[j].val;
            } else if (s.ram[room_at] != room) { left++; continue; }
            keys_take(&k, s.ram, key);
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
    if (map && !write_map(map, dist, room_key, at_key)) { fprintf(stderr, "cannot write %s\n", map); return 1; }
    if (dist[0] == NONE) printf("no way from the start to the goal\n");
    else printf("from the start: %u + %u steps without objects; %u states lead to the goal\n", before, dist[0], written);
    return dist[0] == NONE ? 3 : 0;
}
