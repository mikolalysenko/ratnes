/* fuzz.c: random input from the states of a recorded run, guided by what has not been seen before.
 *
 *   fuzz ROM --record PADS [--lag FILE] --steps N [--seed N] [--every N] [--from FRAME] [--to FRAME]
 *        [--tuple HEX[/SHIFT],..].. [--instrs FILE] [--phrases FILE] [--len A-B] [--entries N]
 *        [--opposite PERCENT] [--second PERCENT] [--set ADDR=VAL,..] [--out DIR] [--keep N] [--save-starts DIR]
 *        [--start STATE]..
 *        [--alive HEX,.. [--stuck STEPS]] [--miss-tile HEX] [--limit INSTRUCTIONS] [--progress STEPS]
 *   fuzz ROM --load STATE --replay PADS [--shrink TEXT] [--tail N] [--out FILE]
 *
 * The record runs first, from power-on. Every --every steps its state becomes a start, and all that
 * it shows counts as seen. --start adds up to 64 more starts from files. Then the tool goes on from one of the states that it keeps, with random
 * input or with a changed piece of the record's input, and keeps each state in which something is
 * new: a pair of instructions that ran one after the other, or a value of a --tuple of RAM bytes.
 *
 * What it reports ("hits"), each with a count and the input of the first --keep examples in --out:
 *   - an instruction that is not in --instrs, a list of places as "BB:AAAA" or "wram:AAAA" (of a step
 *     the first one),
 *   - a step that the interpreter can't finish,
 *   - with --alive, a kept state in which no byte of that list changes in --stuck steps of random
 *     moves, without Start and Select,
 *   - whatever the rules of a game say. These are C code that is not part of this repository:
 *     cc ... -DRULES='"FILE"', a file with the functions of "the rules" below.
 * A hit that the record has too is counted, but not shown as new.
 *
 * An example is the input from the record's frame FRAME on, one line a frame. Everything before it is
 * the record itself, so a hit is input from power-on; but it is one on this interpreter only.
 * For a start from a file the example names the file instead of a frame.
 * That nothing is found proves nothing.
 *
 * --replay runs one input from a saved state and prints its hits. With --shrink it looks for a
 * shorter and simpler input with the hit that begins with TEXT.
 *
 * This file includes banked.c for its instruction loop, which it needs with a hook: compile it alone.
 */
#include "banked.c"
#include "keys.h"

#include <stdarg.h>
#include <time.h>

/* --- pairs of instructions: the loop of fast.inc a second time, with pair() before each instruction */

#define PAIR_BITS 18
static uint8_t in_order[BK_PHYS_SIZE], listed[BK_PHYS_SIZE], ran[BK_PHYS_SIZE];
static uint64_t pairs[1u << PAIR_BITS];
static uint32_t npairs, last_place, odd_place, odd_from;
static int fresh, have_list; /* fresh: this step showed something new */

static void __attribute__((noinline)) new_place(uint32_t from, uint32_t p) {
    npairs++;
    fresh = 1;
    ran[p] = 1;
    if (have_list && !listed[p] && !odd_place) { odd_place = p; odd_from = from; }
}
static void __attribute__((noinline)) far_pair(uint64_t k, uint32_t h, uint32_t from, uint32_t p) {
    while (pairs[h] && pairs[h] != k) h = (h + 1u) & ((1u << PAIR_BITS) - 1u);
    if (pairs[h] || npairs > (1u << PAIR_BITS) / 2u) return;
    pairs[h] = k;
    new_place(from, p);
}
static inline __attribute__((always_inline)) void pair(uint32_t p) {
    uint32_t from = last_place;
    last_place = p;
    if (p - from - 1u < 3u) { /* the next instruction in the program: one bit for its place is enough */
        if (!in_order[p]) { in_order[p] = 1; new_place(from, p); }
        return;
    }
    uint64_t k = (uint64_t)from << 20 | p;
    uint32_t h = (uint32_t)((k * 0x9E3779B97F4A7C15ull) >> (64 - PAIR_BITS));
    if (pairs[h] != k) far_pair(k, h, from, p);
}
/* A place that is not in --instrs is reported when its pair is new. So that a second replay reports it again: */
static void forget_pairs(void) {
    memset(pairs, 0, sizeof pairs);
    memset(in_order, 0, sizeof in_order);
    npairs = 0;
}
static inline __attribute__((always_inline)) const uint8_t *pass(uint32_t p) { pair(p); return CYC; }

#define CYC pass(pc >= 0x8000u ? (uint32_t)(code - rom->prg) + (pc & 0x1FFFu) : BK_PHYS_WRAM + (pc & 0x1FFFu))
#define fast fast_pairs
#define pages pages_pairs
#include "fast.inc"
#undef CYC
#undef fast
#undef pages

