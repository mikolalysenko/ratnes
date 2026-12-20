/*
 * Sound static analyser (Value-Set Analysis / Abstract Interpretation) for
 * NROM NES images under the lifted machine L (docs/optimality.md).
 *
 * Completely general: reads any NROM (.nes) image at run time, automatically
 * detects the idle loop and return-address jump-table dispatchers from code,
 * runs context-sensitive, partition-sensitive fixpoint abstract interpretation,
 * reports precision losses and side-condition violations, answers invariant
 * queries, and writes a verifiable certificate.
 */

#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include <time.h>
#include "cpu6502.h"
#include "rom.h"
#include "domain.h"
#include "abs_step.h"
#include "cert.h"

/* ---------------- Call-string context interning ---------------- */

#define MAX_CALL_DEPTH 16

/* Keys below are hashed and compared bytewise (hash_bytes, memcmp), so they must
 * have no implicit padding: padding bytes are indeterminate and differ by compiler. */
typedef struct {
    uint8_t  depth;
    uint8_t  pad0;                  /* explicit, always zero */
    uint16_t stack[MAX_CALL_DEPTH]; /* caller return PCs */
    int16_t  tags[MAX_CALL_DEPTH];  /* caller local specialization tag */
} CallCtx;

typedef struct {
    CallCtx  *items;
    uint32_t  count;
    uint32_t  cap;
    int32_t  *ht;
    uint32_t  ht_mask;
} CtxTable;

static uint64_t hash_bytes(const void *p, size_t n) {
    const uint8_t *b = (const uint8_t *)p;
    uint64_t h = 14695981039346656037ULL;
    for (size_t i = 0; i < n; i++) {
        h ^= b[i];
        h *= 1099511628211ULL;
    }
    return h;
}

static void ctx_table_init(CtxTable *t) {
    t->cap = 1024;
    t->count = 0;
    t->items = (CallCtx *)calloc(t->cap, sizeof(CallCtx));
    t->ht_mask = 4095;
    t->ht = (int32_t *)malloc((t->ht_mask + 1) * sizeof(int32_t));
    memset(t->ht, 0xFF, (t->ht_mask + 1) * sizeof(int32_t));
    /* id 0 = empty call stack */
    CallCtx empty;
    memset(&empty, 0, sizeof(empty));
    t->items[0] = empty;
    t->count = 1;
    uint64_t h = hash_bytes(&empty, sizeof(empty));
    t->ht[h & t->ht_mask] = 0;
}

static void ctx_table_rehash(CtxTable *t) {
    uint32_t new_sz = (t->ht_mask + 1) * 2;
    free(t->ht);
    t->ht_mask = new_sz - 1;
    t->ht = (int32_t *)malloc(new_sz * sizeof(int32_t));
    memset(t->ht, 0xFF, new_sz * sizeof(int32_t));
    for (uint32_t i = 0; i < t->count; i++) {
        uint32_t slot = (uint32_t)(hash_bytes(&t->items[i], sizeof(CallCtx)) & t->ht_mask);
        while (t->ht[slot] != -1) slot = (slot + 1) & t->ht_mask;
        t->ht[slot] = (int32_t)i;
    }
}

static uint32_t ctx_intern(CtxTable *t, const CallCtx *c) {
    if (t->count * 2 >= t->ht_mask) ctx_table_rehash(t);
    uint32_t slot = (uint32_t)(hash_bytes(c, sizeof(CallCtx)) & t->ht_mask);
    while (t->ht[slot] != -1) {
        uint32_t id = (uint32_t)t->ht[slot];
        if (memcmp(&t->items[id], c, sizeof(CallCtx)) == 0) return id;
        slot = (slot + 1) & t->ht_mask;
    }
    if (t->count == t->cap) {
        t->cap *= 2;
        t->items = (CallCtx *)realloc(t->items, t->cap * sizeof(CallCtx));
    }
    uint32_t id = t->count++;
    t->items[id] = *c;
    t->ht[slot] = (int32_t)id;
    return id;
}

static uint32_t ctx_push(CtxTable *t, uint32_t parent_id, uint16_t ret_pc, int16_t tag, int max_depth) {
    if (max_depth <= 0) return 0;
    CallCtx c = t->items[parent_id];
    /* Fold recursion if ret_pc already present */
    for (int i = 0; i < c.depth; i++) {
        if (c.stack[i] == ret_pc) {
            c.depth = (uint8_t)(i + 1);
            c.tags[i] = tag;
            for (int j = c.depth; j < MAX_CALL_DEPTH; j++) { c.stack[j] = 0; c.tags[j] = 0; }
            return ctx_intern(t, &c);
        }
    }
    int cap = max_depth < MAX_CALL_DEPTH ? max_depth : MAX_CALL_DEPTH;
    if (c.depth < cap) {
        c.stack[c.depth] = ret_pc;
        c.tags[c.depth] = tag;
        c.depth++;
    } else {
        /* Shift left (k-CFA tail) */
        memmove(&c.stack[0], &c.stack[1], (size_t)(cap - 1) * sizeof(uint16_t));
        memmove(&c.tags[0], &c.tags[1], (size_t)(cap - 1) * sizeof(int16_t));
        c.stack[cap - 1] = ret_pc;
        c.tags[cap - 1] = tag;
    }
    return ctx_intern(t, &c);
}

static uint32_t ctx_pop(CtxTable *t, uint32_t ctx_id, uint16_t ret_pc) {
    CallCtx c = t->items[ctx_id];
    if (c.depth > 0 && c.stack[c.depth - 1] == ret_pc) {
        c.depth--;
        c.stack[c.depth] = 0;
        c.tags[c.depth] = 0;
        return ctx_intern(t, &c);
    }
    /* Search from top in case of non-local stack pop / JumpEngine tail-return */
    for (int i = (int)c.depth - 1; i >= 0; i--) {
        if (c.stack[i] == ret_pc) {
            c.depth = (uint8_t)i;
            for (int j = c.depth; j < MAX_CALL_DEPTH; j++) { c.stack[j] = 0; c.tags[j] = 0; }
            return ctx_intern(t, &c);
        }
    }
    return ctx_id;
}

/* ---------------- Partitioning ---------------- */

#define MAX_PART_BYTES 16

typedef struct {
    int      n;
    uint16_t addrs[MAX_PART_BYTES];
    bool     live; /* true = track live partition values; false = entry-only */
} PartConfig;

typedef struct {
    uint8_t  vals[MAX_PART_BYTES];
    uint16_t valid_mask; /* bit i = 1 iff vals[i] is concrete */
} PartKey;

typedef struct {
    PartKey  *items;
    uint32_t  count;
    uint32_t  cap;
    int32_t  *ht;
    uint32_t  ht_mask;
} PartTable;

static void part_table_init(PartTable *t) {
    t->cap = 256;
    t->count = 0;
    t->items = (PartKey *)calloc(t->cap, sizeof(PartKey));
    t->ht_mask = 1023;
    t->ht = (int32_t *)malloc((t->ht_mask + 1) * sizeof(int32_t));
    memset(t->ht, 0xFF, (t->ht_mask + 1) * sizeof(int32_t));
    PartKey empty;
    memset(&empty, 0, sizeof(empty));
    t->items[0] = empty;
    t->count = 1;
    t->ht[hash_bytes(&empty, sizeof(empty)) & t->ht_mask] = 0;
}

static uint32_t part_intern(PartTable *t, const PartKey *k) {
    if (t->count * 2 >= t->ht_mask) {
        uint32_t nsz = (t->ht_mask + 1) * 2;
        free(t->ht);
        t->ht_mask = nsz - 1;
        t->ht = (int32_t *)malloc(nsz * sizeof(int32_t));
        memset(t->ht, 0xFF, nsz * sizeof(int32_t));
        for (uint32_t i = 0; i < t->count; i++) {
            uint32_t s = (uint32_t)(hash_bytes(&t->items[i], sizeof(PartKey)) & t->ht_mask);
            while (t->ht[s] != -1) s = (s + 1) & t->ht_mask;
            t->ht[s] = (int32_t)i;
        }
    }
    uint32_t s = (uint32_t)(hash_bytes(k, sizeof(PartKey)) & t->ht_mask);
    while (t->ht[s] != -1) {
        uint32_t id = (uint32_t)t->ht[s];
        if (memcmp(&t->items[id], k, sizeof(PartKey)) == 0) return id;
        s = (s + 1) & t->ht_mask;
    }
    if (t->count == t->cap) {
        t->cap *= 2;
        t->items = (PartKey *)realloc(t->items, t->cap * sizeof(PartKey));
    }
    uint32_t id = t->count++;
    t->items[id] = *k;
    t->ht[s] = (int32_t)id;
    return id;
}

/* ---------------- Node table & arena ---------------- */

typedef struct {
    uint16_t pc;
    uint16_t is_idle;    /* 1 = idle-loop step boundary, 0 = body CFG node */
    uint32_t ctx_id;
    uint32_t part_id;
    int16_t  spec_x;     /* -1 = unspecialized, 0..255 = concrete X */
    int16_t  spec_local; /* -1 = unspecialized, 0..255 = concrete local ZP tag */
} NodeKey;

/* Tracks how many spec_x variants exist for a base (pc, ctx_id, part_id, spec_local). */
typedef struct {
    uint16_t pc;
    uint16_t pad0;       /* explicit, always zero: see the note on keys above */
    uint32_t ctx_id;
    uint32_t part_id;
    int16_t  spec_local;
    uint16_t pad1;       /* explicit, always zero */
} BaseKey;

_Static_assert(sizeof(CallCtx) == 2 + 4 * MAX_CALL_DEPTH, "CallCtx has implicit padding");
_Static_assert(sizeof(PartKey) == MAX_PART_BYTES + 2, "PartKey has implicit padding");
_Static_assert(sizeof(NodeKey) == 16, "NodeKey has implicit padding");
_Static_assert(sizeof(BaseKey) == 16, "BaseKey has implicit padding");

typedef struct {
    BaseKey  key;
    uint16_t count;
    bool     collapsed;
    uint32_t first_nodes[64]; /* node IDs created before collapse */
} SpecEntry;

typedef struct {
    NodeKey   key;
    AbsState *state;
    bool      in_queue;
    bool      in_idle_queue;
    uint32_t  visit_count;
} Node;

#define CHUNK_NODES 64

typedef struct {
    AbsState **chunks;
    uint32_t   n_chunks;
    uint32_t   cap_chunks;
    uint32_t   total_alloc;
} StateArena;

static void arena_init(StateArena *a) {
    a->chunks = NULL;
    a->n_chunks = 0;
    a->cap_chunks = 0;
    a->total_alloc = 0;
}

static AbsState *arena_alloc(StateArena *a) {
    uint32_t ci = a->total_alloc / CHUNK_NODES;
    uint32_t off = a->total_alloc % CHUNK_NODES;
    if (ci >= a->n_chunks) {
        if (a->n_chunks == a->cap_chunks) {
            a->cap_chunks = a->cap_chunks ? a->cap_chunks * 2 : 64;
            a->chunks = (AbsState **)realloc(a->chunks, a->cap_chunks * sizeof(AbsState *));
        }
        a->chunks[a->n_chunks] = (AbsState *)malloc(CHUNK_NODES * sizeof(AbsState));
        a->n_chunks++;
    }
    a->total_alloc++;
    AbsState *st = &a->chunks[ci][off];
    abs_init_bot(st);
    return st;
}

/* ---------------- Precision-loss diagnostics log ---------------- */

#define MAX_DIAG_EVENTS 256

typedef enum {
    EV_ILLEGAL_OP = 1,
    EV_OUT_OF_ROM,
    EV_SIDE_COND,
    EV_STACK_CORRUPT,
    EV_UNBOUNDED_WRITE,
    EV_UNBOUNDED_RTS,
    EV_INDIRECT_JMP,
    EV_JE_WIDE_INDEX,
    EV_NODE_LIMIT
} EventKind;

typedef struct {
    EventKind kind;
    uint16_t  pc;
    uint32_t  ctx_id;
    uint32_t  part_id;
    char      detail[128];
} DiagEvent;

/* ---------------- Main Analyser State ---------------- */

typedef struct {
    uint16_t jsr_pc;
    uint16_t win_lo;
    uint16_t addr;    /* RAM address (0..2047), or 0xFFFF for reg Y */
    uint8_t  max_val;
    bool     keep_y_alias; /* preserve Y/rom_idx RAM alias identity across internal merges */
} LocalSpecRule;

typedef struct {
    NromRom    rom;
    bool       is_je[32768];
    JumpEngineInfo je_info[32768];
    LocalSpecRule local_rules[64];
    int        n_local_rules;
    bool       is_leader[32768];

    CtxTable   ctxs;
    PartTable  parts;
    PartConfig part_cfg;
    int        max_call_depth;
    int        max_spec_x;
    uint32_t   max_nodes;
    uint16_t   inspect_pc;
    uint16_t   inspect_ram[16];
    int        n_inspect_ram;
    int32_t    watch_ram;
    const char *init_ram_path;
    uint8_t    seed_ram[2048];
    uint32_t   seed_node_id;
    uint16_t   init_idle_pc;
    const char *cert_out_path;
    int        n_scope;
    CertScopeClause scope[CERT_MAX_SCOPE];
    bool       query_writes_mask[2048];
    bool       has_query_writes;
    bool       query_reads_mask[2048];
    bool       has_query_reads;
    uint16_t   query_cond_addrs[16];
    int        n_query_cond;
    bool       query_oracle;
    bool       dump_ram_mask[2048];
    bool       has_dump_ram;
    bool       stop_on_error;
    bool       verbose;

    StateArena arena;
    Node      *nodes;
    uint32_t   n_nodes;
    uint32_t   cap_nodes;
    int32_t   *node_ht;
    uint32_t   node_ht_mask;

    SpecEntry *specs;
    uint32_t   n_specs;
    uint32_t   cap_specs;
    int32_t   *spec_ht;
    uint32_t   spec_ht_mask;

    /* Body worklist: binary min-heap ordered by (-call_depth, pc) so deepest callees
     * converge before callers AND loops/diamonds converge before their exit blocks! */
    uint32_t  *q_heap;
    uint32_t   qh_len;
    uint32_t   qh_cap;
    uint32_t  *q_idle;
    uint32_t   qi_head, qi_tail, qi_cap;

    bool       idle_found;
    uint16_t   idle_pc;
    uint32_t   reset_node_id;

    /* Jump-table stats */
    uint16_t   je_call_sites[64];
    int        je_call_max_a[64];
    Val        je_call_a_set[64];
    int        n_je_sites;

    /* Per-PC execution & write/read/oracle tracking for queries */
    bool       pc_visited[32768];
    bool       pc_oracle[32768];
    uint16_t   pc_oracle_addr[32768];

    /* Diagnostics */
    DiagEvent  events[MAX_DIAG_EVENTS];
    int        n_events;
    bool       aborted;
    uint64_t   total_instr_steps;
    uint64_t   total_block_pops;
    uint32_t   outer_iters;
} Analyser;

