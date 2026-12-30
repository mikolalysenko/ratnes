/*
 * slice.h: which instructions can a search leave out? For reduce.c, after the calls, with RT_PLAIN and `bold`.
 *
 * It follows the recorded runs backwards from the bytes that the question looks at. An instruction stays if a
 * later one that stays needs what it makes, or if it decides whether one that stays is run (M. Weiser, Program
 * slicing, 1984; B. Korel and J. Laski, Dynamic program slicing, 1988). The others become NOPs. A branch that
 * stays out goes the shorter way to where its two ways meet: past it, or always along it (opcode 0x80, which
 * machine.h knows with RT_SLICED).
 *
 * An instruction that stays does so in all its runs, so its inputs are right each time. These stay whatever they do:
 * writes to the board, to $2000, $4016 and $4017; the loop in which a frame ends; returns and jumps to a place from memory; what
 * changes the stack pointer in a way that isn't a pair of a push and a pull. A push and its pull stay or go together.
 *
 * Nothing here is proved. reduce.c plays the result against the whole program, and gives the runs in which it is
 * wrong back to this.
 */
#ifndef ROUTE_SLICE_H
#define ROUTE_SLICE_H

#define PART_ 16u          /* frames between two states that are kept */
#define NONE_ 0xFFFFFu     /* no place, and the end of a routine */
#define SETS_ (1u << 22)
#define STEPS_ (1u << 20)

typedef struct { u32 place; u16 ad; u8 op, sp, ptr, kind; } Step;
enum { STEP, PUSHED, LOOKS, BEGINS, ENDS };
enum { IN_A = 1, IN_X = 2, IN_Y = 4, IN_C = 8, IN_Z = 16, IN_N = 32, IN_V = 64, FLAGS_IN = 120 };
typedef struct { Step *step; size_t n; u8 *data; } Trace;

static __thread u16 looked[256];
static __thread u32 looked_n;
static u32 slice_saw(u32 at) { if (looked_n < 256u) looked[looked_n++] = (u16)at; return at; }

static void put(Trace *t, u32 kind, u32 place, u32 ad, u32 op, u32 sp, u32 ptr) {
    if (t->n == STEPS_) { fprintf(stderr, "reduce: a frame is too long\n"); exit(2); }
    t->step[t->n++] = (Step){place, (u16)ad, (u8)op, (u8)sp, (u8)ptr, (u8)kind};
}
/* From machine.h, before each instruction and at each interrupt. */
static void slice_note(Ctx *c, const Regs *r, u32 place, u32 b0, u32 b1, u32 b2) {
    const RtState *s = c->s;
    Trace *t = c->log;
    const u32 info = RT_INFO[b0], mode = info >> 3 & 15u, word = b1 | b2 << 8;
    u32 ad = 0xFFFFu, z = b1, wide = 0;
    if (!t) return;
    switch (mode) {
    case M_ZP: ad = b1; break;
    case M_ZX: ad = (b1 + r->x) & 0xFFu; break;
    case M_ZY: ad = (b1 + r->y) & 0xFFu; break;
    case M_AB: ad = word; break;
    case M_AX: ad = (word + r->x) & 0xFFFFu; break;
    case M_AY: ad = (word + r->y) & 0xFFFFu; break;
    case M_IX: z = (b1 + r->x) & 0xFFu; ad = s->ram[z] | (u32)s->ram[(z + 1u) & 0xFFu] << 8; break;
    case M_IY: ad = ((s->ram[z] | (u32)s->ram[(z + 1u) & 0xFFu] << 8) + r->y) & 0xFFFFu; break;
    default: if (b0 == 0x6Cu) { ad = word; wide = 1; }
    }
    if (ad < 0x2000u) ad &= 0x7FFu;
    else if (ad < 0x4000u) ad &= 0x2007u;
    else if (ad >= 0x8000u && t->data && (wide || (info & 0x2000u))) {
        t->data[rt_place(c, ad)] = 1;
        if (wide) t->data[rt_place(c, (ad & 0xFF00u) | ((ad + 1u) & 0xFFu))] = 1;
    }
    if (ad == 0x4016u && (info & 0x4000u)) { /* does this write load the pads? */
        const u32 what = info >> 7 & 63u, v = what == O_STA ? r->a : what == O_STX ? r->x : r->y;
        z = (v | s->strobe) & 1u;
    }
    put(t, STEP, place == RT_NEVER ? NONE_ : place, ad, b0, r->sp, z);
}
static void slice_pushed(Ctx *c) { if (c->log) put(c->log, PUSHED, NONE_, 0, 0, c->s->s, 0); }