/* bk_step for a run without counters and without forced cuts, with the loop above. */
static BkError step_pairs(const BkRom *rom, BkRun *r, BkState *s, uint8_t pad1, uint8_t pad2) {
    Ctx c = {.rom = rom, .r = r, .s = s, .pad = {pad1, pad2}, .left = -1};
    BkError err = BK_OK;
    r->instrs = 0;
    r->cycles = 7u + r->late;
    r->late = 0;
    r->was_cut = 0;
    r->min_s = 0xFF;
    last_place = BK_PHYS_SIZE; /* what ran before the step is no part of it */
    if (!s->nmi_on) return BK_NMI_OFF;
    s->vblank = 1;
    push(s, s->pc >> 8);
    push(s, (uint8_t)s->pc);
    push(s, (uint8_t)((s->p & ~B) | U));
    s->p |= I;
    s->pc = vector(rom, s, 0xFFFA);
    for (;;) {
        if (!c.enabled) {
            int end = fast_pairs(&c, &err);
            if (err) return err;
            if (end) break;
        }
        int rti = one(&c, &err);
        if (err) return err;
        pair(c.place);
        if (rti && s->s == s->idle_s) break;
        picture(&c);
        if (c.left == 0) {
            r->was_cut = 1;
            r->frames = c.blanks ? c.blanks : 1u;
            r->late = c.blanks ? (uint32_t)(r->cycles - (uint64_t)c.blanks * FRAME_CYCLES) : 0u;
            return BK_OK;
        }
        if (c.left > 0 && !c.fresh) c.left--;
        c.fresh = 0;
        if (r->instrs > r->max_instrs) { r->err_pc = s->pc; return BK_STEP_LIMIT; }
    }
    picture(&c);
    r->frames = c.blanks + 1u;
    if (c.blanks && s->vblank && s->nmi_on) {
        r->frames = c.blanks;
        r->late = (uint32_t)(r->cycles - (uint64_t)c.blanks * FRAME_CYCLES);
    }
    s->vblank = 0;
    s->hit = (uint8_t)sprite0(r, s);
    if (s->pc != s->idle_pc) { r->err_pc = s->pc; return BK_BAD_RETURN; }
    if (!s->nmi_on) return BK_NMI_OFF;
    return BK_OK;
}

/* --- small things */

static BkRom rom;
static BkRun run;
static uint64_t seed = 1;

static void fail(const char *t) { fprintf(stderr, "fuzz: %s\n", t); exit(2); }
static void *room(size_t n, size_t size) { void *p = calloc(n, size); if (!p) fail("no memory"); return p; }
static uint32_t rnd(uint32_t n) { /* 0 .. n - 1 */
    seed ^= seed << 13; seed ^= seed >> 7; seed ^= seed << 17;
    return (uint32_t)((seed * 0x2545F4914F6CDD1Dull) >> 33) % n;
}
static int chance(uint32_t percent) { return rnd(100) < percent; }
static const char *place_name(uint32_t p, char b[16]) {
    if (p < BK_PHYS_WRAM) {
        uint32_t bank = p / 0x4000u;
        snprintf(b, 16, "%02X:%04X", bank, (unsigned)((bank == rom.prg_len / 0x4000u - 1u ? 0xC000u : 0x8000u) + p % 0x4000u));
    } else if (p < BK_PHYS_RAM) snprintf(b, 16, "wram:%04X", (unsigned)(p - BK_PHYS_WRAM + 0x6000u));
    else snprintf(b, 16, "ram:%04X", (unsigned)(p - BK_PHYS_RAM));
    return b;
}
static uint32_t place_of(const char *t) { /* BK_PHYS_SIZE if it is none */
    unsigned bank, a;
    if (sscanf(t, "wram:%x", &a) == 1) return a >= 0x6000u && a < 0x8000u ? BK_PHYS_WRAM + a - 0x6000u : BK_PHYS_SIZE;
    if (sscanf(t, "%x:%x", &bank, &a) != 2 || a < 0x8000u || a > 0xFFFFu || bank * 0x4000u >= rom.prg_len) return BK_PHYS_SIZE;
    return bank * 0x4000u + (a & 0x3FFFu);
}

/* --- values seen so far */

#define SEEN_BITS 23
#define IDS 64
static uint64_t *seen;
static uint32_t nseen, by_id[IDS][2]; /* how many values of each kind the record and the search showed */
static int learning;

/* Notes that `value` of kind `id` was seen; 1 if it is the first time. A step with something new is kept. */
static int novel(uint32_t id, uint64_t value) {
    uint64_t k = (value ^ (uint64_t)(id + 1u) << 56) * 0x9E3779B97F4A7C15ull;
    k ^= k >> 32;
    if (!k) k = 1;
    uint32_t h = (uint32_t)(k >> 7) & ((1u << SEEN_BITS) - 1u);
    while (seen[h] && seen[h] != k) h = (h + 1u) & ((1u << SEEN_BITS) - 1u);
    if (seen[h]) return 0;
    if (nseen < (1u << SEEN_BITS) / 4u * 3u) { seen[h] = k; nseen++; }
    by_id[id % IDS][!learning]++;
    fresh = 1;
    return 1;
}

/* --- the states that are kept, and the input that leads to each */

#define NOTE 48
typedef struct {
    uint8_t ram[BK_RAM], rest[sizeof(BkState) - BK_RAM - BK_WRAM], note[NOTE];
    uint32_t late, wram, seg, start, picks;
} Entry;
typedef struct { uint32_t before, at, n; } Seg; /* `n` runs of equal pads from `at` on, after the input of `before` */
typedef struct { uint8_t p1, p2, frames; } Pads;

static Entry *entry;
static uint8_t (*wrams)[BK_WRAM];
static uint64_t *wram_hash;
static Seg *segs;
static Pads *store;
static uint32_t nentries, max_entries = 60000, nstarts, nwrams, max_wrams = 12000, nsegs = 1, max_segs = 4000000, nstore, max_store = 16000000, no_room;