static void record_event(Analyser *an, EventKind kind, uint16_t pc,
                         uint32_t ctx_id, uint32_t part_id, const char *detail) {
    /* Deduplicate by (kind, pc) */
    for (int i = 0; i < an->n_events; i++) {
        if (an->events[i].kind == kind && an->events[i].pc == pc) return;
    }
    if (an->n_events < MAX_DIAG_EVENTS) {
        DiagEvent *e = &an->events[an->n_events++];
        e->kind = kind;
        e->pc = pc;
        e->ctx_id = ctx_id;
        e->part_id = part_id;
        snprintf(e->detail, sizeof(e->detail), "%s", detail ? detail : "");
    }
    if (an->verbose) {
        fprintf(stderr, "  [DIAG kind=%d pc=$%04X ctx=%u part=%u] %s\n",
                kind, pc, ctx_id, part_id, detail ? detail : "");
    }
}

static void record_je_site(Analyser *an, uint16_t pc, Val av) {
    for (int i = 0; i < an->n_je_sites; i++) {
        if (an->je_call_sites[i] == pc) {
            an->je_call_a_set[i] = val_join(an->je_call_a_set[i], av);
            int mx = val_max(an->je_call_a_set[i]);
            if (mx > an->je_call_max_a[i]) an->je_call_max_a[i] = mx;
            return;
        }
    }
    if (an->n_je_sites < 64) {
        int i = an->n_je_sites++;
        an->je_call_sites[i] = pc;
        an->je_call_a_set[i] = av;
        an->je_call_max_a[i] = val_max(av);
    }
}

static void analyser_init(Analyser *an) {
    memset(an, 0, sizeof(*an));
    ctx_table_init(&an->ctxs);
    part_table_init(&an->parts);
    arena_init(&an->arena);
    an->max_call_depth = 12;
    an->max_spec_x = 16;
    an->max_nodes = 16384;
    an->watch_ram = -1;

    an->cap_nodes = 4096;
    an->nodes = (Node *)calloc(an->cap_nodes, sizeof(Node));
    an->node_ht_mask = 16383;
    an->node_ht = (int32_t *)malloc((an->node_ht_mask + 1) * sizeof(int32_t));
    memset(an->node_ht, 0xFF, (an->node_ht_mask + 1) * sizeof(int32_t));

    an->cap_specs = 4096;
    an->specs = (SpecEntry *)calloc(an->cap_specs, sizeof(SpecEntry));
    an->spec_ht_mask = 16383;
    an->spec_ht = (int32_t *)malloc((an->spec_ht_mask + 1) * sizeof(int32_t));
    memset(an->spec_ht, 0xFF, (an->spec_ht_mask + 1) * sizeof(int32_t));

    an->qh_cap = 4096;
    an->qh_len = 0;
    an->q_heap = (uint32_t *)malloc(an->qh_cap * sizeof(uint32_t));
    an->qi_cap = 1024;
    an->q_idle = (uint32_t *)malloc(an->qi_cap * sizeof(uint32_t));
}

static inline uint64_t node_prio(const Analyser *an, uint32_t id) {
    const Node *nd = &an->nodes[id];
    uint32_t d = an->ctxs.items[nd->key.ctx_id].depth;
    if (d > MAX_CALL_DEPTH) d = MAX_CALL_DEPTH;
    /* Lower key pops first: deeper call depth first, then lower PC, then node id */
    return ((uint64_t)(MAX_CALL_DEPTH - d) << 48) | ((uint64_t)nd->key.pc << 32) | (uint64_t)id;
}

static void q_body_push(Analyser *an, uint32_t id) {
    if (an->nodes[id].in_queue) return;
    if (an->qh_len == an->qh_cap) {
        an->qh_cap *= 2u;
        an->q_heap = (uint32_t *)realloc(an->q_heap, an->qh_cap * sizeof(uint32_t));
    }
    uint32_t i = an->qh_len++;
    uint64_t pi = node_prio(an, id);
    while (i > 0) {
        uint32_t p = (i - 1u) >> 1;
        if (node_prio(an, an->q_heap[p]) <= pi) break;
        an->q_heap[i] = an->q_heap[p];
        i = p;
    }
    an->q_heap[i] = id;
    an->nodes[id].in_queue = true;
}

static bool q_body_pop(Analyser *an, uint32_t *id_out) {
    if (an->qh_len == 0) return false;
    uint32_t top = an->q_heap[0];
    an->nodes[top].in_queue = false;
    *id_out = top;
    uint32_t last = an->q_heap[--an->qh_len];
    if (an->qh_len > 0) {
        uint64_t pl = node_prio(an, last);
        uint32_t i = 0;
        for (;;) {
            uint32_t l = (i << 1) + 1u;
            if (l >= an->qh_len) break;
            uint32_t best = l;
            uint64_t pb = node_prio(an, an->q_heap[l]);
            uint32_t r = l + 1u;
            if (r < an->qh_len) {
                uint64_t pr = node_prio(an, an->q_heap[r]);
                if (pr < pb) { best = r; pb = pr; }
            }
            if (pl <= pb) break;
            an->q_heap[i] = an->q_heap[best];
            i = best;
        }
        an->q_heap[i] = last;
    }
    return true;
}

static void q_idle_push(Analyser *an, uint32_t id) {
    if (an->nodes[id].in_idle_queue) return;
    uint32_t next_tail = (an->qi_tail + 1) % an->qi_cap;
    if (next_tail == an->qi_head) {
        uint32_t ncap = an->qi_cap * 2;
        uint32_t *nq = (uint32_t *)malloc(ncap * sizeof(uint32_t));
        uint32_t k = 0;
        for (uint32_t i = an->qi_head; i != an->qi_tail; i = (i + 1) % an->qi_cap)
            nq[k++] = an->q_idle[i];
        free(an->q_idle);
        an->q_idle = nq;
        an->qi_head = 0;
        an->qi_tail = k;
        an->qi_cap = ncap;
        next_tail = (an->qi_tail + 1) % an->qi_cap;
    }
    an->q_idle[an->qi_tail] = id;
    an->qi_tail = next_tail;
    an->nodes[id].in_idle_queue = true;
}

static bool q_idle_pop(Analyser *an, uint32_t *id_out) {
    if (an->qi_head == an->qi_tail) return false;
    uint32_t id = an->q_idle[an->qi_head];
    an->qi_head = (an->qi_head + 1) % an->qi_cap;
    an->nodes[id].in_idle_queue = false;
    *id_out = id;
    return true;
}

static uint32_t get_or_create_node(Analyser *an, NodeKey key, bool *created_out) {
    if (created_out) *created_out = false;
    if (an->n_nodes * 2 >= an->node_ht_mask) {
        uint32_t nsz = (an->node_ht_mask + 1) * 2;
        free(an->node_ht);
        an->node_ht_mask = nsz - 1;
        an->node_ht = (int32_t *)malloc(nsz * sizeof(int32_t));
        memset(an->node_ht, 0xFF, nsz * sizeof(int32_t));
        for (uint32_t i = 0; i < an->n_nodes; i++) {
            uint32_t s = (uint32_t)(hash_bytes(&an->nodes[i].key, sizeof(NodeKey)) & an->node_ht_mask);
            while (an->node_ht[s] != -1) s = (s + 1) & an->node_ht_mask;
            an->node_ht[s] = (int32_t)i;
        }
    }
    uint32_t s = (uint32_t)(hash_bytes(&key, sizeof(NodeKey)) & an->node_ht_mask);
    while (an->node_ht[s] != -1) {
        uint32_t id = (uint32_t)an->node_ht[s];
        if (memcmp(&an->nodes[id].key, &key, sizeof(NodeKey)) == 0) return id;
        s = (s + 1) & an->node_ht_mask;
    }
    if (an->n_nodes >= an->max_nodes) {
        record_event(an, EV_NODE_LIMIT, key.pc, key.ctx_id, key.part_id, "exceeded max_nodes");
        an->aborted = true;
        return UINT32_MAX;
    }
    if (an->n_nodes == an->cap_nodes) {
        an->cap_nodes *= 2;
        an->nodes = (Node *)realloc(an->nodes, an->cap_nodes * sizeof(Node));
    }
    uint32_t id = an->n_nodes++;
    an->nodes[id].key = key;
    an->nodes[id].state = arena_alloc(&an->arena);
    an->nodes[id].in_queue = false;
    an->nodes[id].in_idle_queue = false;
    an->nodes[id].visit_count = 0;
    an->node_ht[s] = (int32_t)id;
    if (key.pc >= 0x8000u && !key.is_idle) an->is_leader[key.pc - 0x8000u] = true;
    if (created_out) *created_out = true;
    return id;
}

static SpecEntry *get_spec_entry(Analyser *an, BaseKey bk) {
    if (an->n_specs * 2 >= an->spec_ht_mask) {
        uint32_t nsz = (an->spec_ht_mask + 1) * 2;
        free(an->spec_ht);
        an->spec_ht_mask = nsz - 1;
        an->spec_ht = (int32_t *)malloc(nsz * sizeof(int32_t));
        memset(an->spec_ht, 0xFF, nsz * sizeof(int32_t));
        for (uint32_t i = 0; i < an->n_specs; i++) {
            uint32_t s = (uint32_t)(hash_bytes(&an->specs[i].key, sizeof(BaseKey)) & an->spec_ht_mask);
            while (an->spec_ht[s] != -1) s = (s + 1) & an->spec_ht_mask;
            an->spec_ht[s] = (int32_t)i;
        }
    }
    uint32_t s = (uint32_t)(hash_bytes(&bk, sizeof(BaseKey)) & an->spec_ht_mask);
    while (an->spec_ht[s] != -1) {
        uint32_t id = (uint32_t)an->spec_ht[s];
        if (memcmp(&an->specs[id].key, &bk, sizeof(BaseKey)) == 0) return &an->specs[id];
        s = (s + 1) & an->spec_ht_mask;
    }
    if (an->n_specs == an->cap_specs) {
        an->cap_specs *= 2;
        an->specs = (SpecEntry *)realloc(an->specs, an->cap_specs * sizeof(SpecEntry));
    }
    uint32_t id = an->n_specs++;
    memset(&an->specs[id], 0, sizeof(SpecEntry));
    an->specs[id].key = bk;
    an->spec_ht[s] = (int32_t)id;
    return &an->specs[id];
}

static int32_t find_node(const Analyser *an, NodeKey key) {
    uint32_t s = (uint32_t)(hash_bytes(&key, sizeof(NodeKey)) & an->node_ht_mask);
    while (an->node_ht[s] != -1) {
        uint32_t id = (uint32_t)an->node_ht[s];
        if (memcmp(&an->nodes[id].key, &key, sizeof(NodeKey)) == 0) return (int32_t)id;
        s = (s + 1) & an->node_ht_mask;
    }
    return -1;
}

static int16_t compute_local_spec(const Analyser *an, uint16_t pc, const AbsState *st) {
    int best = -1;
    uint32_t best_span = UINT32_MAX;
    for (int ri = 0; ri < an->n_local_rules; ri++) {
        if (pc >= an->local_rules[ri].win_lo && pc <= an->local_rules[ri].jsr_pc) {
            uint32_t span = (uint32_t)(an->local_rules[ri].jsr_pc - an->local_rules[ri].win_lo);
            if (span < best_span) {
                best_span = span;
                best = ri;
            }
        }
    }
    if (best >= 0) {
        const LocalSpecRule *r = &an->local_rules[best];
        Val v = (r->addr == 0xFFFFu) ? st->y : st->ram[r->addr];
        uint8_t zv;
        if (r->keep_y_alias) {
            int bv = (val_is_const(v, &zv) && zv <= r->max_val) ? (int)zv : ((int)r->max_val + 1);
            int16_t ya = (st->prov.rom_idx_ram != -1) ? st->prov.rom_idx_ram : st->prov.reg_alias[REG_Y];
            int ytag = (ya != -1) ? (1 + (ya & 3)) : 0;
            return (int16_t)(bv * 5 + ytag);
        }
        if (val_is_const(v, &zv) && zv <= r->max_val) {
            return (int16_t)zv;
        }
    }
    return -1;
}