/* What an instruction makes and what it needs, among registers and flags. */
static u32 makes[256], needs[256];
static void learn_ops(void) {
    for (u32 op = 0; op < 256u; op++) {
        const u32 info = RT_INFO[op], what = info >> 7 & 63u, mode = info >> 3 & 15u;
        u32 d = 0, u = mode == M_ZX || mode == M_AX || mode == M_IX ? IN_X : mode == M_ZY || mode == M_AY || mode == M_IY ? IN_Y : 0;
        const u32 nz = IN_N | IN_Z, acc = mode == M_IMP ? IN_A : 0;
        switch (what) {
        case O_ORA: case O_AND: case O_EOR: d = IN_A | nz; u |= IN_A; break;
        case O_ADC: case O_SBC: d = IN_A | nz | IN_C | IN_V; u |= IN_A | IN_C; break;
        case O_CMP: d = nz | IN_C; u |= IN_A; break;
        case O_CPX: d = nz | IN_C; u |= IN_X; break;
        case O_CPY: d = nz | IN_C; u |= IN_Y; break;
        case O_BIT: d = nz | IN_V; u |= IN_A; break;
        case O_LDA: case O_PLA: d = IN_A | nz; break;
        case O_LDX: case O_TSX: d = IN_X | nz; break;
        case O_LDY: d = IN_Y | nz; break;
        case O_STA: case O_PHA: u |= IN_A; break;
        case O_STX: case O_TXS: u |= IN_X; break;
        case O_STY: u |= IN_Y; break;
        case O_ASL: case O_LSR: d = nz | IN_C | acc; u |= acc; break;
        case O_ROL: case O_ROR: d = nz | IN_C | acc; u |= IN_C | acc; break;
        case O_INC: case O_DEC: d = nz; break;
        case O_TAX: d = IN_X | nz; u |= IN_A; break;
        case O_TAY: d = IN_Y | nz; u |= IN_A; break;
        case O_TXA: d = IN_A | nz; u |= IN_X; break;
        case O_TYA: d = IN_A | nz; u |= IN_Y; break;
        case O_INX: case O_DEX: d = IN_X | nz; u |= IN_X; break;
        case O_INY: case O_DEY: d = IN_Y | nz; u |= IN_Y; break;
        case O_CLC: case O_SEC: d = IN_C; break;
        case O_CLV: d = IN_V; break;
        case O_PHP: u |= FLAGS_IN; break;
        case O_PLP: case O_RTI: d = FLAGS_IN; break;
        case O_BRANCH: { static const u8 flag[4] = {IN_N, IN_V, IN_C, IN_Z}; u |= flag[op >> 6]; break; }
        default: break;
        }
        makes[op] = d; needs[op] = u;
    }
}

/* Sets of numbers that several threads fill. */
typedef struct { u64 *at; u32 n; } Set;
static Set edges, sites, pairs, joins, froms;
static int add(Set *s, u64 key) {
    key++;
    for (u32 h = (u32)((key * 0x9E3779B97F4A7C15ull) >> 42);; h = (h + 1u) & (SETS_ - 1u)) {
        u64 is = __atomic_load_n(&s->at[h], __ATOMIC_RELAXED);
        if (is == key) return 0;
        if (is) continue;
        if (__atomic_compare_exchange_n(&s->at[h], &is, key, 0, __ATOMIC_RELAXED, __ATOMIC_RELAXED)) {
            if (__atomic_add_fetch(&s->n, 1, __ATOMIC_RELAXED) > SETS_ / 4u * 3u) { fprintf(stderr, "reduce: the program has too many ways\n"); exit(2); }
            return 1;
        }
        if (is == key) return 0;
    }
}
static void empty(Set *s) { if (!s->at && !(s->at = malloc(8u * (size_t)SETS_))) exit(2); memset(s->at, 0, 8u * (size_t)SETS_); s->n = 0; }
#define EACH(s, key) for (u32 h_ = 0; h_ < SETS_; h_++) if ((s)->at[h_]) for (u64 key = (s)->at[h_] - 1u, one_ = 1; one_; one_ = 0)