#define TAIL_MAX 8192
static Pads tail[TAIL_MAX]; /* the input since the last state that was kept */
static uint32_t ntail, now_seg, now_start;
static uint8_t note[NOTE];

static void add_pads(uint8_t p1, uint8_t p2, uint32_t frames) {
    for (; frames; frames--) {
        Pads *t = ntail ? &tail[ntail - 1] : 0;
        if (t && t->p1 == p1 && t->p2 == p2 && t->frames < 255) { t->frames++; continue; }
        if (ntail == TAIL_MAX) fail("a run is too long");
        tail[ntail++] = (Pads){p1, p2, 1};
    }
}
static uint32_t wram_index(const uint8_t *w) {
    uint64_t h = 1469598103934665603ull, v;
    for (uint32_t i = 0; i < BK_WRAM; i += 8) { memcpy(&v, w + i, 8); h = (h ^ v) * 1099511628211ull; h ^= h >> 31; }
    for (uint32_t i = nwrams; i-- > 0;) if (wram_hash[i] == h && !memcmp(wrams[i], w, BK_WRAM)) return i;
    if (nwrams == max_wrams) return max_wrams;
    memcpy(wrams[nwrams], w, BK_WRAM);
    wram_hash[nwrams] = h;
    return nwrams++;
}
/* Keeps the state. When the table is full it takes the place of another one that is not a start. */
static void keep(const BkState *s, int is_start) {
    uint32_t w = wram_index(s->wram), i = nentries;
    if (w == max_wrams || nsegs == max_segs || nstore + ntail > max_store) { no_room++; return; }
    if (i == max_entries) { if (is_start || nstarts == i) return; i = nstarts + rnd(nentries - nstarts); }
    else nentries++;
    if (ntail) {
        memcpy(store + nstore, tail, ntail * sizeof *tail);
        segs[nsegs] = (Seg){now_seg, nstore, ntail};
        nstore += ntail;
        now_seg = nsegs++;
        ntail = 0;
    }
    Entry *e = &entry[i];
    memcpy(e->ram, s->ram, BK_RAM);
    memcpy(e->rest, (const uint8_t *)s + BK_RAM + BK_WRAM, sizeof e->rest);
    memcpy(e->note, note, NOTE);
    e->late = run.late; e->wram = w; e->seg = now_seg; e->start = now_start; e->picks = 0;
    if (is_start) nstarts = nentries;
}
static void take(BkState *s, const Entry *e) {
    memcpy(s->ram, e->ram, BK_RAM);
    memcpy(s->wram, wrams[e->wram], BK_WRAM);
    memcpy((uint8_t *)s + BK_RAM + BK_WRAM, e->rest, sizeof e->rest);
    memcpy(note, e->note, NOTE);
    run.late = e->late; now_seg = e->seg; now_start = e->start; ntail = 0;
}

/* --- hits */

#define HITS 4096
typedef struct { char *text; uint64_t count, in_record, first; uint32_t kept; } Hit;
static Hit hits[HITS];
static uint32_t nhits, hits_now, now_hits[64];
static uint64_t steps_done;
static const char *out_dir;
static uint32_t keep_examples = 3;

#define EXTRA 64
#define EXTRA_AT 0x80000000u /* Entry.start of the first start from a file */
static const char *extra[EXTRA];
static uint32_t nextra;

/* Something odd. The text says what, and hits with the same text are one kind. */
static void __attribute__((format(printf, 1, 2))) hit(const char *fmt, ...) {
    char t[256];
    va_list v;
    va_start(v, fmt);
    vsnprintf(t, sizeof t, fmt, v);
    va_end(v);
    uint32_t h = (uint32_t)keys_hash_bytes((const uint8_t *)t, (int)strlen(t)) % HITS, n = 0;
    while (hits[h].text && strcmp(hits[h].text, t) && ++n < HITS) h = (h + 1u) % HITS;
    if (n == HITS) return;
    if (!hits[h].text) { hits[h].text = strdup(t); hits[h].first = steps_done; nhits++; }
    if (learning) hits[h].in_record++;
    else hits[h].count++;
    if (hits_now < 64) now_hits[hits_now++] = h;
}
static void lines(FILE *f, const Pads *p, uint32_t n, uint32_t *frames, uint8_t *any1, uint8_t *any2, int *opposite) {
    for (uint32_t i = 0; i < n; i++) {
        *any1 |= p[i].p1; *any2 |= p[i].p2;
        *opposite |= (p[i].p1 & 0x30u) == 0x30u || (p[i].p1 & 0xC0u) == 0xC0u;
        *frames += p[i].frames;
        for (uint32_t k = 0; k < p[i].frames; k++) fprintf(f, "%02x %02x\n", p[i].p1, p[i].p2);
    }
}
static void example(uint32_t h) {
    static uint32_t chain[1u << 16];
    uint32_t n = 0, frames = 0;
    uint8_t any1 = 0, any2 = 0;
    int opposite = 0;
    char path[1024];
    snprintf(path, sizeof path, "%s/%04u-%u.pads", out_dir, h, hits[h].kept);
    FILE *f = fopen(path, "w");
    if (!f) fail("cannot write into --out");
    for (uint32_t g = now_seg; g && n < 1u << 16; g = segs[g].before) chain[n++] = g;
    while (n--) lines(f, store + segs[chain[n]].at, segs[chain[n]].n, &frames, &any1, &any2, &opposite);
    lines(f, tail, ntail, &frames, &any1, &any2, &opposite);
    fclose(f);
    snprintf(path, sizeof path, "%s/examples.txt", out_dir);
    f = fopen(path, "a");
    if (!f) fail("cannot write into --out");
    fprintf(f, "%04u-%u ", h, hits[h].kept++);
    if (now_start < EXTRA_AT) fprintf(f, "frame %u", now_start);
    else fprintf(f, "start %s", extra[now_start - EXTRA_AT]);
    fprintf(f, " +%u opposite %d second %02X step %llu: %s\n", frames, opposite, any2, (unsigned long long)steps_done, hits[h].text);
    fclose(f);
}