static void join_into_node(Analyser *an, uint16_t pc, uint32_t ctx_id,
                           uint32_t part_id, const AbsState *st, bool is_idle_target) {
    if (an->aborted || abs_is_bot(st)) return;
    if (pc < 0x8000u) {
        record_event(an, EV_OUT_OF_ROM, pc, ctx_id, part_id, "target PC < $8000");
        return;
    }

    int16_t sloc = is_idle_target ? -1 : compute_local_spec(an, pc, st);
    /* JumpEngine pre-dispatch separation: do not merge a branch carrying a concrete
     * dispatch index (e.g. `LDA #0; CPY #$15; BCC dispatch`) with a sibling path
     * carrying other indices right before `JSR JumpEngine` splits on A. */
    if (!is_idle_target && pc >= 0x8000u && nrom_read(&an->rom, pc) == 0x20u) {
        uint16_t tgt = (uint16_t)(nrom_read(&an->rom, (uint16_t)(pc + 1u)) |
                                  ((uint16_t)nrom_read(&an->rom, (uint16_t)(pc + 2u)) << 8));
        uint8_t ac;
        if (tgt >= 0x8000u && an->is_je[tgt - 0x8000u] &&
            val_is_const(st->a, &ac) && ac < 64u) {
            sloc = (int16_t)((sloc < 0) ? (300 + (int)ac)
                                        : (400 + ((sloc < 450 ? sloc : 450) * 64) + (int)ac));
        }
    }

    /* Return-flag correlation: if landing at a conditional branch (or an RTS whose
     * caller's return PC is a conditional branch), keep concrete C/Z/N paths separate
     * so flag-correlated return values (e.g. C=1,Y=0..13 vs C=0,Y=FF) do not merge
     * before the branch tests the flag! */
    if (!is_idle_target && pc >= 0x8000u) {
        uint8_t op = nrom_read(&an->rom, pc);
        uint8_t test_op = op;
        if (op == 0x60u) {
            const CallCtx *cc = &an->ctxs.items[ctx_id];
            if (cc->depth > 0) {
                uint16_t rpc = cc->stack[cc->depth - 1];
                if (rpc >= 0x8000u) test_op = nrom_read(&an->rom, rpc);
            }
        }
        uint8_t fl = 0;
        if (test_op == 0x90u || test_op == 0xB0u) fl = FLAG_C;
        else if (test_op == 0xD0u || test_op == 0xF0u) fl = FLAG_Z;
        else if (test_op == 0x10u || test_op == 0x30u) fl = FLAG_N;
        if (fl) {
            bool c0 = (st->p_can0 & fl) != 0;
            bool c1 = (st->p_can1 & fl) != 0;
            if (c0 && !c1)      sloc = (int16_t)(sloc >= 0 ? sloc + 1000 : 200);
            else if (c1 && !c0) sloc = (int16_t)(sloc >= 0 ? sloc + 2000 : 201);
        }
    }

    int16_t sx = -1;
    if (!is_idle_target && an->max_spec_x > 0) {
        BaseKey bk = { .pc = pc, .ctx_id = ctx_id, .part_id = part_id, .spec_local = sloc };
        SpecEntry *se = get_spec_entry(an, bk);
        uint8_t xc;
        if (!se->collapsed && val_is_const(st->x, &xc)) {
            NodeKey test_k = { pc, 0, ctx_id, part_id, (int16_t)xc, sloc };
            int32_t existing = find_node(an, test_k);
            if (existing != -1) {
                sx = (int16_t)xc;
            } else if ((int)se->count < an->max_spec_x && se->count < 64) {
                sx = (int16_t)xc;
                bool created = false;
                uint32_t nid = get_or_create_node(an, test_k, &created);
                if (nid == UINT32_MAX) return;
                if (created) se->first_nodes[se->count++] = nid;
                if (abs_join(an->nodes[nid].state, st)) q_body_push(an, nid);
                return;
            } else {
                /* Overflowed spec_x budget: collapse all existing spec nodes to sx=-1 */
                se->collapsed = true;
                NodeKey ck = { pc, 0, ctx_id, part_id, -1, sloc };
                uint32_t cid = get_or_create_node(an, ck, NULL);
                if (cid == UINT32_MAX) return;
                bool ch = false;
                for (uint16_t i = 0; i < se->count; i++) {
                    ch |= abs_join(an->nodes[cid].state, an->nodes[se->first_nodes[i]].state);
                }
                ch |= abs_join(an->nodes[cid].state, st);
                if (ch) q_body_push(an, cid);
                return;
            }
        } else if (!se->collapsed) {
            /* Non-constant X arrived at a previously specialized point: collapse cleanly */
            se->collapsed = true;
            NodeKey ck = { pc, 0, ctx_id, part_id, -1, sloc };
            uint32_t cid = get_or_create_node(an, ck, NULL);
            if (cid == UINT32_MAX) return;
            bool ch = false;
            for (uint16_t i = 0; i < se->count; i++) {
                ch |= abs_join(an->nodes[cid].state, an->nodes[se->first_nodes[i]].state);
            }
            ch |= abs_join(an->nodes[cid].state, st);
            if (ch) q_body_push(an, cid);
            return;
        }
    }

    NodeKey k = { pc, is_idle_target ? 1u : 0u, ctx_id, part_id, sx, sloc };
    uint32_t id = get_or_create_node(an, k, NULL);
    if (id == UINT32_MAX) return;
    if (abs_join(an->nodes[id].state, st)) {
        if (is_idle_target) q_idle_push(an, id);
        else                q_body_push(an, id);
    }
}

/* Recursively split state over configured partition RAM bytes and join into target */
static void split_and_join_rec(Analyser *an, uint16_t pc, uint32_t ctx_id,
                               AbsState *st, int idx, PartKey *pk,
                               bool is_idle_target) {
    if (an->aborted) return;
    if (idx == an->part_cfg.n) {
        uint32_t pid = part_intern(&an->parts, pk);
        join_into_node(an, pc, ctx_id, pid, st, is_idle_target);
        return;
    }
    uint16_t addr = an->part_cfg.addrs[idx];
    Val v = st->ram[addr];
    int cnt = val_count(v);
    if (cnt == 0) return;
    if (cnt > 32) {
        /* Too wide to split completely; keep unsplit (valid_mask bit = 0) */
        pk->vals[idx] = 0;
        pk->valid_mask &= (uint16_t)~(1u << idx);
        split_and_join_rec(an, pc, ctx_id, st, idx + 1, pk, is_idle_target);
        return;
    }
    pk->valid_mask |= (uint16_t)(1u << idx);
    Val saved = v;
    for (int w = 0; w < 4; w++) {
        uint64_t m = saved.w[w];
        while (m) {
            int b = __builtin_ctzll(m); m &= m - 1;
            uint8_t val = (uint8_t)((w << 6) | b);
            pk->vals[idx] = val;
            st->ram[addr] = val_const(val);
            /* Also refine any register aliased to this partition byte */
            Val saved_r[3];
            bool ref_r[3] = {false, false, false};
            for (int r = 0; r < 3; r++) {
                if (st->prov.reg_alias[r] == (int16_t)addr) {
                    Val *rp = abs_reg_ptr(st, r);
                    saved_r[r] = *rp;
                    *rp = val_meet(*rp, val_rotl(st->ram[addr], st->prov.reg_alias_off[r]));
                    ref_r[r] = true;
                }
            }
            if (!abs_is_bot(st)) {
                split_and_join_rec(an, pc, ctx_id, st, idx + 1, pk, is_idle_target);
            }
            for (int r = 0; r < 3; r++) {
                if (ref_r[r]) *abs_reg_ptr(st, r) = saved_r[r];
            }
        }
    }
    st->ram[addr] = saved;
}

static void route_state(Analyser *an, uint16_t pc, uint32_t ctx_id,
                        uint32_t cur_part_id, const AbsState *st, bool force_split,
                        bool is_idle_target) {
    if (an->aborted || abs_is_bot(st)) return;
    if (an->part_cfg.n > 0 && (force_split || (an->part_cfg.live && !st->in_reset))) {
        AbsState tmp = *st;
        PartKey pk;
        memset(&pk, 0, sizeof(pk));
        split_and_join_rec(an, pc, ctx_id, &tmp, 0, &pk, is_idle_target);
    } else {
        join_into_node(an, pc, ctx_id, cur_part_id, st, is_idle_target);
    }
}

/* Pre-scan ROM for JumpEngine patterns (completely generic, no hard-coded addresses) */
static void scan_jump_engines(Analyser *an) {
    int found = 0;
    for (uint32_t off = 0; off < 32768u; off++) {
        uint16_t addr = (uint16_t)(0x8000u + off);
        JumpEngineInfo info;
        if (nrom_is_jump_engine(&an->rom, addr, &info)) {
            an->is_je[off] = true;
            an->je_info[off] = info;
            found++;
            if (an->verbose) {
                fprintf(stderr, "Detected JumpEngine at $%04X (jmp_pc=$%04X ret_zp=$%02X dst_zp=$%02X len=%u)\n",
                        info.entry, info.jmp_pc, info.ret_zp, info.dst_zp, info.instr_count);
            }
        }
    }
    /* Also detect local ZP offset pattern `ADC zp; JSR JumpEngine` to keep
     * correlated offset/base values separate across branches feeding JumpEngine. */
    for (uint32_t off = 2; off + 3 <= 32768u; off++) {
        if (an->rom.prg[off] == 0x20u) {
            uint16_t tgt = (uint16_t)(an->rom.prg[off + 1] | ((uint16_t)an->rom.prg[off + 2] << 8));
            if (tgt >= 0x8000u && an->is_je[tgt - 0x8000u]) {
                if (an->rom.prg[off - 2] == 0x65u && an->n_local_rules < 64) {
                    LocalSpecRule *r = &an->local_rules[an->n_local_rules++];
                    r->jsr_pc = (uint16_t)(0x8000u + off);
                    /* Scan back up to 256 bytes, stopping after a preceding RTS (0x60) if >= 32 bytes back */
                    uint32_t lo_off = (off >= 256u) ? (off - 256u) : 0u;
                    for (uint32_t k = off; k > lo_off; k--) {
                        if (off - k >= 48u && an->rom.prg[k] == 0x60u) {
                            /* Check if this RTS ends the previous function (not an early return) */
                            if (k > 0 && an->rom.prg[k - 1] != 0xD0u) { lo_off = k + 1u; break; }
                        }
                    }
                    r->win_lo = (uint16_t)(0x8000u + lo_off);
                    r->addr = an->rom.prg[off - 1];
                    r->max_val = 64u;
                    r->keep_y_alias = true;
                    if (an->verbose) {
                        fprintf(stderr, "Detected JumpEngine ADC-zp correlation at $%04X (zp=$%02X)\n",
                                r->jsr_pc, r->addr);
                    }
                }
            }
        }
    }
    /* Detect small counted zero-page loops `DEC zp; BPL/BNE back_target` */
    for (uint32_t off = 0; off + 4 <= 32768u; off++) {
        if (an->rom.prg[off] == 0xC6u &&
            (an->rom.prg[off + 2] == 0x10u || an->rom.prg[off + 2] == 0xD0u) &&
            an->rom.prg[off + 3] >= 0x80u && an->n_local_rules < 64) {
            uint16_t pc = (uint16_t)(0x8000u + off);
            uint16_t tgt = (uint16_t)(pc + 4u + (int8_t)an->rom.prg[off + 3]);
            if (tgt >= 0x8000u && tgt < pc) {
                LocalSpecRule *r = &an->local_rules[an->n_local_rules++];
                r->win_lo = tgt;
                r->jsr_pc = (uint16_t)(pc + 4u);
                r->addr = an->rom.prg[off + 1];
                r->max_val = 15u;
                if (an->verbose) {
                    fprintf(stderr, "Detected DEC-zp loop [$%04X..$%04X] (zp=$%02X)\n",
                            r->win_lo, r->jsr_pc, r->addr);
                }
            }
        }
    }
    /* Detect small counted Y loops `INY; CPY #k; BCC/BNE back_target` (k <= 32) */
    for (uint32_t off = 0; off + 5 <= 32768u; off++) {
        if (an->rom.prg[off] == 0xC8u && an->rom.prg[off + 1] == 0xC0u &&
            an->rom.prg[off + 2] <= 32u &&
            (an->rom.prg[off + 3] == 0x90u || an->rom.prg[off + 3] == 0xD0u) &&
            an->rom.prg[off + 4] >= 0x80u && an->n_local_rules < 64) {
            uint16_t pc = (uint16_t)(0x8000u + off);
            uint16_t tgt = (uint16_t)(pc + 5u + (int8_t)an->rom.prg[off + 4]);
            if (tgt >= 0x8000u && tgt < pc) {
                LocalSpecRule *r = &an->local_rules[an->n_local_rules++];
                r->win_lo = tgt;
                r->jsr_pc = (uint16_t)(pc + 5u);
                r->addr = 0xFFFFu; /* specialize on Y */
                r->max_val = an->rom.prg[off + 2];
                if (an->verbose) {
                    fprintf(stderr, "Detected INY-CPY loop [$%04X..$%04X] (Y <= %u)\n",
                            r->win_lo, r->jsr_pc, r->max_val);
                }
            }
        }
    }
    /* Detect ROM string copy loops `INX; INY; BNE back_target` (specialize on Y <= 64) */
    for (uint32_t off = 0; off + 4 <= 32768u; off++) {
        if (an->rom.prg[off] == 0xE8u && an->rom.prg[off + 1] == 0xC8u &&
            an->rom.prg[off + 2] == 0xD0u && an->rom.prg[off + 3] >= 0x80u &&
            an->n_local_rules < 64) {
            uint16_t pc = (uint16_t)(0x8000u + off);
            uint16_t tgt = (uint16_t)(pc + 4u + (int8_t)an->rom.prg[off + 3]);
            if (tgt >= 0x8000u && tgt < pc) {
                LocalSpecRule *r = &an->local_rules[an->n_local_rules++];
                r->win_lo = tgt;
                r->jsr_pc = (uint16_t)(pc + 4u);
                r->addr = 0xFFFFu; /* specialize on Y */
                r->max_val = 64u;
                if (an->verbose) {
                    fprintf(stderr, "Detected INX-INY-BNE loop [$%04X..$%04X] (Y <= 64)\n",
                            r->win_lo, r->jsr_pc);
                }
            }
        }
    }
    /* Detect small counted absolute-RAM countdown loops `DEC $abs; (BPL|BNE) back_target` */
    for (uint32_t off = 0; off + 5 <= 32768u; off++) {
        if (an->rom.prg[off] == 0xCEu &&
            (an->rom.prg[off + 3] == 0x10u || an->rom.prg[off + 3] == 0xD0u) &&
            an->rom.prg[off + 4] >= 0x80u && an->n_local_rules < 64) {
            uint16_t addr = (uint16_t)(an->rom.prg[off + 1] | ((uint16_t)an->rom.prg[off + 2] << 8));
            uint16_t pc = (uint16_t)(0x8000u + off);
            uint16_t tgt = (uint16_t)(pc + 5u + (int8_t)an->rom.prg[off + 4]);
            if (addr < 0x0800u && tgt >= 0x8000u && tgt < pc) {
                LocalSpecRule *r = &an->local_rules[an->n_local_rules++];
                r->win_lo = tgt;
                r->jsr_pc = (uint16_t)(pc + 5u);
                r->addr = addr;
                r->max_val = 15u;
                if (an->verbose) {
                    fprintf(stderr, "Detected DEC-abs loop [$%04X..$%04X] ($%04X <= 15)\n",
                            r->win_lo, r->jsr_pc, r->addr);
                }
            }
        }
    }
    /* Detect small counted absolute-RAM loops `LDA $abs; (BNE|BPL) back_target` */
    for (uint32_t off = 0; off + 5 <= 32768u; off++) {
        if (an->rom.prg[off] == 0xADu &&
            (an->rom.prg[off + 3] == 0xD0u || an->rom.prg[off + 3] == 0x10u) &&
            an->rom.prg[off + 4] >= 0x80u && an->n_local_rules < 64) {
            uint16_t addr = (uint16_t)(an->rom.prg[off + 1] | ((uint16_t)an->rom.prg[off + 2] << 8));
            uint16_t pc = (uint16_t)(0x8000u + off);
            uint16_t tgt = (uint16_t)(pc + 5u + (int8_t)an->rom.prg[off + 4]);
            if (addr < 0x0800u && tgt >= 0x8000u && tgt < pc) {
                LocalSpecRule *r = &an->local_rules[an->n_local_rules++];
                r->win_lo = tgt;
                r->jsr_pc = (uint16_t)(pc + 5u);
                r->addr = addr;
                r->max_val = 15u;
                if (an->verbose) {
                    fprintf(stderr, "Detected LDA-abs loop [$%04X..$%04X] ($%04X <= 15)\n",
                            r->win_lo, r->jsr_pc, r->addr);
                }
            }
        }
    }
    /* Detect bounded flag-guarded retry loops `INC $abs; JMP back_target` */
    for (uint32_t off = 0; off + 6 <= 32768u; off++) {
        if (an->rom.prg[off] == 0xEEu && an->rom.prg[off + 3] == 0x4Cu &&
            an->n_local_rules < 64) {
            uint16_t addr = (uint16_t)(an->rom.prg[off + 1] | ((uint16_t)an->rom.prg[off + 2] << 8));
            uint16_t tgt  = (uint16_t)(an->rom.prg[off + 4] | ((uint16_t)an->rom.prg[off + 5] << 8));
            uint16_t pc   = (uint16_t)(0x8000u + off);
            if (addr < 0x0800u && tgt >= 0x8000u && tgt < pc && (pc - tgt) < 512u) {
                LocalSpecRule *r = &an->local_rules[an->n_local_rules++];
                r->win_lo = tgt;
                r->jsr_pc = (uint16_t)(pc + 6u);
                r->addr = addr;
                r->max_val = 4u;
                if (an->verbose) {
                    fprintf(stderr, "Detected INC-abs-JMP loop [$%04X..$%04X] ($%04X <= 4)\n",
                            r->win_lo, r->jsr_pc, r->addr);
                }
            }
        }
    }
    /* Detect counted X loops that spill X to ZP at loop header:
     *   target: STX zp (86 zp) ... (DEX|INX) [CPX #k] (BPL|BNE|BCC) target */
    for (uint32_t off = 0; off + 4 <= 32768u; off++) {
        uint8_t op = an->rom.prg[off];
        if (op != 0xCAu && op != 0xE8u) continue; /* DEX or INX */
        uint32_t br_off = 0;
        uint8_t maxv = 15u;
        if ((an->rom.prg[off + 1] == 0x10u || an->rom.prg[off + 1] == 0xD0u) &&
            an->rom.prg[off + 2] >= 0x80u) {
            br_off = off + 1;
        } else if (off + 5 <= 32768u && an->rom.prg[off + 1] == 0xE0u &&
                   an->rom.prg[off + 2] <= 16u &&
                   (an->rom.prg[off + 3] == 0x90u || an->rom.prg[off + 3] == 0xD0u) &&
                   an->rom.prg[off + 4] >= 0x80u) {
            br_off = off + 3;
            maxv = an->rom.prg[off + 2];
        }
        if (br_off == 0 || an->n_local_rules >= 64) continue;
        uint16_t end_pc = (uint16_t)(0x8000u + br_off + 2u);
        uint16_t tgt = (uint16_t)(end_pc + (int8_t)an->rom.prg[br_off + 1]);
        if (tgt >= 0x8000u && tgt < end_pc && an->rom.prg[tgt - 0x8000u] == 0x86u) {
            uint8_t zp = an->rom.prg[tgt - 0x8000u + 1u];
            /* Avoid duplicates */
            bool dup = false;
            for (int ri = 0; ri < an->n_local_rules; ri++) {
                if (an->local_rules[ri].win_lo == tgt && an->local_rules[ri].addr == zp) { dup = true; break; }
            }
            if (!dup) {
                LocalSpecRule *r = &an->local_rules[an->n_local_rules++];
                r->win_lo = tgt;
                r->jsr_pc = end_pc;
                r->addr = zp;
                r->max_val = maxv;
                if (an->verbose) {
                    fprintf(stderr, "Detected STX-zp spilled loop [$%04X..$%04X] (zp=$%02X <= %u)\n",
                            r->win_lo, r->jsr_pc, r->addr, r->max_val);
                }
            }
        }
    }
    (void)found;
}