static u8 *stays, *must, *ran, *as_data, *ended; /* [place]: stays in; stays if its routine is run; was run; was read; a frame ended there */
static RtState **kept;                   /* [run][part] */
static u32 *parts_of;                    /* [run]: how many parts it has */
static u32 tsx;

static u32 op_len(u32 op) { return RT_INFO[op] >> 18 & 3u; }
static int is_push(u32 p) { return p != NONE_ && (rom.prg[p] == 0x48u || rom.prg[p] == 0x08u || rom.prg[p] == 0x20u); }

/* Plays up to PART_ frames of a run and writes down its steps. The frames played, fewer if the run ends. */
static u32 record(Ctx *c, RtState *s, Trace *t, const Run *r, size_t f) {
    u32 n = 0;
    t->n = 0;
    for (; n < PART_ && f + n < r->n; n++) {
        const u32 pad = way[r->at + f + n];
        put(t, BEGINS, NONE_, 0, 0, 0, 0);
        rt_context(c, &rom, s, pad & 255u, pad >> 8);
        c->log = t;
        const u32 e = rt_frame(c);
        c->log = 0;
        looked_n = 0;
        seek_on(s, pad);
        const u64 v = seen(s, pad, e);
        for (u32 i = 0; i < looked_n; i++) put(t, LOOKS, NONE_, looked[i], 0, 0, 0);
        put(t, ENDS, NONE_, 0, 0, 0, 0);
        if (!v || v == 2) return n;
    }
    return n;
}

/* Forward: the ways through each routine. A routine is known by its first place, and one that is entered by two calls
 * from different places is one routine. */
static void *walk(void *arg) {
    Trace t = {malloc(STEPS_ * sizeof(Step)), 0, as_data};
    (void)arg;
    if (!t.step) exit(2);
    for (;;) {
        const u32 r = __atomic_fetch_add(&next_run, 1, __ATOMIC_RELAXED);
        if (r >= runs) break;
        struct { u32 f, sp, last; } at[256];
        u32 own[256], depth = 0, site = NONE_, fresh = 1; /* fresh: the next step begins a routine, called at `site` */
        for (u32 i = 0; i < 256u; i++) own[i] = NONE_;
        Ctx c;
        memset(&c, 0, sizeof c);
        RtState s = run[r].from;
        free(kept[r]);
        if (!(kept[r] = malloc(((run[r].n - run[r].before) / PART_ + 1u) * sizeof s))) exit(2);
        parts_of[r] = 0;
        for (size_t f = run[r].before, k = 0; f < run[r].n; f += PART_, k++) {
            kept[r][k] = s; parts_of[r]++;
            const u32 played = record(&c, &s, &t, &run[r], f);
            for (size_t i = 0; i < t.n; i++) {
                const Step l = t.step[i];
                const u32 p = l.place, sp = l.sp;
#define EDGE(f, a, b) if ((a) != NONE_) add(&edges, (u64)(f) << 40 | (u64)(a) << 20 | (b))
                if (l.kind == ENDS && depth && !fresh) {
                    EDGE(at[depth - 1u].f, at[depth - 1u].last, NONE_);
                    if (at[depth - 1u].last != NONE_) ended[at[depth - 1u].last] = 1;
                }
                if (l.kind == PUSHED) {
                    own[sp] = own[(sp - 1u) & 255u] = own[(sp - 2u) & 255u] = NONE_;
                    fresh = 1; site = NONE_;
                }
                if (l.kind != STEP || p == NONE_) continue;
                const u32 what = RT_INFO[l.op] >> 7 & 63u;
                ran[p] = 1;
                if (fresh) {
                    if (depth == 256u) { memmove(&at[0], &at[1], 255u * sizeof at[0]); depth--; }
                    at[depth].f = p; at[depth].sp = sp; at[depth++].last = NONE_;
                    add(&sites, (u64)p << 20 | site);
                } else {
                    while (depth > 1u && sp > at[depth - 1u].sp) { depth--; EDGE(at[depth].f, at[depth].last, NONE_); }
                    EDGE(at[depth - 1u].f, at[depth - 1u].last, p);
                    at[depth - 1u].last = p;
                }
                at[depth - 1u].last = p;
                fresh = what == O_JSR; site = p;
                if (what == O_JSR) own[sp] = own[(sp - 1u) & 255u] = p;
                else if (what == O_PHA || what == O_PHP) own[sp] = p;
                else if (what == O_PLA || what == O_PLP) {
                    const u32 by = own[(sp + 1u) & 255u];
                    if (is_push(by)) add(&pairs, (u64)p << 20 | by); else must[p] = 1;
                } else if (what == O_RTS) {
                    const u32 a = own[(sp + 1u) & 255u], b = own[(sp + 2u) & 255u];
                    if (a != b || a == NONE_ || rom.prg[a] != 0x20u) must[p] = 1;
                } else if (what == O_TSX) tsx = 1;
                if (what == O_RTI || what == O_BRK || what == O_JMPI || what == O_TXS || what == O_CLI || what == O_SEI || what == O_PHP || what == O_PLP) must[p] = 1;
                if (RT_INFO[l.op] & 0x4000u) {
                    if (l.ad - 0x100u < 0x100u) own[l.ad & 255u] = p;
                    if (l.ad == 0x2000u || (l.ad == 0x2001u && RT_MAPPER == 4) || l.ad == 0x4016u || l.ad == 0x4017u || l.ad >= 0x8000u) stays[p] = 1;
                }
            }
            if (played < PART_) break;
        }
    }
    free(t.step);
    return 0;
}