/* --- the rules */

static int enough; /* the rules set it to end this run, for example when the player is dead */
typedef struct {
    const BkState *was, *now; /* before and after the step */
    uint8_t pad1, pad2;
    uint32_t frames;          /* that the step took */
    uint8_t *note;            /* NOTE bytes for the rules; they stay with a state, and are 0 at the start */
} Look;

static uint32_t wrote_at;
static uint16_t wrote_addr;
static void on_write(void *user, const BkState *s, uint16_t pc, uint16_t addr, uint8_t old, uint8_t val) {
    (void)user; (void)old; (void)val;
    if (addr == wrote_addr) wrote_at = bk_phys(&rom, s, pc);
}
/* The place of the last instruction that wrote to addr in this step; BK_PHYS_SIZE if none did. */
static uint32_t __attribute__((unused)) who_wrote(const Look *l, uint16_t addr) {
    BkRun r;
    static BkState s;
    bk_run_default(&r);
    r.miss_tile = run.miss_tile; r.hit_row = run.hit_row; r.hit_col = run.hit_col; r.max_instrs = run.max_instrs;
    r.watch = on_write; r.watch_lo = r.watch_hi = wrote_addr = addr;
    wrote_at = BK_PHYS_SIZE;
    s = *l->was;
    bk_step(&rom, &r, &s, l->pad1, l->pad2);
    return wrote_at;
}

#ifdef RULES
#include RULES
#else
static void rules_start(void) {}
static void rules(const Look *l) { (void)l; }
static void rules_stuck(const Look *l) { char b[16]; hit("stuck, idle at %s", place_name(bk_phys(&rom, l->now, l->now->pc), b)); }
#endif

#define TUPLES 32
static struct { Keys k; uint8_t shift[KEYS_MAX]; } tuple[TUPLES];
static int ntuples;

/* Looks at a step that is done: the rules, the tuples, the places. */
static void look(const BkState *was, const BkState *now, uint8_t p1, uint8_t p2, BkError e) {
    char a[16], b[16];
    if (odd_place) hit("code that is not in the list: %s after %s", place_name(odd_place, a), place_name(odd_from, b));
    odd_place = 0;
    if (e) { hit("stop: %s at %s", bk_error(e), place_name(bk_phys(&rom, now, run.err_pc), a)); return; }
    for (int i = 0; i < ntuples; i++) {
        uint8_t v[KEYS_MAX];
        for (int j = 0; j < tuple[i].k.n; j++) v[j] = now->ram[tuple[i].k.a[j]] >> tuple[i].shift[j];
        novel((uint32_t)(IDS - 1 - i), keys_hash_bytes(v, tuple[i].k.n) >> 8);
    }
    Look l = {was, now, p1, p2, run.frames, note};
    rules(&l);
}
static BkError one_step(BkState *s, uint8_t p1, uint8_t p2) {
    static BkState was;
    was = *s;
    hits_now = 0;
    fresh = 0;
    BkError e = step_pairs(&rom, &run, s, p1, p2);
    look(&was, s, p1, p2, e);
    return e;
}

/* --- input */

static uint8_t (*rec)[2];
static uint32_t nrec, opposite_pc, second_pc = 2;
static Pads phrase[1024];
static uint16_t phrase_at[65];
static uint32_t nphrases;

typedef struct {
    int from_record, second;
    uint32_t frame;                 /* of the record */
    uint8_t dir, tap, p2;
    uint32_t left, tap_at, tap_len; /* steps of this move; when its button goes down */
    const Pads *ph, *ph_end;
    uint32_t ph_left;
} Gen;