/* Callback context for step emission */
typedef struct {
    Analyser *an;
    uint16_t  from_pc;
    uint32_t  ctx_id;
    uint32_t  part_id;
    OpKind    op;
    bool      is_je_call;
    /* For straight-line single-successor continuation (no state copy!) */
    bool      straight_line;
    bool      has_single;
    uint16_t  single_pc;
} EmitCtx;

static void step_emit_cb(uint16_t next_pc, const AbsState *next_st, void *vctx) {
    EmitCtx *ec = (EmitCtx *)vctx;
    Analyser *an = ec->an;

    if (ec->straight_line) {
        ec->has_single = true;
        ec->single_pc = next_pc;
        (void)next_st; /* mutated in-place in caller's cur */
        return;
    }

    /* Detect idle loop: JMP self with NMI enabled during Reset */
    if (ec->op == OP_JMP && next_pc == ec->from_pc && next_st->in_reset &&
        next_st->nmi_en == 2) {
        AbsState idle_st = *next_st;
        idle_st.in_reset = 0;
        prov_clear(&idle_st.prov);
        if (!an->idle_found) {
            an->idle_found = true;
            an->idle_pc = next_pc;
            if (an->verbose) {
                fprintf(stderr, "Detected idle loop at $%04X\n", next_pc);
            }
        }
        route_state(an, next_pc, 0, ec->part_id, &idle_st, true, true);
        return;
    }

    if (ec->op == OP_RTI) {
        if (an->idle_found && next_pc == an->idle_pc) {
            AbsState idle_st = *next_st;
            idle_st.in_reset = 0;
            prov_clear(&idle_st.prov);
            route_state(an, next_pc, 0, ec->part_id, &idle_st, true, true);
            return;
        }
    }

    uint32_t next_ctx = ec->ctx_id;
    if (ec->op == OP_JSR && !ec->is_je_call) {
        uint16_t ret_pc = (uint16_t)(ec->from_pc + 3u);
        int16_t tag = compute_local_spec(an, ec->from_pc, next_st);
        next_ctx = ctx_push(&an->ctxs, ec->ctx_id, ret_pc, tag, an->max_call_depth);
    } else if (ec->op == OP_RTS) {
        next_ctx = ctx_pop(&an->ctxs, ec->ctx_id, next_pc);
    }

    route_state(an, next_pc, next_ctx, ec->part_id, next_st, false, false);
}

static void check_diag(Analyser *an, uint16_t pc, uint32_t ctx_id, uint32_t part_id,
                       const StepDiag *d, const AbsState *st) {
    char buf[128];
    if (d->illegal_op) {
        uint8_t op = (pc >= 0x8000u) ? nrom_read(&an->rom, pc) : 0;
        snprintf(buf, sizeof(buf), "unofficial/illegal opcode $%02X", op);
        record_event(an, EV_ILLEGAL_OP, pc, ctx_id, part_id, buf);
        if (an->stop_on_error) an->aborted = true;
    }
    if (d->out_of_rom) {
        snprintf(buf, sizeof(buf), "jump/return outside ROM ($8000-$FFFF)");
        record_event(an, EV_OUT_OF_ROM, pc, ctx_id, part_id, buf);
        if (an->stop_on_error) an->aborted = true;
    }
    if (d->side_cond_fail) {
        snprintf(buf, sizeof(buf), "NMI/$2002 side condition failed (en=%u dis=%u clr=%u)",
                 st->nmi_en, st->nmi_disabled, st->vbl_cleared);
        record_event(an, EV_SIDE_COND, pc, ctx_id, part_id, buf);
        if (an->stop_on_error) an->aborted = true;
    }
    if (d->stack_corrupt) {
        snprintf(buf, sizeof(buf), "write hit active stack [$%04X..$%04X] (S_min=$%02X)",
                 d->write_min, d->write_max, val_min(st->s));
        record_event(an, EV_STACK_CORRUPT, pc, ctx_id, part_id, buf);
        if (an->stop_on_error) an->aborted = true;
    }
    if (d->unbounded_write) {
        snprintf(buf, sizeof(buf), "unbounded write [$%04X..$%04X] (%d addrs)",
                 d->write_min, d->write_max, d->write_count);
        record_event(an, EV_UNBOUNDED_WRITE, pc, ctx_id, part_id, buf);
        if (an->stop_on_error) an->aborted = true;
    }
    if (d->unbounded_rts) {
        snprintf(buf, sizeof(buf), "RTS/RTI with non-constant return address (S count=%d)",
                 val_count(st->s));
        record_event(an, EV_UNBOUNDED_RTS, pc, ctx_id, part_id, buf);
        if (an->stop_on_error) an->aborted = true;
    }
    if (d->indirect_jmp) {
        snprintf(buf, sizeof(buf), "unrecognized indirect JMP");
        record_event(an, EV_INDIRECT_JMP, pc, ctx_id, part_id, buf);
    }
    if (an->watch_ram >= 0 && d->ram_written &&
        an->watch_ram >= d->write_min && an->watch_ram <= d->write_max) {
        Val v = st->ram[an->watch_ram];
        fprintf(stderr, "  [WATCH $%04X written at pc=$%04X ctx=%u part=%u] range=[$%04X..$%04X](%d) new_val=%d[%02X..%02X] A=%d[%02X..%02X] X=%d[%02X..%02X] Y=%d[%02X..%02X]\n",
                an->watch_ram, pc, ctx_id, part_id, d->write_min, d->write_max, d->write_count,
                val_count(v), val_min(v), val_max(v),
                val_count(st->a), val_min(st->a), val_max(st->a),
                val_count(st->x), val_min(st->x), val_max(st->x),
                val_count(st->y), val_min(st->y), val_max(st->y));
    }
    if (d->oracle_read && pc >= 0x8000u) {
        an->pc_oracle[pc - 0x8000u] = true;
        an->pc_oracle_addr[pc - 0x8000u] = d->oracle_addr;
    }
}

/* Process one node from the body worklist: step straight-line until a control-flow
 * instruction or another CFG leader. */