/* Backward: what is needed at each step of the runs. `need` has a byte for each address of memory; the registers of
 * the picture chip's status and of the pads, which a read changes, are places like others. */
static void *back(void *arg) {
    Trace t = {malloc(STEPS_ * sizeof(Step)), 0, 0};
    u8 *need = malloc(65536);
    (void)arg;
    if (!t.step || !need) exit(2);
    for (;;) {
        const u32 r = __atomic_fetch_add(&next_run, 1, __ATOMIC_RELAXED);
        if (r >= runs) break;
        u32 live = 0;
        memset(need, 0, 65536);
        for (size_t k = parts_of[r]; k-- > 0; ) {
            Ctx c;
            memset(&c, 0, sizeof c);
            RtState s = kept[r][k];
            record(&c, &s, &t, &run[r], run[r].before + k * PART_);
            for (size_t i = t.n; i-- > 0; ) {
                const Step l = t.step[i];
                const u32 p = l.place, sp = l.sp, info = RT_INFO[l.op], what = info >> 7 & 63u, mode = info >> 3 & 15u;
#define SLOT(n) need[0x100u | ((sp + (n)) & 255u)]
                if (l.kind == LOOKS) need[l.ad] = 1;
                if (l.kind == BEGINS) need[0x2002] = 0;
                if (l.kind == PUSHED) {
                    if (SLOT(-2u)) live |= FLAGS_IN;
                    SLOT(0) = SLOT(-1u) = SLOT(-2u) = 0;
                }
                if (l.kind != STEP || p == NONE_) continue;
                u32 ad = l.ad, reads = info >> 13 & 1u, writes = info >> 14 & 1u;
                const u32 changes = reads && !writes && (ad == 0x2002u || ad == 0x4016u || ad == 0x4017u);
                if (what == O_PHA || what == O_PHP) { ad = 0x100u | sp; writes = 1; }
                if (what == O_PLA || what == O_PLP) { ad = 0x100u | ((sp + 1u) & 255u); reads = 1; }
                const u32 memory = ad < 0x2000u || ad - 0x6000u < 0x2000u || changes;
                int in = stays[p] || (makes[l.op] & live) || ((writes || changes) && memory && need[ad]);
                if (what == O_JSR && (SLOT(0) || SLOT(-1u))) in = 1;
                if (!in) continue;
                if (!stays[p]) __atomic_store_n(&stays[p], 1, __ATOMIC_RELAXED);
                live = (live & ~makes[l.op]) | needs[l.op];
                if (writes && memory) need[ad] = 0;
                if (writes && ad == 0x4016u && l.ptr) need[0x4016] = need[0x4017] = 0;
                if (reads && memory) need[ad] = 1;
                if (mode == M_IX || mode == M_IY) need[l.ptr] = need[(l.ptr + 1u) & 255u] = 1;
                if (what == O_JMPI && memory) need[ad] = need[(ad & 0xFF00u) | ((ad + 1u) & 255u)] = 1;
                if (what == O_JSR) SLOT(0) = SLOT(-1u) = 0;
                if (what == O_RTS) SLOT(1u) = SLOT(2u) = 1;
                if (what == O_RTI) SLOT(1u) = SLOT(2u) = SLOT(3u) = 1;
            }
        }
    }
    free(t.step); free(need);
    return 0;
}