static uint8_t legal(uint8_t p) { /* without opposite directions, unless they are asked for */
    if (opposite_pc) return p;
    if ((p & 0x30u) == 0x30u) p &= (uint8_t)~(chance(50) ? 0x10u : 0x20u);
    if ((p & 0xC0u) == 0xC0u) p &= (uint8_t)~(chance(50) ? 0x40u : 0x80u);
    return p;
}
static uint32_t some_steps(void) {
    uint32_t k = rnd(100);
    return k < 18 ? 1u : k < 35 ? 2u + rnd(3) : k < 65 ? 5u + rnd(12) : k < 92 ? 17u + rnd(48) : 65u + rnd(96);
}
static void new_move(Gen *g) {
    uint32_t k = rnd(100);
    if (nphrases && chance(4)) {
        uint32_t i = rnd(nphrases);
        g->ph = phrase + phrase_at[i]; g->ph_end = phrase + phrase_at[i + 1]; g->ph_left = g->ph->frames;
        return;
    }
    g->left = some_steps();
    g->tap = 0;
    g->p2 = g->second && chance(30) ? (uint8_t)rnd(256) : 0;
    if (chance(opposite_pc)) g->dir = (uint8_t)(rnd(16) << 4);
    else if (k < 84) g->dir = (uint8_t)(0x10u << rnd(4));
    else if (k < 91) g->dir = 0;
    else if (k < 97) g->dir = legal((uint8_t)(rnd(16) << 4));
    else { g->dir = legal((uint8_t)rnd(256)); return; }
    k = rnd(200);
    g->tap = k < 60 ? 0x01 : k < 120 ? 0x02 : k < 126 ? 0x03 : k < 129 ? 0x08 : k < 130 ? 0x04 : 0;
    g->tap_at = rnd(g->left);
    g->tap_len = chance(80) ? 1u + rnd(3) : 1u + rnd(g->left);
}
static void begin(Gen *g, uint32_t start) {
    memset(g, 0, sizeof *g);
    g->from_record = nrec && chance(40);
    g->second = chance(second_pc);
    int64_t f = (int64_t)start + (int64_t)rnd(400) - 120;
    if (chance(10)) f = rnd(nrec ? nrec : 1u);
    g->frame = f < 0 ? 0u : (uint32_t)f;
}
static void next_pads(Gen *g, uint8_t *p1, uint8_t *p2) {
    if (g->ph) {
        *p1 = g->ph->p1; *p2 = g->ph->p2;
        if (!--g->ph_left) { if (++g->ph == g->ph_end) g->ph = 0; else g->ph_left = g->ph->frames; }
        return;
    }
    if (g->from_record && !g->left) {
        if (g->frame < nrec && !chance(2)) { *p1 = rec[g->frame][0]; *p2 = rec[g->frame][1]; return; }
        new_move(g);
        if (g->left > 12) g->left = 1u + g->left % 12u;
        if (g->ph) { next_pads(g, p1, p2); return; }
    }
    if (!g->left) { new_move(g); if (g->ph) { next_pads(g, p1, p2); return; } }
    uint32_t at = --g->left;
    *p1 = (uint8_t)(g->dir | (g->tap && at <= g->tap_at && at + g->tap_len > g->tap_at ? g->tap : 0u));
    *p2 = g->p2;
}
static void read_phrases(const char *path) { /* one a line: PAD[:PAD]*STEPS ... */
    FILE *f = fopen(path, "r");
    char line[1024];
    uint32_t n = 0;
    if (!f) fail("cannot open --phrases");
    while (nphrases < 64 && fgets(line, sizeof line, f)) {
        uint32_t was = n;
        for (char *p = strtok(line, " \t\n"); p && *p != '#' && n < 1024; p = strtok(0, " \t\n")) {
            unsigned a, b = 0, c;
            if (sscanf(p, "%x*%u", &a, &c) != 2 && sscanf(p, "%x:%x*%u", &a, &b, &c) != 3) fail("bad phrase");
            phrase[n++] = (Pads){(uint8_t)a, (uint8_t)b, (uint8_t)c};
        }
        if (n > was) phrase_at[++nphrases] = (uint16_t)n;
    }
    fclose(f);
}

/* --- record and search */