static void process_body_node(Analyser *an, uint32_t node_id) {
    Node *nd = &an->nodes[node_id];
    nd->visit_count++;
    an->total_block_pops++;

    uint16_t pc = nd->key.pc;
    uint32_t ctx_id = nd->key.ctx_id;
    uint32_t part_id = nd->key.part_id;
    AbsState cur = *nd->state;

    if (an->inspect_pc && an->inspect_pc == pc) {
        fprintf(stderr, "  [INSPECT $%04X ctx=%u part=%u sx=%d] A=%d[%02X..%02X] X=%d[%02X..%02X] Y=%d[%02X..%02X] S=%d[%02X..%02X]",
                pc, ctx_id, part_id, nd->key.spec_x,
                val_count(cur.a), val_min(cur.a), val_max(cur.a),
                val_count(cur.x), val_min(cur.x), val_max(cur.x),
                val_count(cur.y), val_min(cur.y), val_max(cur.y),
                val_count(cur.s), val_min(cur.s), val_max(cur.s));
        for (int ri = 0; ri < an->n_inspect_ram; ri++) {
            uint16_t ra = an->inspect_ram[ri];
            fprintf(stderr, " $%04X=%d[%02X..%02X]", ra,
                    val_count(cur.ram[ra]), val_min(cur.ram[ra]), val_max(cur.ram[ra]));
        }
        fprintf(stderr, "\n");
    }

    for (int step = 0; step < 16384 && !an->aborted; step++) {
        if (pc < 0x8000u) {
            record_event(an, EV_OUT_OF_ROM, pc, ctx_id, part_id, "pc < $8000");
            return;
        }
        an->pc_visited[pc - 0x8000u] = true;
        uint8_t opcode = nrom_read(&an->rom, pc);
        InstrInfo inf = CPU6502_TABLE[opcode];
        an->total_instr_steps++;

        /* Check for JumpEngine JSR */
        if (inf.op == OP_JSR) {
            uint16_t tgt = (uint16_t)(nrom_read(&an->rom, (uint16_t)(pc + 1u)) |
                                      ((uint16_t)nrom_read(&an->rom, (uint16_t)(pc + 2u)) << 8));
            if (tgt >= 0x8000u && an->is_je[tgt - 0x8000u]) {
                record_je_site(an, pc, cur.a);
                if (val_count(cur.a) > 64) {
                    char buf[128];
                    snprintf(buf, sizeof(buf), "JumpEngine index A wide: count=%d range=[%u..%u]",
                             val_count(cur.a), val_min(cur.a), val_max(cur.a));
                    record_event(an, EV_JE_WIDE_INDEX, pc, ctx_id, part_id, buf);
                }
                EmitCtx ec = { an, pc, ctx_id, part_id, OP_JSR, true, false, false, 0 };
                StepDiag d;
                abs_step_jump_engine(&cur, &an->rom, pc, &an->je_info[tgt - 0x8000u],
                                     step_emit_cb, &ec, &d);
                check_diag(an, pc, ctx_id, part_id, &d, &cur);
                return;
            }
        }

        /* Deterministic conditional branch: if only one direction is feasible by the
         * tested flag bit, refine in-place and continue straight-line (strong-updates
         * concrete counted loops like memset/InitializeMemory/WriteGameText cleanly). */
        if (inf.mode == AM_REL) {
            uint8_t fl = 0; bool want1 = false;
            switch (inf.op) {
                case OP_BPL: fl = FLAG_N; want1 = false; break;
                case OP_BMI: fl = FLAG_N; want1 = true;  break;
                case OP_BVC: fl = FLAG_V; want1 = false; break;
                case OP_BVS: fl = FLAG_V; want1 = true;  break;
                case OP_BCC: fl = FLAG_C; want1 = false; break;
                case OP_BCS: fl = FLAG_C; want1 = true;  break;
                case OP_BNE: fl = FLAG_Z; want1 = false; break;
                case OP_BEQ: fl = FLAG_Z; want1 = true;  break;
                default: break;
            }
            bool can_take = want1 ? ((cur.p_can1 & fl) != 0) : ((cur.p_can0 & fl) != 0);
            bool can_fall = want1 ? ((cur.p_can0 & fl) != 0) : ((cur.p_can1 & fl) != 0);
            if (can_take != can_fall) {
                uint8_t rel = nrom_read(&an->rom, (uint16_t)(pc + 1u));
                uint16_t fall_pc = (uint16_t)(pc + 2u);
                uint16_t next_pc = can_take ? (uint16_t)(fall_pc + (int8_t)rel) : fall_pc;
                if (!abs_refine_branch(&cur, &an->rom, inf.op, can_take)) return;
                if (next_pc >= 0x8000u && !an->is_leader[next_pc - 0x8000u]) {
                    pc = next_pc;
                    continue;
                }
                route_state(an, next_pc, ctx_id, part_id, &cur, false, false);
                return;
            }
        }

        bool is_cf = (inf.op == OP_ILL || inf.op == OP_JMP || inf.op == OP_JSR ||
                      inf.op == OP_RTS || inf.op == OP_RTI || inf.op == OP_BRK ||
                      inf.mode == AM_REL);

        if (is_cf) {
            EmitCtx ec = { an, pc, ctx_id, part_id, inf.op, false, false, false, 0 };
            StepDiag d;
            abs_step_instr(&cur, &an->rom, pc, step_emit_cb, &ec, &d);
            check_diag(an, pc, ctx_id, part_id, &d, &cur);
            return;
        }

        /* Straight-line instruction: mutate `cur` in-place (zero 64 KiB copies!) */
        EmitCtx ec = { an, pc, ctx_id, part_id, inf.op, false, true, false, 0 };
        StepDiag d;
        abs_step_instr(&cur, &an->rom, pc, step_emit_cb, &ec, &d);
        check_diag(an, pc, ctx_id, part_id, &d, &cur);
        if (!ec.has_single) return;

        uint16_t next_pc = ec.single_pc;

        /* Check if a live partition byte was modified */
        if (an->part_cfg.live && an->part_cfg.n > 0 && !cur.in_reset && d.ram_written) {
            bool hit_part = false;
            for (int pi = 0; pi < an->part_cfg.n; pi++) {
                uint16_t pa = an->part_cfg.addrs[pi];
                if (pa >= d.write_min && pa <= d.write_max) { hit_part = true; break; }
            }
            if (hit_part) {
                /* If all partition bytes are still singleton/wide (no split needed),
                 * update part_id in-place without forcing a CFG leader! */
                PartKey npk;
                memset(&npk, 0, sizeof(npk));
                bool need_split = false;
                for (int pi = 0; pi < an->part_cfg.n; pi++) {
                    Val pv = cur.ram[an->part_cfg.addrs[pi]];
                    int cnt = val_count(pv);
                    if (cnt == 0) return;
                    if (cnt == 1) {
                        npk.vals[pi] = val_min(pv);
                        npk.valid_mask |= (uint16_t)(1u << pi);
                    } else if (cnt > 32) {
                        npk.vals[pi] = 0;
                    } else {
                        need_split = true;
                        break;
                    }
                }
                if (need_split) {
                    route_state(an, next_pc, ctx_id, part_id, &cur, true, false);
                    return;
                }
                part_id = part_intern(&an->parts, &npk);
            }
        }
        /* If next_pc is already a known leader, yield to node table */
        if (next_pc >= 0x8000u && an->is_leader[next_pc - 0x8000u] &&
            !(cur.in_reset && an->idle_found && next_pc == an->idle_pc)) {
            route_state(an, next_pc, ctx_id, part_id, &cur, false, false);
            return;
        }
        pc = next_pc;
    }
    /* Step cap reached on huge straight-line block: create leader at pc */
    route_state(an, pc, ctx_id, part_id, &cur, false, false);
}

static void run_fixpoint(Analyser *an) {
    scan_jump_engines(an);

    if (an->init_ram_path) {
        /* Seed directly at idle_pc from a provided 2048-byte RAM image (e.g. level entry) */
        FILE *f = fopen(an->init_ram_path, "rb");
        if (!f) {
            fprintf(stderr, "Cannot open init RAM: %s\n", an->init_ram_path);
            an->aborted = true;
            return;
        }
        uint8_t raw[2048];
        if (fread(raw, 1, 2048, f) != 2048) {
            fclose(f);
            fprintf(stderr, "Short init RAM file\n");
            an->aborted = true;
            return;
        }
        fclose(f);
        memcpy(an->seed_ram, raw, 2048);
        /* Run reset only to discover idle_pc if not given */
        if (an->init_idle_pc == 0) {
            /* Scan for JMP self (4C lo hi) in ROM reachable from reset */
            AbsState pwr;
            abs_init_power_on(&pwr);
            /* Quick scan for `JMP self` preceded by enabled NMI */
            for (uint32_t off = 0; off + 3 <= 32768u; off++) {
                if (an->rom.prg[off] == 0x4Cu) {
                    uint16_t pc = (uint16_t)(0x8000u + off);
                    uint16_t tgt = (uint16_t)(an->rom.prg[off+1] | ((uint16_t)an->rom.prg[off+2] << 8));
                    if (tgt == pc) { an->init_idle_pc = pc; break; }
                }
            }
        }
        an->idle_found = true;
        an->idle_pc = an->init_idle_pc;
        AbsState st;
        abs_init_power_on(&st);
        st.in_reset = 0;
        st.nmi_en = 2;
        st.nmi_disabled = 1;
        st.vbl_cleared = 1;
        st.a = val_top();
        st.x = val_top();
        st.y = val_top();
        st.s = val_const(0xFFu);
        st.p_can0 = (uint8_t)(0xFFu & ~FLAG_U);
        st.p_can1 = (uint8_t)(0xFFu & ~FLAG_B);
        for (int a = 0; a < 2048; a++) st.ram[a] = val_const(raw[a]);
        route_state(an, an->idle_pc, 0, 0, &st, true, true);
        an->seed_node_id = 0; /* single concrete seed creates node 0 */
    } else {
        /* Seed Reset at reset_vec */
        AbsState pwr;
        abs_init_power_on(&pwr);
        NodeKey rk = { an->rom.reset_vec, 0, 0, 0, -1, -1 };
        an->reset_node_id = get_or_create_node(an, rk, NULL);
        *an->nodes[an->reset_node_id].state = pwr;
        q_body_push(an, an->reset_node_id);
    }

    while (!an->aborted) {
        /* 1. Drain body worklist to full internal fixpoint */
        uint32_t id;
        while (!an->aborted && q_body_pop(an, &id)) {
            process_body_node(an, id);
            if (an->verbose && (an->total_block_pops % 100000ULL) == 0) {
                uint32_t mv = 0, mid = 0;
                for (uint32_t ni = 0; ni < an->n_nodes; ni++) {
                    if (an->nodes[ni].visit_count > mv) { mv = an->nodes[ni].visit_count; mid = ni; }
                }
                fprintf(stderr, "  [progress pops=%llu steps=%llu nodes=%u parts=%u pc=$%04X maxv=%u(@$%04X d=%u) events=%d]\n",
                        (unsigned long long)an->total_block_pops,
                        (unsigned long long)an->total_instr_steps,
                        an->n_nodes, an->parts.count, an->nodes[id].key.pc,
                        mv, an->nodes[mid].key.pc, an->ctxs.items[an->nodes[mid].key.ctx_id].depth,
                        an->n_events);
            }
        }
        if (an->aborted) break;

        /* 2. Drain idle-loop queue: trigger NMI entry for every updated in-scope idle partition */
        bool any_idle = false;
        while (!an->aborted && q_idle_pop(an, &id)) {
            Node *nd = &an->nodes[id];
            if (an->n_scope > 0 && cert_state_exits_scope(nd->state, an->n_scope, an->scope)) {
                continue; /* certified scope-exit boundary state */
            }
            any_idle = true;
            AbsState nmi_st;
            StepDiag d;
            memset(&d, 0, sizeof(d));
            abs_nmi_entry(nd->state, an->idle_pc, &nmi_st, &d);
            check_diag(an, an->idle_pc, 0, nd->key.part_id, &d, nd->state);
            join_into_node(an, an->rom.nmi_vec, 0, nd->key.part_id, &nmi_st, false);
        }
        if (!any_idle) break;
        an->outer_iters++;
        if (an->verbose) {
            fprintf(stderr, "Outer NMI iter %u: nodes=%u parts=%u ctxs=%u steps=%llu events=%d\n",
                    an->outer_iters, an->n_nodes, an->parts.count, an->ctxs.count,
                    (unsigned long long)an->total_instr_steps, an->n_events);
        }
    }
}

static void parse_part_addrs(const char *arg, PartConfig *cfg) {
    cfg->n = 0;
    const char *p = arg;
    while (*p && cfg->n < MAX_PART_BYTES) {
        char *end = NULL;
        unsigned long a = strtoul(p, &end, 16);
        if (end == p) break;
        cfg->addrs[cfg->n++] = (uint16_t)(a & 0x07FFu);
        p = end;
        if (*p == ',') p++;
    }
}

static void parse_addr_mask(const char *arg, bool mask[2048]) {
    const char *p = arg;
    while (*p) {
        char *end = NULL;
        unsigned long a = strtoul(p, &end, 16);
        if (end == p) break;
        unsigned long b = a;
        if (*end == '-') {
            char *end2 = NULL;
            b = strtoul(end + 1, &end2, 16);
            end = end2;
        }
        if (a > 2047) a = 2047;
        if (b > 2047) b = 2047;
        for (unsigned long k = a; k <= b; k++) mask[k] = true;
        p = end;
        if (*p == ',') p++;
    }
}

/* ---------------- Post-fixpoint certificate writer (read-only) ---------------- */

static int32_t find_spec_entry_ro(const Analyser *an, BaseKey bk) {
    uint32_t s = (uint32_t)(hash_bytes(&bk, sizeof(BaseKey)) & an->spec_ht_mask);
    while (an->spec_ht[s] != -1) {
        uint32_t id = (uint32_t)an->spec_ht[s];
        if (memcmp(&an->specs[id].key, &bk, sizeof(BaseKey)) == 0) return (int32_t)id;
        s = (s + 1) & an->spec_ht_mask;
    }
    return -1;
}

static int32_t find_part_ro(const PartTable *t, const PartKey *k) {
    uint32_t s = (uint32_t)(hash_bytes(k, sizeof(PartKey)) & t->ht_mask);
    while (t->ht[s] != -1) {
        uint32_t id = (uint32_t)t->ht[s];
        if (memcmp(&t->items[id], k, sizeof(PartKey)) == 0) return (int32_t)id;
        s = (s + 1) & t->ht_mask;
    }
    return -1;
}

static int32_t find_ctx_ro(const CtxTable *t, const CallCtx *c) {
    uint32_t s = (uint32_t)(hash_bytes(c, sizeof(CallCtx)) & t->ht_mask);
    while (t->ht[s] != -1) {
        uint32_t id = (uint32_t)t->ht[s];
        if (memcmp(&t->items[id], c, sizeof(CallCtx)) == 0) return (int32_t)id;
        s = (s + 1) & t->ht_mask;
    }
    return -1;
}

static uint32_t ctx_push_ro(const CtxTable *t, uint32_t parent_id, uint16_t ret_pc,
                            int16_t tag, int max_depth) {
    if (max_depth <= 0) return 0;
    CallCtx c = t->items[parent_id];
    for (int i = 0; i < c.depth; i++) {
        if (c.stack[i] == ret_pc) {
            c.depth = (uint8_t)(i + 1);
            c.tags[i] = tag;
            for (int j = c.depth; j < MAX_CALL_DEPTH; j++) { c.stack[j] = 0; c.tags[j] = 0; }
            int32_t r = find_ctx_ro(t, &c);
            return r >= 0 ? (uint32_t)r : UINT32_MAX;
        }
    }
    int cap = max_depth < MAX_CALL_DEPTH ? max_depth : MAX_CALL_DEPTH;
    if (c.depth < cap) {
        c.stack[c.depth] = ret_pc;
        c.tags[c.depth] = tag;
        c.depth++;
    } else {
        memmove(&c.stack[0], &c.stack[1], (size_t)(cap - 1) * sizeof(uint16_t));
        memmove(&c.tags[0], &c.tags[1], (size_t)(cap - 1) * sizeof(int16_t));
        c.stack[cap - 1] = ret_pc;
        c.tags[cap - 1] = tag;
    }
    int32_t r = find_ctx_ro(t, &c);
    return r >= 0 ? (uint32_t)r : UINT32_MAX;
}