/* The steps of a routine as a graph. A place that several routines come to is a node in each. */
typedef struct { u32 f, p, meet, far; } Node; /* meet: the first node that all ways from here pass; far: steps to the end */
static Node *node;
static u32 nodes, node_room;
typedef struct { u32 *from, *to; } Rows; /* the entries of row i: to[from[i]] .. to[from[i + 1] - 1] */
static u32 *node_at; /* a table of nodes by routine and place */
static u32 node_of(u32 f, u32 p) {
    for (u32 h = (u32)((((u64)f << 20 | p) * 0x9E3779B97F4A7C15ull) >> 42);; h = (h + 1u) & (SETS_ - 1u)) {
        if (!node_at[h]) {
            if (nodes == node_room && !(node = realloc(node, (node_room = 2u * node_room + 1024u) * sizeof *node))) exit(2);
            node[nodes] = (Node){f, p, NONE_ << 12, 0};
            node_at[h] = ++nodes;
            if (nodes > SETS_ / 2u) { fprintf(stderr, "reduce: the program has too many ways\n"); exit(2); }
            return nodes - 1u;
        }
        if (node[node_at[h] - 1u].f == f && node[node_at[h] - 1u].p == p) return node_at[h] - 1u;
    }
}
/* Rows by the upper or the lower half of each number in a set of pairs. */
static Rows rows(Set *s, u32 n, int lower) {
    Rows r = {calloc(n + 2u, 4), malloc(4u * (size_t)(s->n + 1u))};
    if (!r.from || !r.to) exit(2);
    EACH(s, k) r.from[(lower ? (u32)k : (u32)(k >> 32)) + 2u]++;
    for (u32 i = 1; i < n + 2u; i++) r.from[i] += r.from[i - 1u];
    EACH(s, k) r.to[r.from[(lower ? (u32)k : (u32)(k >> 32)) + 1u]++] = lower ? (u32)(k >> 32) : (u32)k;
    return r;
}
static void drop(Rows *r) { free(r->from); free(r->to); }
#define ROW(r, i, x) for (u32 k_ = (r).from[i], x; k_ < (r).from[(i) + 1u] && ((x = (r).to[k_]), 1); k_++)
#define NOWHERE (NONE_ << 12)

static u32 kind_of(u32 p) { return p == NONE_ ? 0u : RT_INFO[rom.prg[p]] >> 7 & 63u; }
/* Where a jump goes is known from its place, but for those that take it from memory. */
static int same_everywhere(u32 p) { const u32 w = kind_of(p); return w != O_JMPI && w != O_RTS && w != O_RTI && w != O_BRK && w != O_JSR; }