static uint8_t (*read_pads(const char *path, uint32_t *n))[2] {
    FILE *f = fopen(path, "r");
    uint8_t (*p)[2] = room(1u << 20, 2);
    unsigned a, b;
    if (!f) fail("cannot open the pads");
    for (*n = 0; *n < 1u << 20 && fscanf(f, "%x %x", &a, &b) == 2; ++*n) { p[*n][0] = (uint8_t)a; p[*n][1] = (uint8_t)b; }
    fclose(f);
    return p;
}
static const char *starts_dir;
static void save_start(const BkState *s, uint32_t frame) {
    char path[1024];
    snprintf(path, sizeof path, "%s/%u.st", starts_dir, frame);
    FILE *f = fopen(path, "wb");
    if (!f || fwrite(s, sizeof *s, 1, f) != 1 || fclose(f)) fail("cannot write into --save-starts");
}
static void run_record(BkState *s, uint32_t frame, uint32_t from, uint32_t to, uint32_t every, const uint8_t *lag) {
    uint32_t n = 0;
    learning = 1;
    for (; frame < to && frame < nrec; steps_done++) {
        now_start = frame;
        ntail = 0;
        if (frame >= from && n % every == 0) { keep(s, 1); if (starts_dir) save_start(s, frame); }
        BkError e = one_step(s, rec[frame][0], rec[frame][1]);
        if (e) { printf("the record stops at frame %u: %s\n", frame, bk_error(e)); break; }
        uint32_t took = run.frames;
        if (lag) { for (took = 1; frame + took < nrec && lag[frame + took]; took++) {} run.late = 0; }
        frame += took;
        n++;
    }
    learning = 0;
    printf("record: %u steps up to frame %u, %u starts, %u pairs of instructions, %u values\n", n, frame, nstarts, npairs, nseen);
}
static void add_starts(void) {
    static BkState s;
    ntail = 0;
    now_seg = 0;
    memset(note, 0, sizeof note);
    for (uint32_t i = 0; i < nextra; i++) {
        if (!keys_load_state(extra[i], &s)) fail("cannot read a --start");
        run.late = 0;
        now_start = EXTRA_AT + i;
        keep(&s, 1);
    }
}
static uint32_t pick(void) {
    uint32_t k = rnd(100), i, best = 0, recent = nentries / 10u + 1u;
    if (k < 25) return rnd(nstarts);
    for (int t = 0; t < 3; t++) {
        i = k < 60 && nentries > nstarts ? nentries - 1u - rnd(recent) : rnd(nentries);
        if (!t || entry[i].picks < entry[best].picks) best = i;
    }
    return best;
}
static int by_count(const void *a, const void *b) {
    const Hit *x = &hits[*(const uint32_t *)a], *y = &hits[*(const uint32_t *)b];
    return x->count < y->count ? -1 : x->count > y->count;
}
static void report(FILE *f, double secs) {
    static uint32_t order[HITS];
    uint32_t n = 0, places = 0, all = 0;
    for (uint32_t p = 0; p < BK_PHYS_SIZE; p++) { places += ran[p]; all += listed[p]; }
    fprintf(f, "steps %llu (%.0f a second), states %u, cartridge RAMs %u, values %u, pairs %u, instructions %u of %u, kinds of hits %u, no room %u\n",
            (unsigned long long)steps_done, secs > 0 ? (double)steps_done / secs : 0., nentries, nwrams, nseen, npairs, places, all, nhits, no_room);
    for (uint32_t i = 0; i < HITS; i++) if (hits[i].text && hits[i].count) order[n++] = i;
    qsort(order, n, sizeof *order, by_count);
    for (int recorded = 0; recorded < 2; recorded++) for (uint32_t i = 0; i < n; i++) {
        const Hit *h = &hits[order[i]];
        if ((h->in_record != 0) == recorded) fprintf(f, "%04u %9llu %6llu %s\n", order[i], (unsigned long long)h->count, (unsigned long long)h->in_record, h->text);
    }
    fflush(f);
}
static void report_file(double secs) {
    char path[1024];
    snprintf(path, sizeof path, "%s/hits.txt", out_dir);
    FILE *f = fopen(path, "w");
    if (!f) fail("cannot write into --out");
    fprintf(f, "# number, count, times in the record, what\n");
    report(f, secs);
    for (int i = 0; i < IDS; i++) if (by_id[i][0] || by_id[i][1]) fprintf(f, "values of kind %d: record %u, search %u\n", i, by_id[i][0], by_id[i][1]);
    fclose(f);
    snprintf(path, sizeof path, "%s/not-run.txt", out_dir);
    f = fopen(path, "w");
    if (!f) fail("cannot write into --out");
    char b[16];
    for (uint32_t p = 0; p < BK_PHYS_SIZE; p++) if (listed[p] && !ran[p]) fprintf(f, "%s\n", place_name(p, b));
    fclose(f);
}
static double search(uint64_t steps, uint32_t len_a, uint32_t len_b, const Keys *set, uint64_t progress) {
    static BkState s;
    clock_t t0 = clock();
    uint64_t next = progress;
    steps_done = 0;
    while (steps_done < steps) {
        Entry *e = &entry[pick()];
        Gen g;
        e->picks++;
        take(&s, e);
        begin(&g, e->start);
        enough = 0;
        for (int i = 0; i < set->n; i++) s.ram[set->a[i]] = set->v[i];
        for (uint32_t n = len_a + rnd(len_b - len_a + 1u); n; n--) {
            uint8_t p1, p2;
            next_pads(&g, &p1, &p2);
            BkError err = one_step(&s, p1, p2);
            steps_done++;
            uint32_t took = err ? 1u : run.frames;
            add_pads(p1, p2, took);
            g.frame += took;
            for (uint32_t i = 0; i < hits_now; i++) {
                Hit *h = &hits[now_hits[i]];
                if (out_dir && !h->in_record && h->kept < keep_examples && h->count > h->kept) example(now_hits[i]);
            }
            if (err) break;
            if (fresh) keep(&s, 0);
            if (enough) break;
        }
        if (steps_done >= next) {
            double secs = (double)(clock() - t0) / CLOCKS_PER_SEC;
            printf("steps %llu, %.0f a second, states %u, values %u, pairs %u, kinds of hits %u\n", (unsigned long long)steps_done, (double)steps_done / secs, nentries, nseen, npairs, nhits);
            fflush(stdout);
            if (out_dir) report_file(secs);
            next += progress;
        }
    }
    return (double)(clock() - t0) / CLOCKS_PER_SEC;
}