static uint32_t ctx_pop_ro(const CtxTable *t, uint32_t ctx_id, uint16_t ret_pc) {
    CallCtx c = t->items[ctx_id];
    if (c.depth > 0 && c.stack[c.depth - 1] == ret_pc) {
        c.depth--;
        c.stack[c.depth] = 0;
        c.tags[c.depth] = 0;
        int32_t r = find_ctx_ro(t, &c);
        return r >= 0 ? (uint32_t)r : UINT32_MAX;
    }
    for (int i = (int)c.depth - 1; i >= 0; i--) {
        if (c.stack[i] == ret_pc) {
            c.depth = (uint8_t)i;
            for (int j = c.depth; j < MAX_CALL_DEPTH; j++) { c.stack[j] = 0; c.tags[j] = 0; }
            int32_t r = find_ctx_ro(t, &c);
            return r >= 0 ? (uint32_t)r : UINT32_MAX;
        }
    }
    return ctx_id;
}

static int32_t lookup_target_node_ro(const Analyser *an, uint16_t pc, uint32_t ctx_id,
                                     uint32_t part_id, const AbsState *st, bool is_idle_target) {
    int16_t sloc = is_idle_target ? -1 : compute_local_spec(an, pc, st);
    if (!is_idle_target && pc >= 0x8000u && nrom_read(&an->rom, pc) == 0x20u) {
        uint16_t tgt = (uint16_t)(nrom_read(&an->rom, (uint16_t)(pc + 1u)) |
                                  ((uint16_t)nrom_read(&an->rom, (uint16_t)(pc + 2u)) << 8));
        uint8_t ac;
        if (tgt >= 0x8000u && an->is_je[tgt - 0x8000u] &&
            val_is_const(st->a, &ac) && ac < 64u) {
            sloc = (int16_t)((sloc < 0) ? (300 + (int)ac)
                                        : (400 + ((sloc < 450 ? sloc : 450) * 64) + (int)ac));
        }
    }
    if (!is_idle_target && pc >= 0x8000u) {
        uint8_t op = nrom_read(&an->rom, pc);
        uint8_t test_op = op;
        if (op == 0x60u) {
            const CallCtx *cc = &an->ctxs.items[ctx_id];
            if (cc->depth > 0) {
                uint16_t rpc = cc->stack[cc->depth - 1];
                if (rpc >= 0x8000u) test_op = nrom_read(&an->rom, rpc);
            }
        }
        uint8_t fl = 0;
        if (test_op == 0x90u || test_op == 0xB0u) fl = FLAG_C;
        else if (test_op == 0xD0u || test_op == 0xF0u) fl = FLAG_Z;
        else if (test_op == 0x10u || test_op == 0x30u) fl = FLAG_N;
        if (fl) {
            bool c0 = (st->p_can0 & fl) != 0;
            bool c1 = (st->p_can1 & fl) != 0;
            if (c0 && !c1)      sloc = (int16_t)(sloc >= 0 ? sloc + 1000 : 200);
            else if (c1 && !c0) sloc = (int16_t)(sloc >= 0 ? sloc + 2000 : 201);
        }
    }
    int16_t sx = -1;
    if (!is_idle_target && an->max_spec_x > 0) {
        BaseKey bk = { .pc = pc, .ctx_id = ctx_id, .part_id = part_id, .spec_local = sloc };
        int32_t sei = find_spec_entry_ro(an, bk);
        uint8_t xc;
        if (sei >= 0 && !an->specs[sei].collapsed && val_is_const(st->x, &xc)) {
            sx = (int16_t)xc;
        }
    }
    NodeKey k = { pc, is_idle_target ? 1u : 0u, ctx_id, part_id, sx, sloc };
    return find_node(an, k);
}

typedef struct {
    const Analyser *an;
    uint16_t  from_pc;
    uint32_t  ctx_id;
    uint32_t  part_id;
    OpKind    op;
    bool      is_je_call;
    bool      is_yield;
    bool      used_split;
    uint16_t  n_targets;
    uint32_t  targets[CERT_MAX_TARGETS];
    bool      err;
} CertCollectCtx;

static void cert_add_target(CertCollectCtx *cc, uint32_t tid) {
    for (uint16_t i = 0; i < cc->n_targets; i++) {
        if (cc->targets[i] == tid) return;
    }
    if (cc->n_targets < CERT_MAX_TARGETS) {
        cc->targets[cc->n_targets++] = tid;
    } else {
        cc->err = true;
    }
}

static void cert_split_collect_rec(CertCollectCtx *cc, uint16_t pc, uint32_t ctx_id,
                                   AbsState *st, int idx, PartKey *pk, bool is_idle_target) {
    const Analyser *an = cc->an;
    if (idx == an->part_cfg.n) {
        int32_t pid = find_part_ro(&an->parts, pk);
        if (pid < 0) { cc->err = true; return; }
        int32_t tid = lookup_target_node_ro(an, pc, ctx_id, (uint32_t)pid, st, is_idle_target);
        if (tid < 0 || !abs_subset(st, an->nodes[tid].state)) { cc->err = true; return; }
        cert_add_target(cc, (uint32_t)tid);
        return;
    }
    uint16_t addr = an->part_cfg.addrs[idx];
    Val saved = st->ram[addr];
    int cnt = val_count(saved);
    if (cnt == 0) return;
    if (cnt > 32) {
        pk->vals[idx] = 0;
        pk->valid_mask &= (uint16_t)~(1u << idx);
        cert_split_collect_rec(cc, pc, ctx_id, st, idx + 1, pk, is_idle_target);
        return;
    }
    pk->valid_mask |= (uint16_t)(1u << idx);
    for (int w = 0; w < 4; w++) {
        uint64_t m = saved.w[w];
        while (m) {
            int b = __builtin_ctzll(m); m &= m - 1;
            uint8_t val = (uint8_t)((w << 6) | b);
            pk->vals[idx] = val;
            st->ram[addr] = val_const(val);
            Val saved_r[3];
            bool ref_r[3] = { false, false, false };
            for (int r = 0; r < 3; r++) {
                if (st->prov.reg_alias[r] == (int16_t)addr) {
                    Val *rp = abs_reg_ptr(st, r);
                    saved_r[r] = *rp;
                    *rp = val_meet(*rp, val_rotl(st->ram[addr], st->prov.reg_alias_off[r]));
                    ref_r[r] = true;
                }
            }
            if (!abs_is_bot(st)) {
                cert_split_collect_rec(cc, pc, ctx_id, st, idx + 1, pk, is_idle_target);
            }
            for (int r = 0; r < 3; r++) {
                if (ref_r[r]) *abs_reg_ptr(st, r) = saved_r[r];
            }
        }
    }
    st->ram[addr] = saved;
}

static void cert_route_ro(CertCollectCtx *cc, uint16_t pc, uint32_t ctx_id,
                          uint32_t cur_part_id, const AbsState *st,
                          bool force_split, bool is_idle_target) {
    const Analyser *an = cc->an;
    if (abs_is_bot(st)) return;
    if (an->part_cfg.n > 0 && (force_split || (an->part_cfg.live && !st->in_reset))) {
        cc->used_split = true;
        AbsState tmp = *st;
        PartKey pk;
        memset(&pk, 0, sizeof(pk));
        cert_split_collect_rec(cc, pc, ctx_id, &tmp, 0, &pk, is_idle_target);
    } else {
        int32_t tid = lookup_target_node_ro(an, pc, ctx_id, cur_part_id, st, is_idle_target);
        if (tid < 0 || !abs_subset(st, an->nodes[tid].state)) { cc->err = true; return; }
        cert_add_target(cc, (uint32_t)tid);
    }
}

static void cert_emit_cb(uint16_t next_pc, const AbsState *next_st, void *vctx) {
    CertCollectCtx *cc = (CertCollectCtx *)vctx;
    const Analyser *an = cc->an;
    if (abs_is_bot(next_st)) return;

    if (!cc->is_yield && !cc->is_je_call && cc->op == OP_JMP &&
        next_pc == cc->from_pc && next_st->in_reset && next_st->nmi_en == 2) {
        AbsState idle_st = *next_st;
        idle_st.in_reset = 0;
        prov_clear(&idle_st.prov);
        cert_route_ro(cc, next_pc, 0, cc->part_id, &idle_st, true, true);
        return;
    }
    if (!cc->is_yield && !cc->is_je_call && cc->op == OP_RTI &&
        an->idle_found && next_pc == an->idle_pc) {
        AbsState idle_st = *next_st;
        idle_st.in_reset = 0;
        prov_clear(&idle_st.prov);
        cert_route_ro(cc, next_pc, 0, cc->part_id, &idle_st, true, true);
        return;
    }

    uint32_t next_ctx = cc->ctx_id;
    if (!cc->is_yield && cc->op == OP_JSR && !cc->is_je_call) {
        uint16_t ret_pc = (uint16_t)(cc->from_pc + 3u);
        int16_t tag = compute_local_spec(an, cc->from_pc, next_st);
        next_ctx = ctx_push_ro(&an->ctxs, cc->ctx_id, ret_pc, tag, an->max_call_depth);
        if (next_ctx == UINT32_MAX) { cc->err = true; return; }
    } else if (!cc->is_yield && cc->op == OP_RTS) {
        next_ctx = ctx_pop_ro(&an->ctxs, cc->ctx_id, next_pc);
        if (next_ctx == UINT32_MAX) { cc->err = true; return; }
    }
    cert_route_ro(cc, next_pc, next_ctx, cc->part_id, next_st, false, false);
}

typedef struct {
    bool     has_single;
    uint16_t single_pc;
} CertSLCtx;

static void cert_sl_cb(uint16_t next_pc, const AbsState *st, void *vctx) {
    CertSLCtx *sc = (CertSLCtx *)vctx;
    (void)st;
    sc->has_single = true;
    sc->single_pc = next_pc;
}