static Rows ways_on, needs_in; /* [node]: the next nodes; the branches that decide whether it is run */
static void graph(void) {
    /* The ways that a place was seen to go on, whatever the routine. */
    empty(&joins);
    EACH(&edges, k) {
        const u32 p = (u32)(k >> 20) & NONE_, q = (u32)k & NONE_;
        if (same_everywhere(p) || (kind_of(p) == O_JSR && q == p + 3u)) add(&joins, (u64)p << 32 | q);
    }
    Rows all_ways = rows(&joins, RT_PRG, 0);
    if (!node_at && !(node_at = malloc(4u * (size_t)SETS_))) exit(2);
    memset(node_at, 0, 4u * (size_t)SETS_);
    nodes = 0;
    node_of(NONE_, NONE_); /* node 0: the end */
    empty(&froms);
    EACH(&edges, k) {
        const u32 f = (u32)(k >> 40), a = node_of(f, (u32)(k >> 20) & NONE_), q = (u32)k & NONE_;
        add(&froms, (u64)a << 32 | (q == NONE_ ? 0u : node_of(f, q)));
    }
    EACH(&sites, k) node_of((u32)(k >> 20), (u32)(k >> 20));
    for (u32 i = 1; i < nodes; i++) {
        const u32 f = node[i].f, p = node[i].p;
        ROW(all_ways, p, q) add(&froms, (u64)i << 32 | (q == NONE_ ? 0u : node_of(f, q)));
    }
    drop(&all_ways);
    drop(&ways_on);
    ways_on = rows(&froms, nodes, 0);
    for (u32 i = 1; i < nodes; i++) if (ways_on.from[i] == ways_on.from[i + 1u]) add(&froms, (u64)i << 32);
    drop(&ways_on);
    ways_on = rows(&froms, nodes, 0);
    Rows before = rows(&froms, nodes, 1);
    /* Steps to the end, and an order in which each node comes after all that it leads to, but for loops. */
    u32 *queue = malloc(4u * (size_t)nodes), *order = malloc(4u * (size_t)nodes), *next = malloc(4u * (size_t)nodes), *rank = malloc(4u * (size_t)nodes), n = 0, m = 0, done = 0;
    if (!queue || !order || !next || !rank) exit(2);
    for (u32 i = 0; i < nodes; i++) { node[i].far = NOWHERE; node[i].meet = NOWHERE; next[i] = before.from[i]; rank[i] = NOWHERE; }
    node[0].far = 0; queue[n++] = 0;
    for (u32 i = 0; i < n; i++) ROW(before, queue[i], b) if (node[b].far == NOWHERE) { node[b].far = node[queue[i]].far + 1u; queue[n++] = b; }
    queue[m++] = 0; rank[0] = 0;
    while (m) {
        const u32 v = queue[m - 1u];
        if (next[v] < before.from[v + 1u]) { const u32 b = before.to[next[v]++]; if (rank[b] == NOWHERE) { rank[b] = 0; queue[m++] = b; } }
        else { rank[v] = done; order[done++] = v; m--; }
    }
    /* K. Cooper, T. Harvey, K. Kennedy: A simple, fast dominance algorithm. Here from the end. */
    node[0].meet = 0;
    for (int again = 1; again; ) {
        again = 0;
        for (u32 i = done - 1u; i-- > 0; ) {
            const u32 v = order[i];
            u32 to = NOWHERE;
            ROW(ways_on, v, q) {
                if (node[q].meet == NOWHERE) continue;
                u32 a = q;
                if (to == NOWHERE) { to = q; continue; }
                while (a != to) { while (rank[a] < rank[to]) a = node[a].meet; while (rank[to] < rank[a]) to = node[to].meet; }
            }
            if (to != node[v].meet) { node[v].meet = to; again = 1; }
        }
    }
    empty(&joins);
    for (u32 b = 1; b < nodes; b++) {
        if (ways_on.from[b + 1u] - ways_on.from[b] < 2u) continue;
        ROW(ways_on, b, q) for (u32 v = q; v != node[b].meet && v != NOWHERE && v; v = node[v].meet) add(&joins, (u64)v << 32 | b);
    }
    drop(&needs_in);
    needs_in = rows(&joins, nodes, 0);
    drop(&before);
    free(queue); free(order); free(next); free(rank);
}

/* The next node of a branch that stays out: on the shortest way to the end, which passes the place where its ways meet. */
static u32 shorter(u32 b) {
    u32 to = NOWHERE;
    const u32 past = node[b].p + 2u;
    ROW(ways_on, b, q) if (to == NOWHERE || node[q].far < node[to].far || (node[q].far == node[to].far && node[q].p == past)) to = q;
    return to;
}

static u32 count_in(void) { u32 n = 0; for (u32 p = 0; p < RT_PRG; p++) n += stays[p]; return n; }
static void on_all(void *(*f)(void *)) {
    pthread_t t[256];
    next_run = 0;
    for (u32 i = 0; i < threads; i++) if (pthread_create(&t[i], 0, f, 0)) exit(2);
    for (u32 i = 0; i < threads; i++) pthread_join(t[i], 0);
}