/* Looks for kept states in which no input changes anything that --alive lists. */
static int moves(const Entry *e, const Keys *alive, uint32_t steps) {
    static BkState s;
    uint8_t dir = 0, tap = 0;
    take(&s, e);
    for (uint32_t i = 0; i < steps; i++) {
        if (i % 24u == 0) { dir = (uint8_t)(0x10u << rnd(4)); tap = (uint8_t)rnd(4); }
        if (step_pairs(&rom, &run, &s, (uint8_t)(dir | (i % 24u < 2u ? tap : 0u)), 0)) return 1;
        for (int k = 0; k < alive->n; k++) if (s.ram[alive->a[k]] != e->ram[alive->a[k]]) return 1;
    }
    return 0;
}
static void stuck(const Keys *alive, uint32_t steps) {
    static BkState s, was;
    uint32_t n = 0;
    for (uint32_t i = nstarts; i < nentries; i++) {
        if (moves(&entry[i], alive, steps / 4u) || moves(&entry[i], alive, steps) || moves(&entry[i], alive, steps)) continue;
        take(&s, &entry[i]);
        was = s;
        hits_now = 0;
        Look l = {&was, &s, 0, 0, 1, note};
        rules_stuck(&l);
        n++;
        for (uint32_t k = 0; k < hits_now; k++) if (out_dir && hits[now_hits[k]].kept < keep_examples) example(now_hits[k]);
    }
    printf("stuck: %u of %u states\n", n, nentries - nstarts);
}

/* --- one input from a saved state */

/* Runs it. Returns the number of frames up to the first hit that begins with `want`, or 0. */
static uint32_t frames_to(const BkState *start, const uint8_t (*p)[2], uint32_t n, const char *want, int show) {
    static BkState s;
    uint32_t f = 0;
    if (have_list) forget_pairs();
    s = *start;
    run.late = 0;
    memset(note, 0, sizeof note);
    for (uint32_t step = 1; f < n; step++) {
        BkError e = one_step(&s, p[f][0], p[f][1]);
        uint32_t took = e ? 1u : run.frames;
        for (uint32_t i = 0; i < hits_now; i++) {
            const char *t = hits[now_hits[i]].text;
            if (show) printf("step %u, frame +%u: %s\n", step, f, t);
            if (want && !strncmp(t, want, strlen(want))) return f + took > n ? n : f + took;
        }
        if (e) break;
        f += took;
    }
    return 0;
}
static void shrink(const BkState *start, uint8_t (*p)[2], uint32_t n, const char *want, const char *out) {
    uint8_t (*q)[2] = room(n + 1u, 2);
    uint32_t got = frames_to(start, (const uint8_t (*)[2])p, n, want, 0), tries = 0;
    if (!got) fail("the input does not show that hit");
    n = got;
    for (int again = 1; again;) {
        again = 0;
        for (uint32_t size = n / 2u ? n / 2u : 1u;; size /= 2u) {
            for (uint32_t at = 0; at + size <= n;) { /* without a piece */
                memcpy(q, p, at * 2u);
                memcpy(q + at, p + at + size, (n - at - size) * 2u);
                tries++;
                if ((got = frames_to(start, (const uint8_t (*)[2])q, n - size, want, 0))) { n = got; memcpy(p, q, n * 2u); again = 1; }
                else at += size;
            }
            for (uint32_t at = 0; at < n; at += size) for (int same = 0; same < 2; same++) { /* a piece without input, or as before it */
                uint32_t end = at + size < n ? at + size : n, changed = 0;
                if (same && !at) continue;
                memcpy(q, p, n * 2u);
                for (uint32_t i = at; i < end; i++) {
                    uint8_t a = same ? p[at - 1][0] : 0, b = same ? p[at - 1][1] : 0;
                    changed |= (uint32_t)(q[i][0] != a || q[i][1] != b);
                    q[i][0] = a; q[i][1] = b;
                }
                if (!changed || (same && !p[at - 1][0] && !p[at - 1][1])) continue;
                tries++;
                if ((got = frames_to(start, (const uint8_t (*)[2])q, n, want, 0)) && (got < n || !same)) { n = got; memcpy(p, q, n * 2u); again = 1; }
            }
            if (size == 1) break;
        }
    }
    printf("shrunk to %u frames in %u tries\n", n, tries);
    for (uint32_t i = 0, k; i < n; i += k) {
        for (k = 1; i + k < n && !memcmp(p[i], p[i + k], 2); k++) {}
        printf(" %02X:%02X*%u", p[i][0], p[i][1], k);
    }
    printf("\n");
    if (!out) return;
    FILE *f = fopen(out, "w");
    if (!f) fail("cannot write --out");
    for (uint32_t i = 0; i < n; i++) fprintf(f, "%02x %02x\n", p[i][0], p[i][1]);
    fclose(f);
}

/* --- options */

static void read_list(const char *path) {
    FILE *f = fopen(path, "r");
    char t[64];
    if (!f) fail("cannot open --instrs");
    while (fscanf(f, "%63s", t) == 1) {
        uint32_t p = place_of(t);
        if (p == BK_PHYS_SIZE) fail("a place in --instrs is none");
        listed[p] = 1;
    }
    have_list = 1;
    fclose(f);
}
static uint8_t *read_lag(const char *path) {
    FILE *f = fopen(path, "r");
    uint8_t *lag = room(1u << 20, 1);
    unsigned a;
    if (!f) fail("cannot open --lag");
    while (fscanf(f, "%u", &a) == 1) if (a < 1u << 20) lag[a] = 1;
    fclose(f);
    return lag;
}
static int add_tuple(char *t) { /* HEX[/SHIFT],.. */
    if (ntuples == TUPLES) return 0;
    Keys *k = &tuple[ntuples].k;
    for (char *p = strtok(t, ","); p; p = strtok(0, ",")) {
        unsigned a, sh = 0;
        if (k->n == KEYS_MAX || sscanf(p, "%x/%u", &a, &sh) < 1 || a >= BK_RAM || sh > 7) return 0;
        tuple[ntuples].shift[k->n] = (uint8_t)sh;
        k->a[k->n++] = (uint16_t)a;
    }
    return tuple[ntuples++].k.n > 0;
}