static bool write_certificate(const Analyser *an, const char *path) {
    if (!an->idle_found || an->n_nodes == 0) {
        fprintf(stderr, "Cannot write cert: idle loop not found or empty graph\n");
        return false;
    }
    FILE *f = fopen(path, "wb");
    if (!f) {
        fprintf(stderr, "Cannot open cert output: %s\n", path);
        return false;
    }

    uint32_t n_idle = 0, n_body = 0;
    for (uint32_t i = 0; i < an->n_nodes; i++) {
        const Node *nd = &an->nodes[i];
        if (nd->key.is_idle) {
            if (!(an->n_scope > 0 && cert_state_exits_scope(nd->state, an->n_scope, an->scope)))
                n_idle++;
        } else {
            n_body++;
        }
    }

    CertHeader hdr;
    memset(&hdr, 0, sizeof(hdr));
    hdr.rom_hash = cert_rom_hash(&an->rom);
    hdr.idle_pc = an->idle_pc;
    hdr.init_kind = an->init_ram_path ? CERT_INIT_IDLE_RAM : CERT_INIT_POWER_ON;
    hdr.n_scope = (uint8_t)an->n_scope;
    hdr.n_nodes = an->n_nodes;
    hdr.init_node_id = an->init_ram_path ? an->seed_node_id : an->reset_node_id;
    hdr.n_idle_edges = n_idle;
    hdr.n_body_edges = n_body;

    if (fwrite(CERT_MAGIC, 1, CERT_MAGIC_LEN, f) != CERT_MAGIC_LEN ||
        !cert_w_u64(f, hdr.rom_hash) ||
        !cert_w_u16(f, hdr.idle_pc) ||
        !cert_w_u8(f, hdr.init_kind) ||
        !cert_w_u8(f, hdr.n_scope) ||
        !cert_w_u32(f, hdr.n_nodes) ||
        !cert_w_u32(f, hdr.init_node_id) ||
        !cert_w_u32(f, hdr.n_idle_edges) ||
        !cert_w_u32(f, hdr.n_body_edges)) {
        fclose(f); return false;
    }
    for (int s = 0; s < an->n_scope; s++) {
        if (!cert_w_u16(f, an->scope[s].addr) ||
            !cert_w_u8(f, an->scope[s].val) ||
            !cert_w_u8(f, an->scope[s].is_neq)) {
            fclose(f); return false;
        }
    }
    if (hdr.init_kind == CERT_INIT_IDLE_RAM) {
        if (fwrite(an->seed_ram, 1, 2048, f) != 2048) { fclose(f); return false; }
    }

    /* 1. Write all nodes */
    for (uint32_t i = 0; i < an->n_nodes; i++) {
        const Node *nd = &an->nodes[i];
        uint8_t is_idle = (uint8_t)nd->key.is_idle;
        if (!cert_w_u16(f, nd->key.pc) ||
            !cert_w_u8(f, is_idle) ||
            !cert_w_u8(f, 0) ||
            !cert_write_state(f, nd->state)) {
            fclose(f); return false;
        }
    }

    /* 2. Write idle-loop NMI entry edges (for in-scope idle nodes) */
    for (uint32_t i = 0; i < an->n_nodes; i++) {
        const Node *nd = &an->nodes[i];
        if (!nd->key.is_idle) continue;
        if (an->n_scope > 0 && cert_state_exits_scope(nd->state, an->n_scope, an->scope)) continue;
        AbsState nmi_st;
        StepDiag d;
        memset(&d, 0, sizeof(d));
        abs_nmi_entry(nd->state, an->idle_pc, &nmi_st, &d);
        int32_t tid = lookup_target_node_ro(an, an->rom.nmi_vec, 0, nd->key.part_id, &nmi_st, false);
        if (tid < 0) {
            fprintf(stderr, "Cert error: missing NMI target for idle node %u\n", i);
            fclose(f); return false;
        }
        if (!cert_w_u32(f, i) || !cert_w_u32(f, (uint32_t)tid)) {
            fclose(f); return false;
        }
    }

    /* 3. Write body node transitions */
    for (uint32_t i = 0; i < an->n_nodes; i++) {
        const Node *nd = &an->nodes[i];
        if (nd->key.is_idle) continue;

        uint16_t pc = nd->key.pc;
        uint32_t ctx_id = nd->key.ctx_id;
        uint32_t part_id = nd->key.part_id;
        AbsState cur = *nd->state;
        uint16_t straight_steps = 0;
        uint8_t term_kind = CERT_TERM_YIELD;
        CertCollectCtx cc;
        memset(&cc, 0, sizeof(cc));
        cc.an = an;
        cc.ctx_id = ctx_id;

        bool emitted = false;
        for (int step = 0; step < 16384; step++) {
            uint8_t opcode = nrom_read(&an->rom, pc);
            InstrInfo inf = CPU6502_TABLE[opcode];

            if (inf.op == OP_JSR) {
                uint16_t tgt = (uint16_t)(nrom_read(&an->rom, (uint16_t)(pc + 1u)) |
                                          ((uint16_t)nrom_read(&an->rom, (uint16_t)(pc + 2u)) << 8));
                if (tgt >= 0x8000u && an->is_je[tgt - 0x8000u]) {
                    term_kind = CERT_TERM_JUMP_ENGINE;
                    cc.from_pc = pc; cc.part_id = part_id; cc.op = OP_JSR;
                    cc.is_je_call = true; cc.is_yield = false;
                    StepDiag d;
                    abs_step_jump_engine(&cur, &an->rom, pc, &an->je_info[tgt - 0x8000u],
                                         cert_emit_cb, &cc, &d);
                    emitted = true;
                    break;
                }
            }

            if (inf.mode == AM_REL) {
                uint8_t fl = 0; bool want1 = false;
                switch (inf.op) {
                    case OP_BPL: fl = FLAG_N; want1 = false; break;
                    case OP_BMI: fl = FLAG_N; want1 = true;  break;
                    case OP_BVC: fl = FLAG_V; want1 = false; break;
                    case OP_BVS: fl = FLAG_V; want1 = true;  break;
                    case OP_BCC: fl = FLAG_C; want1 = false; break;
                    case OP_BCS: fl = FLAG_C; want1 = true;  break;
                    case OP_BNE: fl = FLAG_Z; want1 = false; break;
                    case OP_BEQ: fl = FLAG_Z; want1 = true;  break;
                    default: break;
                }
                bool can_take = want1 ? ((cur.p_can1 & fl) != 0) : ((cur.p_can0 & fl) != 0);
                bool can_fall = want1 ? ((cur.p_can0 & fl) != 0) : ((cur.p_can1 & fl) != 0);
                if (can_take != can_fall) {
                    uint8_t rel = nrom_read(&an->rom, (uint16_t)(pc + 1u));
                    uint16_t fall_pc = (uint16_t)(pc + 2u);
                    uint16_t next_pc = can_take ? (uint16_t)(fall_pc + (int8_t)rel) : fall_pc;
                    straight_steps++;
                    if (!abs_refine_branch(&cur, &an->rom, inf.op, can_take)) {
                        term_kind = CERT_TERM_YIELD;
                        emitted = true;
                        break;
                    }
                    if (next_pc >= 0x8000u && an->is_leader[next_pc - 0x8000u] &&
                        !(cur.in_reset && an->idle_found && next_pc == an->idle_pc)) {
                        CertCollectCtx probe;
                        memset(&probe, 0, sizeof(probe));
                        probe.an = an; probe.ctx_id = ctx_id; probe.part_id = part_id;
                        probe.from_pc = next_pc; probe.is_yield = true;
                        cert_route_ro(&probe, next_pc, ctx_id, part_id, &cur, false, false);
                        if (!probe.err && probe.n_targets > 0) {
                            term_kind = CERT_TERM_YIELD;
                            cc = probe;
                            emitted = true;
                            break;
                        }
                    }
                    pc = next_pc;
                    continue;
                }
            }

            bool is_cf = (inf.op == OP_ILL || inf.op == OP_JMP || inf.op == OP_JSR ||
                          inf.op == OP_RTS || inf.op == OP_RTI || inf.op == OP_BRK ||
                          inf.mode == AM_REL);
            if (is_cf) {
                term_kind = CERT_TERM_INSTR;
                cc.from_pc = pc; cc.part_id = part_id; cc.op = inf.op;
                cc.is_je_call = false; cc.is_yield = false;
                StepDiag d;
                abs_step_instr(&cur, &an->rom, pc, cert_emit_cb, &cc, &d);
                emitted = true;
                break;
            }

            CertSLCtx sc = { false, 0 };
            StepDiag d;
            abs_step_instr(&cur, &an->rom, pc, cert_sl_cb, &sc, &d);
            straight_steps++;
            if (!sc.has_single) {
                term_kind = CERT_TERM_YIELD;
                emitted = true;
                break;
            }
            uint16_t next_pc = sc.single_pc;
            if (an->part_cfg.live && an->part_cfg.n > 0 && !cur.in_reset && d.ram_written) {
                bool hit_part = false;
                for (int pi = 0; pi < an->part_cfg.n; pi++) {
                    uint16_t pa = an->part_cfg.addrs[pi];
                    if (pa >= d.write_min && pa <= d.write_max) { hit_part = true; break; }
                }
                if (hit_part) {
                    PartKey npk;
                    memset(&npk, 0, sizeof(npk));
                    bool need_split = false;
                    for (int pi = 0; pi < an->part_cfg.n; pi++) {
                        Val pv = cur.ram[an->part_cfg.addrs[pi]];
                        int cnt = val_count(pv);
                        if (cnt == 0) { emitted = true; break; }
                        if (cnt == 1) {
                            npk.vals[pi] = val_min(pv);
                            npk.valid_mask |= (uint16_t)(1u << pi);
                        } else if (cnt > 32) {
                            npk.vals[pi] = 0;
                        } else {
                            need_split = true;
                            break;
                        }
                    }
                    if (emitted) break;
                    if (need_split) {
                        term_kind = CERT_TERM_YIELD;
                        cc.from_pc = next_pc; cc.part_id = part_id; cc.is_yield = true;
                        cert_route_ro(&cc, next_pc, ctx_id, part_id, &cur, true, false);
                        emitted = true;
                        break;
                    }
                    int32_t npid = find_part_ro(&an->parts, &npk);
                    if (npid >= 0) part_id = (uint32_t)npid;
                }
            }
            if (next_pc >= 0x8000u && an->is_leader[next_pc - 0x8000u] &&
                !(cur.in_reset && an->idle_found && next_pc == an->idle_pc)) {
                CertCollectCtx probe;
                memset(&probe, 0, sizeof(probe));
                probe.an = an; probe.ctx_id = ctx_id; probe.part_id = part_id;
                probe.from_pc = next_pc; probe.is_yield = true;
                cert_route_ro(&probe, next_pc, ctx_id, part_id, &cur, false, false);
                if (!probe.err && probe.n_targets > 0) {
                    term_kind = CERT_TERM_YIELD;
                    cc = probe;
                    emitted = true;
                    break;
                }
            }
            pc = next_pc;
        }
        if (!emitted) {
            term_kind = CERT_TERM_YIELD;
            cc.from_pc = pc; cc.part_id = part_id; cc.is_yield = true;
            cert_route_ro(&cc, pc, ctx_id, part_id, &cur, false, false);
        }
        if (cc.err) {
            fprintf(stderr, "Cert error: failed to collect targets for body node %u (pc=$%04X)\n",
                    i, nd->key.pc);
            fclose(f); return false;
        }
        uint8_t n_splits = cc.used_split ? (uint8_t)an->part_cfg.n : 0u;
        if (!cert_w_u32(f, i) ||
            !cert_w_u16(f, straight_steps) ||
            !cert_w_u8(f, term_kind) ||
            !cert_w_u8(f, n_splits)) {
            fclose(f); return false;
        }
        for (uint8_t k = 0; k < n_splits; k++) {
            if (!cert_w_u16(f, an->part_cfg.addrs[k])) { fclose(f); return false; }
        }
        if (!cert_w_u16(f, cc.n_targets)) { fclose(f); return false; }
        for (uint16_t k = 0; k < cc.n_targets; k++) {
            if (!cert_w_u32(f, cc.targets[k])) { fclose(f); return false; }
        }
    }

    fclose(f);
    return true;
}

/* ---------------- Post-fixpoint generic fact queries (read-only) ---------------- */

typedef struct {
    uint16_t pc;
    bool     in_reset;
    uint16_t addr_min, addr_max;
    Val      written_val;
    Val      cond_vals[16];
} QueryHit;

static void print_val_brief(Val v) {
    int c = val_count(v);
    printf("cnt=%d[%02X..%02X]", c, val_min(v), val_max(v));
    if (c > 0 && c <= 16) {
        printf("{");
        bool first = true;
        for (int x = 0; x < 256; x++) {
            if (val_has(v, (uint8_t)x)) {
                printf("%s%02X", first ? "" : ",", x);
                first = false;
            }
        }
        printf("}");
    }
}

static void run_queries(const Analyser *an) {
    if (!an->has_query_writes && !an->has_query_reads && !an->query_oracle && !an->has_dump_ram)
        return;

    if (an->has_dump_ram) {
        AbsState joined;
        abs_init_bot(&joined);
        for (uint32_t i = 0; i < an->n_nodes; i++) {
            if (an->nodes[i].key.is_idle) {
                abs_join(&joined, an->nodes[i].state);
            }
        }
        printf("=== Joined Invariant I RAM Dump ===\n");
        for (int a = 0; a < 2048; a++) {
            if (an->dump_ram_mask[a]) {
                printf("  $%04X: ", a);
                print_val_brief(joined.ram[a]);
                printf("\n");
            }
        }
    }

    if (!an->has_query_writes && !an->has_query_reads && !an->query_oracle) return;

    QueryHit *w_hits = (QueryHit *)calloc(1024, sizeof(QueryHit));
    int n_wh = 0;
    QueryHit *r_hits = (QueryHit *)calloc(1024, sizeof(QueryHit));
    int n_rh = 0;
    typedef struct { uint16_t pc; bool in_reset; uint16_t hw_addr; Val a_after; } OracleHit;
    OracleHit *o_hits = (OracleHit *)calloc(256, sizeof(OracleHit));
    int n_oh = 0;

    for (uint32_t i = 0; i < an->n_nodes; i++) {
        const Node *nd = &an->nodes[i];
        if (nd->key.is_idle) continue;
        uint16_t pc = nd->key.pc;
        AbsState cur = *nd->state;
        for (int step = 0; step < 16384; step++) {
            if (pc < 0x8000u) break;
            uint8_t opcode = nrom_read(&an->rom, pc);
            InstrInfo inf = CPU6502_TABLE[opcode];
            if (inf.op == OP_JSR) {
                uint16_t tgt = (uint16_t)(nrom_read(&an->rom, (uint16_t)(pc + 1u)) |
                                          ((uint16_t)nrom_read(&an->rom, (uint16_t)(pc + 2u)) << 8));
                if (tgt >= 0x8000u && an->is_je[tgt - 0x8000u]) break;
            }
            if (inf.mode == AM_REL) {
                uint8_t fl = 0; bool want1 = false;
                switch (inf.op) {
                    case OP_BPL: fl = FLAG_N; want1 = false; break;
                    case OP_BMI: fl = FLAG_N; want1 = true;  break;
                    case OP_BVC: fl = FLAG_V; want1 = false; break;
                    case OP_BVS: fl = FLAG_V; want1 = true;  break;
                    case OP_BCC: fl = FLAG_C; want1 = false; break;
                    case OP_BCS: fl = FLAG_C; want1 = true;  break;
                    case OP_BNE: fl = FLAG_Z; want1 = false; break;
                    case OP_BEQ: fl = FLAG_Z; want1 = true;  break;
                    default: break;
                }
                bool can_take = want1 ? ((cur.p_can1 & fl) != 0) : ((cur.p_can0 & fl) != 0);
                bool can_fall = want1 ? ((cur.p_can0 & fl) != 0) : ((cur.p_can1 & fl) != 0);
                if (can_take != can_fall) {
                    uint8_t rel = nrom_read(&an->rom, (uint16_t)(pc + 1u));
                    uint16_t fall_pc = (uint16_t)(pc + 2u);
                    uint16_t next_pc = can_take ? (uint16_t)(fall_pc + (int8_t)rel) : fall_pc;
                    if (!abs_refine_branch(&cur, &an->rom, inf.op, can_take)) break;
                    if (next_pc >= 0x8000u && !an->is_leader[next_pc - 0x8000u]) {
                        pc = next_pc;
                        continue;
                    }
                }
                break;
            }
            bool is_cf = (inf.op == OP_ILL || inf.op == OP_JMP || inf.op == OP_JSR ||
                          inf.op == OP_RTS || inf.op == OP_RTI || inf.op == OP_BRK);
            AbsState before = cur;
            CertSLCtx sc = { false, 0 };
            StepDiag d;
            abs_step_instr(&cur, &an->rom, pc, cert_sl_cb, &sc, &d);

            if (an->has_query_writes && d.ram_written) {
                bool match = false;
                uint16_t lo = d.write_min, hi = d.write_max;
                Val wv = val_bot();
                for (uint32_t a = lo; a <= hi && a < 2048u; a++) {
                    if (an->query_writes_mask[a]) { match = true; wv = val_join(wv, cur.ram[a]); }
                }
                if (match) {
                    int idx = -1;
                    for (int k = 0; k < n_wh; k++) {
                        if (w_hits[k].pc == pc && w_hits[k].in_reset == (before.in_reset != 0)) { idx = k; break; }
                    }
                    if (idx < 0 && n_wh < 1024) {
                        idx = n_wh++;
                        w_hits[idx].pc = pc;
                        w_hits[idx].in_reset = (before.in_reset != 0);
                        w_hits[idx].addr_min = lo;
                        w_hits[idx].addr_max = hi;
                        w_hits[idx].written_val = val_bot();
                        for (int c = 0; c < an->n_query_cond; c++) w_hits[idx].cond_vals[c] = val_bot();
                    }
                    if (idx >= 0) {
                        if (lo < w_hits[idx].addr_min) w_hits[idx].addr_min = lo;
                        if (hi > w_hits[idx].addr_max) w_hits[idx].addr_max = hi;
                        w_hits[idx].written_val = val_join(w_hits[idx].written_val, wv);
                        for (int c = 0; c < an->n_query_cond; c++) {
                            w_hits[idx].cond_vals[c] = val_join(w_hits[idx].cond_vals[c], before.ram[an->query_cond_addrs[c]]);
                        }
                    }
                }
            }
            if (an->has_query_reads && d.ram_read) {
                bool match = false;
                uint16_t lo = d.read_min, hi = d.read_max;
                for (uint32_t a = lo; a <= hi && a < 2048u; a++) {
                    if (an->query_reads_mask[a]) { match = true; break; }
                }
                if (match) {
                    int idx = -1;
                    for (int k = 0; k < n_rh; k++) {
                        if (r_hits[k].pc == pc && r_hits[k].in_reset == (before.in_reset != 0)) { idx = k; break; }
                    }
                    if (idx < 0 && n_rh < 1024) {
                        idx = n_rh++;
                        r_hits[idx].pc = pc;
                        r_hits[idx].in_reset = (before.in_reset != 0);
                        r_hits[idx].addr_min = lo;
                        r_hits[idx].addr_max = hi;
                    } else if (idx >= 0) {
                        if (lo < r_hits[idx].addr_min) r_hits[idx].addr_min = lo;
                        if (hi > r_hits[idx].addr_max) r_hits[idx].addr_max = hi;
                    }
                }
            }
            if (an->query_oracle && d.oracle_read) {
                int idx = -1;
                for (int k = 0; k < n_oh; k++) {
                    if (o_hits[k].pc == pc && o_hits[k].in_reset == (before.in_reset != 0)) { idx = k; break; }
                }
                if (idx < 0 && n_oh < 256) {
                    idx = n_oh++;
                    o_hits[idx].pc = pc;
                    o_hits[idx].in_reset = (before.in_reset != 0);
                    o_hits[idx].hw_addr = d.oracle_addr;
                    o_hits[idx].a_after = cur.a;
                }
            }

            if (is_cf || !sc.has_single) break;
            if (sc.single_pc >= 0x8000u && an->is_leader[sc.single_pc - 0x8000u]) break;
            pc = sc.single_pc;
        }
    }

    if (an->has_query_writes) {
        printf("=== Query Writes (%d sites) ===\n", n_wh);
        for (int k = 0; k < n_wh; k++) {
            printf("  pc=$%04X [%s] addrs=[$%04X..$%04X] val=",
                   w_hits[k].pc, w_hits[k].in_reset ? "RESET" : "NMI",
                   w_hits[k].addr_min, w_hits[k].addr_max);
            print_val_brief(w_hits[k].written_val);
            for (int c = 0; c < an->n_query_cond; c++) {
                printf(" $%04X=", an->query_cond_addrs[c]);
                print_val_brief(w_hits[k].cond_vals[c]);
            }
            printf("\n");
        }
    }
    if (an->has_query_reads) {
        printf("=== Query Reads (%d sites) ===\n", n_rh);
        for (int k = 0; k < n_rh; k++) {
            printf("  pc=$%04X [%s] addrs=[$%04X..$%04X]\n",
                   r_hits[k].pc, r_hits[k].in_reset ? "RESET" : "NMI",
                   r_hits[k].addr_min, r_hits[k].addr_max);
        }
    }
    if (an->query_oracle) {
        printf("=== Query Hardware/Oracle Reads (%d sites) ===\n", n_oh);
        for (int k = 0; k < n_oh; k++) {
            bool is_pad = (o_hits[k].hw_addr == 0x4016u || o_hits[k].hw_addr == 0x4017u);
            printf("  pc=$%04X [%s] hw=$%04X (%s)\n",
                   o_hits[k].pc, o_hits[k].in_reset ? "RESET" : "NMI",
                   o_hits[k].hw_addr, is_pad ? "CONTROLLER" : "ORACLE");
        }
    }
    free(w_hits);
    free(r_hits);
    free(o_hits);
}