/* For the search of a fault: the first step of the runs at which the two programs part, among those that stay. */
static void where_wrong(const RtRom *whole) {
    static RtRom changed;
    Trace t[2] = {{malloc(STEPS_ * sizeof(Step)), 0, 0}, {malloc(STEPS_ * sizeof(Step)), 0, 0}};
    changed = rom;
    for (u32 r = 0; r < runs; r++) {
        Ctx c[2];
        memset(c, 0, sizeof c);
        RtState s[2] = {run[r].from, run[r].from};
        for (size_t f = run[r].before; f < run[r].n; f++) {
            const Run one = {run[r].at, f + 1u, 0, run[r].from, 0, 0, 0, 0};
            u32 goes_on = 1;
            for (u32 k = 0; k < 2u; k++) { rom = k ? changed : *whole; const u32 played = record(&c[k], &s[k], &t[k], &one, f); if (!k) goes_on = played; }
            for (size_t i = 0, j = 0;; i++, j++) {
                while (i < t[0].n && !(t[0].step[i].kind == STEP && stays[t[0].step[i].place])) i++;
                while (j < t[1].n && !(t[1].step[j].kind == STEP && stays[t[1].step[j].place])) j++;
                if (i == t[0].n && j == t[1].n) break;
                const Step *a = &t[0].step[i], *b = &t[1].step[j];
                if (i < t[0].n && j < t[1].n && a->place == b->place && (a->ad == b->ad || (a->ad >> 8 == 1u && b->ad >> 8 == 1u))) continue;
                fprintf(stderr, "run %u, frame %zu: step %zu at %05X (%04X, stack %02X) against %zu at %05X (%04X, stack %02X)\n", r, f, i,
                        i < t[0].n ? a->place : 0, i < t[0].n ? a->ad : 0, i < t[0].n ? a->sp : 0, j, j < t[1].n ? b->place : 0, j < t[1].n ? b->ad : 0, j < t[1].n ? b->sp : 0);
                for (u32 k = 0; k < 2u; k++) {
                    const size_t at = k ? j : i;
                    for (size_t n = at > 40u ? at - 40u : 0; n < at + 2u && n < t[k].n; n++) if (t[k].step[n].kind == STEP)
                        fprintf(stderr, "  %c %05X %02X %02X %02X  %04X stack %02X%s\n", k ? 'b' : 'a', t[k].step[n].place, (k ? changed : *whole).prg[t[k].step[n].place], (k ? changed : *whole).prg[t[k].step[n].place + 1u],
                                (k ? changed : *whole).prg[t[k].step[n].place + 2u], t[k].step[n].ad, t[k].step[n].sp, stays[t[k].step[n].place] ? " stays" : "");
                }
                rom = changed;
                return;
            }
            if (!goes_on) break;
        }
    }
    rom = changed;
}

/* Changes rom. The runs have to be right with it as it is, and to have their `from`. Returns the number of places that
 * are left out. */