int main(int argc, char **argv) {
    char err[99];
    static BkState s, start;
    static Keys set, alive;
    uint64_t steps = 1000000, progress = 5000000;
    uint32_t every = 100, from = 0, to = 0xFFFFFFFFu, len_a = 20, len_b = 300, npads = 0, more = 0, still = 1200;
    const char *record = 0, *replay = 0, *want = 0;
    uint8_t *lag = 0;
    int loaded = 0;
    bk_run_default(&run);
    run.max_instrs = 300000u;
    if (argc < 3 || bk_load(argv[1], &rom, err, sizeof err)) { fprintf(stderr, "fuzz ROM --record PADS --steps N ...; see fuzz.c\n"); return 2; }
    for (int i = 2; i < argc; i += 2) {
        const char *o = argv[i];
        char *v = i + 1 < argc ? argv[i + 1] : "";
        int ok = 1;
        if (!strcmp(o, "--record")) record = v;
        else if (!strcmp(o, "--lag")) lag = read_lag(v);
        else if (!strcmp(o, "--steps")) steps = strtoull(v, 0, 10);
        else if (!strcmp(o, "--seed")) seed = strtoull(v, 0, 10) * 2654435761ull + 1u;
        else if (!strcmp(o, "--every")) ok = (every = (uint32_t)strtoul(v, 0, 10)) > 0;
        else if (!strcmp(o, "--from")) from = (uint32_t)strtoul(v, 0, 10);
        else if (!strcmp(o, "--save-starts")) starts_dir = v;
        else if (!strcmp(o, "--start")) { if ((ok = nextra < EXTRA)) extra[nextra++] = v; }
        else if (!strcmp(o, "--to")) to = (uint32_t)strtoul(v, 0, 10);
        else if (!strcmp(o, "--tuple")) ok = add_tuple(v);
        else if (!strcmp(o, "--instrs")) read_list(v);
        else if (!strcmp(o, "--phrases")) read_phrases(v);
        else if (!strcmp(o, "--len")) ok = sscanf(v, "%u-%u", &len_a, &len_b) == 2 && len_a && len_a <= len_b && len_b <= TAIL_MAX / 4;
        else if (!strcmp(o, "--entries")) max_entries = (uint32_t)strtoul(v, 0, 10);
        else if (!strcmp(o, "--opposite")) opposite_pc = (uint32_t)strtoul(v, 0, 10);
        else if (!strcmp(o, "--second")) second_pc = (uint32_t)strtoul(v, 0, 10);
        else if (!strcmp(o, "--set")) ok = keys_conditions(v, &set);
        else if (!strcmp(o, "--alive")) ok = keys_list(v, &alive);
        else if (!strcmp(o, "--stuck")) still = (uint32_t)strtoul(v, 0, 10);
        else if (!strcmp(o, "--out")) out_dir = v;
        else if (!strcmp(o, "--keep")) keep_examples = (uint32_t)strtoul(v, 0, 10);
        else if (!strcmp(o, "--miss-tile")) run.miss_tile = (int)strtoul(v, 0, 16);
        else if (!strcmp(o, "--limit")) run.max_instrs = (uint32_t)strtoul(v, 0, 10);
        else if (!strcmp(o, "--progress")) ok = (progress = strtoull(v, 0, 10)) > 0;
        else if (!strcmp(o, "--load")) ok = loaded = keys_load_state(v, &start);
        else if (!strcmp(o, "--replay")) replay = v;
        else if (!strcmp(o, "--shrink")) want = v;
        else if (!strcmp(o, "--tail")) more = (uint32_t)strtoul(v, 0, 10);
        else ok = 0;
        if (!ok || i + 1 >= argc) { fprintf(stderr, "fuzz: bad option %s\n", o); return 2; }
    }
    seen = room(1u << SEEN_BITS, sizeof *seen);
    rules_start();
    if (replay) {
        if (!loaded) fail("--replay needs --load");
        uint8_t (*p)[2] = read_pads(replay, &npads);
        if (want) shrink(&start, p, npads, want, out_dir);
        else frames_to(&start, (const uint8_t (*)[2])p, npads + more < 1u << 20 ? npads + more : npads, 0, 1);
        return 0;
    }
    if (!record) fail("--record is missing");
    rec = read_pads(record, &nrec);
    entry = room(max_entries, sizeof *entry);
    wrams = room(max_wrams, BK_WRAM);
    wram_hash = room(max_wrams, sizeof *wram_hash);
    segs = room(max_segs, sizeof *segs);
    store = room(max_store, sizeof *store);
    BkError e = bk_init(&rom, &run, &s, 0, 0);
    if (e) { fprintf(stderr, "fuzz: %s before the first step\n", bk_error(e)); return 1; }
    run_record(&s, run.frames + 1u, from, to, every, lag);
    add_starts();
    if (!nstarts) fail("no start between --from and --to");
    double secs = search(steps, len_a, len_b, &set, progress);
    if (alive.n) stuck(&alive, still);
    report(stdout, secs);
    if (out_dir) report_file(secs);
    return 0;
}