static void print_summary(const Analyser *an, double elapsed_s) {
    /* Compute joined invariant I across all idle_pc partitions */
    AbsState joined;
    abs_init_bot(&joined);
    int idle_parts = 0;
    for (uint32_t i = 0; i < an->n_nodes; i++) {
        if (an->nodes[i].key.is_idle) {
            abs_join(&joined, an->nodes[i].state);
            idle_parts++;
        }
    }

    int c_const = 0, c_bounded = 0, c_top = 0, c_bot = 0;
    for (int a = 0; a < 2048; a++) {
        int n = val_count(joined.ram[a]);
        if (n == 0) c_bot++;
        else if (n == 1) c_const++;
        else if (n < 256) c_bounded++;
        else c_top++;
    }

    int visited_pcs = 0, oracle_pcs = 0;
    for (int i = 0; i < 32768; i++) {
        if (an->pc_visited[i]) visited_pcs++;
        if (an->pc_oracle[i]) oracle_pcs++;
    }

    printf("=== VSA Fixpoint Report ===\n");
    printf("status: %s\n", an->aborted ? "ABORTED" : (an->n_events == 0 ? "CONVERGED_CLEAN" : "CONVERGED_WITH_DIAGNOSTICS"));
    printf("elapsed_s: %.3f\n", elapsed_s);
    printf("vectors: RESET=$%04X NMI=$%04X IRQ=$%04X idle_pc=$%04X (found=%d)\n",
           an->rom.reset_vec, an->rom.nmi_vec, an->rom.irq_vec, an->idle_pc, an->idle_found);
    printf("fixpoint: outer_iters=%u nodes=%u ctxs=%u parts=%u idle_parts=%d block_pops=%llu instr_steps=%llu\n",
           an->outer_iters, an->n_nodes, an->ctxs.count, an->parts.count, idle_parts,
           (unsigned long long)an->total_block_pops, (unsigned long long)an->total_instr_steps);
    printf("code: visited_pcs=%d oracle_read_pcs=%d jump_engine_sites=%d\n",
           visited_pcs, oracle_pcs, an->n_je_sites);
    printf("ram_bounds (joined I): const=%d bounded_2_255=%d unconstrained_256=%d bot=%d (total_bounded=%d/2048)\n",
           c_const, c_bounded, c_top, c_bot, c_const + c_bounded);

    if (an->n_je_sites > 0) {
        printf("jump_engine_sites:\n");
        for (int i = 0; i < an->n_je_sites; i++) {
            Val v = an->je_call_a_set[i];
            printf("  $%04X: A_count=%d min=%u max=%u",
                   an->je_call_sites[i], val_count(v), val_min(v), val_max(v));
            if (val_count(v) <= 24) {
                printf(" vals={");
                bool first = true;
                for (int x = 0; x < 256; x++) {
                    if (val_has(v, (uint8_t)x)) {
                        printf("%s%02X", first ? "" : ",", x);
                        first = false;
                    }
                }
                printf("}");
            }
            printf("\n");
        }
    }

    if (an->n_events > 0) {
        printf("diagnostics (%d):\n", an->n_events);
        for (int i = 0; i < an->n_events; i++) {
            const DiagEvent *e = &an->events[i];
            printf("  [%d] kind=%d pc=$%04X ctx=%u part=%u: %s | stack=",
                   i, e->kind, e->pc, e->ctx_id, e->part_id, e->detail);
            const CallCtx *c = &an->ctxs.items[e->ctx_id];
            for (int k = 0; k < c->depth; k++) printf("%s$%04X", k ? "->" : "", c->stack[k]);
            printf("\n");
        }
    }
}

int main(int argc, char **argv) {
    if (argc < 2) {
        fprintf(stderr,
            "Usage: %s ROM.nes [options]\n"
            "  --partition ADDR[,ADDR...]  RAM addresses (hex) to partition on\n"
            "  --entry-only                Only split partitions at idle loop (not live)\n"
            "  --call-depth K              Call-string depth (default 12)\n"
            "  --spec-x K                  Bounded concrete-X specialization (default 16)\n"
            "  --max-nodes N               Maximum CFG nodes (default 16384)\n"
            "  --stop-on-error             Abort on first diagnostic event\n"
            "  --verbose                   Verbose progress\n",
            argv[0]);
        return 2;
    }

    Analyser *an = (Analyser *)malloc(sizeof(Analyser));
    analyser_init(an);
    an->part_cfg.live = true;

    const char *rom_path = argv[1];
    for (int i = 2; i < argc; i++) {
        if (strcmp(argv[i], "--partition") == 0 && i + 1 < argc) {
            parse_part_addrs(argv[++i], &an->part_cfg);
        } else if (strcmp(argv[i], "--entry-only") == 0) {
            an->part_cfg.live = false;
        } else if (strcmp(argv[i], "--call-depth") == 0 && i + 1 < argc) {
            an->max_call_depth = atoi(argv[++i]);
        } else if (strcmp(argv[i], "--spec-x") == 0 && i + 1 < argc) {
            an->max_spec_x = atoi(argv[++i]);
        } else if (strcmp(argv[i], "--max-nodes") == 0 && i + 1 < argc) {
            an->max_nodes = (uint32_t)strtoul(argv[++i], NULL, 10);
        } else if (strcmp(argv[i], "--inspect-pc") == 0 && i + 1 < argc) {
            an->inspect_pc = (uint16_t)strtoul(argv[++i], NULL, 16);
        } else if (strcmp(argv[i], "--watch-ram") == 0 && i + 1 < argc) {
            an->watch_ram = (int32_t)(strtoul(argv[++i], NULL, 16) & 0x07FFu);
        } else if (strcmp(argv[i], "--init-ram") == 0 && i + 1 < argc) {
            an->init_ram_path = argv[++i];
        } else if (strcmp(argv[i], "--idle-pc") == 0 && i + 1 < argc) {
            an->init_idle_pc = (uint16_t)strtoul(argv[++i], NULL, 16);
        } else if (strcmp(argv[i], "--inspect-ram") == 0 && i + 1 < argc) {
            const char *p = argv[++i];
            an->n_inspect_ram = 0;
            while (*p && an->n_inspect_ram < 16) {
                char *end = NULL;
                unsigned long a = strtoul(p, &end, 16);
                if (end == p) break;
                an->inspect_ram[an->n_inspect_ram++] = (uint16_t)(a & 0x07FFu);
                p = end; if (*p == ',') p++;
            }
        } else if (strcmp(argv[i], "--write-cert") == 0 && i + 1 < argc) {
            an->cert_out_path = argv[++i];
        } else if (strcmp(argv[i], "--scope") == 0 && i + 1 < argc) {
            const char *p = argv[++i];
            an->n_scope = 0;
            while (*p && an->n_scope < CERT_MAX_SCOPE) {
                char *end = NULL;
                unsigned long a = strtoul(p, &end, 16);
                if (end == p || (*end != '=' && *end != '!')) break;
                uint8_t is_neq = (*end == '!') ? 1u : 0u;
                char *end2 = NULL;
                unsigned long v = strtoul(end + 1, &end2, 16);
                an->scope[an->n_scope].addr = (uint16_t)(a & 0x07FFu);
                an->scope[an->n_scope].val = (uint8_t)(v & 0xFFu);
                an->scope[an->n_scope].is_neq = is_neq;
                an->n_scope++;
                p = end2;
                if (*p == ',') p++;
            }
        } else if (strcmp(argv[i], "--query-writes") == 0 && i + 1 < argc) {
            parse_addr_mask(argv[++i], an->query_writes_mask);
            an->has_query_writes = true;
        } else if (strcmp(argv[i], "--query-reads") == 0 && i + 1 < argc) {
            parse_addr_mask(argv[++i], an->query_reads_mask);
            an->has_query_reads = true;
        } else if (strcmp(argv[i], "--query-cond") == 0 && i + 1 < argc) {
            const char *p = argv[++i];
            an->n_query_cond = 0;
            while (*p && an->n_query_cond < 16) {
                char *end = NULL;
                unsigned long a = strtoul(p, &end, 16);
                if (end == p) break;
                an->query_cond_addrs[an->n_query_cond++] = (uint16_t)(a & 0x07FFu);
                p = end; if (*p == ',') p++;
            }
        } else if (strcmp(argv[i], "--query-oracle") == 0) {
            an->query_oracle = true;
        } else if (strcmp(argv[i], "--dump-ram") == 0 && i + 1 < argc) {
            parse_addr_mask(argv[++i], an->dump_ram_mask);
            an->has_dump_ram = true;
        } else if (strcmp(argv[i], "--stop-on-error") == 0) {
            an->stop_on_error = true;
        } else if (strcmp(argv[i], "--verbose") == 0) {
            an->verbose = true;
        }
    }

    char err[256];
    if (!nrom_load(rom_path, &an->rom, err, sizeof(err))) {
        fprintf(stderr, "ROM error: %s\n", err);
        free(an);
        return 1;
    }

    struct timespec t0, t1;
    clock_gettime(CLOCK_MONOTONIC, &t0);
    run_fixpoint(an);
    clock_gettime(CLOCK_MONOTONIC, &t1);
    double elapsed = (double)(t1.tv_sec - t0.tv_sec) + (double)(t1.tv_nsec - t0.tv_nsec) * 1e-9;

    print_summary(an, elapsed);
    run_queries(an);
    int rc = (an->aborted || an->n_events > 0) ? 1 : 0;
    if (an->cert_out_path && rc == 0) {
        if (!write_certificate(an, an->cert_out_path)) {
            fprintf(stderr, "Failed to write certificate to %s\n", an->cert_out_path);
            rc = 1;
        } else {
            printf("cert_written: %s\n", an->cert_out_path);
        }
    }
    free(an);
    return rc;
}