static u32 slice(void) {
    if (!stays) {
        learn_ops();
        stays = malloc(RT_PRG); must = malloc(RT_PRG); ran = malloc(RT_PRG); as_data = malloc(RT_PRG); ended = malloc(RT_PRG);
        kept = calloc(RUNS_, sizeof *kept); parts_of = calloc(RUNS_, 4);
        if (!stays || !must || !ran || !as_data || !ended || !kept || !parts_of) exit(2);
    }
    memset(stays, 0, RT_PRG); memset(must, 0, RT_PRG); memset(ran, 0, RT_PRG); memset(as_data, 0, RT_PRG); memset(ended, 0, RT_PRG);
    empty(&edges); empty(&sites); empty(&pairs);
    tsx = 0;
    on_all(walk);
    graph();
    /* Bytes that belong to two instructions, or that are data too, can't be changed. */
    for (u32 p = 0, end = 0, last = 0; p < RT_PRG; p++) {
        if (!ran[p]) continue;
        if (p < end) stays[p] = stays[last] = 1;
        const u32 n = op_len(rom.prg[p]);
        for (u32 i = 0; i < n && p + i < RT_PRG; i++) if (as_data[p + i]) stays[p] = 1;
        if (p + n > end) { end = p + n; last = p; }
    }
    for (u32 p = 0; p < RT_PRG; p++) if (rom.wait[p]) {
        const u32 b0 = rom.prg[p], b1 = rom.prg[p + 1u];
        const u32 from = b0 == 0x4Cu ? (p & ~0x1FFFu) | ((b1 | (u32)rom.prg[p + 2u] << 8) & 0x1FFFu) : p + 2u + (b1 ^ 0x80u) - 0x80u;
        u32 waits = rom.wait[p] != RT_POLL; /* a loop that waits for the picture chip goes on at once, if no frame ends there */
        for (u32 q = from; q <= p && p - from < 32u; q++) waits |= ended[q];
        if (waits) for (u32 q = from; q <= p && p - from < 32u; q++) if (ran[q]) must[q] = 1;
    }
    if (tsx) for (u32 p = 0; p < RT_PRG; p++) if (ran[p] && (rom.prg[p] == 0x48u || rom.prg[p] == 0x68u)) must[p] = 1;
    u32 *toward = malloc(4u * (size_t)RT_PRG);
    u8 *runs_f = calloc(NONE_ + 1u, 1), *does = calloc(NONE_ + 1u, 1); /* [routine]: is it run, and has it something that stays */
    if (!toward || !runs_f || !does) exit(2);
    for (u32 p = 0; p < RT_PRG; p++) toward[p] = NONE_;
    for (u32 i = 1; i < nodes; i++) {
        const u32 p = node[i].p, w = kind_of(p);
        if (w == O_BRANCH) {
            const u32 to = shorter(i), q = to == NOWHERE || node[i].meet == NOWHERE ? NONE_ : node[to].p;
            if (q == NONE_ || (toward[p] != NONE_ && toward[p] != q)) must[p] = 1;
            toward[p] = q;
        } else if (w == O_JSR && (ways_on.from[i + 1u] - ways_on.from[i] != 1u || node[ways_on.to[ways_on.from[i]]].p != p + 3u)) must[p] = 1;
    }
    /* Nodes by place, call sites by routine. */
    empty(&joins);
    for (u32 i = 1; i < nodes; i++) add(&joins, (u64)node[i].p << 32 | i);
    Rows here = rows(&joins, RT_PRG, 0);
    for (u32 was = NONE_;;) {
        for (int again = 1; again; ) {
            again = 0;
#define STAY(p) if (!stays[p]) { stays[p] = 1; again = 1; }
            EACH(&sites, k) if (((u32)k & NONE_) == NONE_ || stays[(u32)k & NONE_]) runs_f[(u32)(k >> 20)] = 1;
            for (u32 i = 1; i < nodes; i++) {
                const u32 p = node[i].p;
                if (must[p] && runs_f[node[i].f]) STAY(p);
                if (!stays[p]) continue;
                does[node[i].f] = 1;
                ROW(needs_in, i, b) STAY(node[b].p);
            }
            EACH(&sites, k) if (does[(u32)(k >> 20)] && ((u32)k & NONE_) != NONE_) STAY((u32)k & NONE_);
            EACH(&pairs, k) {
                const u32 a = (u32)(k >> 20), b = (u32)k & NONE_;
                if (stays[a]) STAY(b);
                if (stays[b]) STAY(a);
            }
        }
        const u32 now = count_in();
        if (now == was) break;
        was = now;
        on_all(back);
    }
    u32 out = 0;
    for (u32 p = 0; p < RT_PRG; p++) {
        if (!ran[p] || stays[p]) continue;
        const u32 w = kind_of(p);
        u32 lives = 0;
        ROW(here, p, i) lives |= runs_f[node[i].f];
        if (!lives || w == O_JMP || w == O_RTS || w == O_NOP) continue;
        if (w == O_BRANCH && toward[p] != p + 2u) rom.prg[p] = 0x80u;
        else memset(&rom.prg[p], 0xEA, op_len(rom.prg[p]));
        out++;
    }
    drop(&here);
    free(toward); free(runs_f); free(does);
    return out;
}
#endif
