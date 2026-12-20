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

static bool ctx_val_has_ret(const CallCtx *c, uint16_t ret_pc) {
    for (int i = 0; i < c->depth; i++) {
        if (c->stack[i] == ret_pc) return true;
    }
    return false;
}

static void ctx_val_push(CallCtx *c, uint16_t ret_pc, int16_t tag, int max_depth) {
    if (max_depth <= 0) { memset(c, 0, sizeof(*c)); return; }
    for (int i = 0; i < c->depth; i++) {
        if (c->stack[i] == ret_pc) {
            c->depth = (uint8_t)(i + 1);
            c->tags[i] = tag;
            for (int j = c->depth; j < MAX_CALL_DEPTH; j++) { c->stack[j] = 0; c->tags[j] = 0; }
            return;
        }
    }
    int cap = max_depth < MAX_CALL_DEPTH ? max_depth : MAX_CALL_DEPTH;
    if (c->depth < cap) {
        c->stack[c->depth] = ret_pc;
        c->tags[c->depth] = tag;
        c->depth++;
    } else {
        memmove(&c->stack[0], &c->stack[1], (size_t)(cap - 1) * sizeof(uint16_t));
        memmove(&c->tags[0], &c->tags[1], (size_t)(cap - 1) * sizeof(int16_t));
        c->stack[cap - 1] = ret_pc;
        c->tags[cap - 1] = tag;
    }
}

static void ctx_val_pop(CallCtx *c, uint16_t ret_pc) {
    if (c->depth > 0 && c->stack[c->depth - 1] == ret_pc) {
        c->depth--;
        c->stack[c->depth] = 0;
        c->tags[c->depth] = 0;
        return;
    }
    for (int i = (int)c->depth - 1; i >= 0; i--) {
        if (c->stack[i] == ret_pc) {
            c->depth = (uint8_t)i;
            for (int j = c->depth; j < MAX_CALL_DEPTH; j++) { c->stack[j] = 0; c->tags[j] = 0; }
            return;
        }
    }
}

static uint32_t ctx_push(CtxTable *t, uint32_t parent_id, uint16_t ret_pc, int16_t tag, int max_depth) {
    if (max_depth <= 0) return 0;
    CallCtx c = t->items[parent_id];
    ctx_val_push(&c, ret_pc, tag, max_depth);
    return ctx_intern(t, &c);
}

static uint32_t ctx_pop(CtxTable *t, uint32_t ctx_id, uint16_t ret_pc) {
    CallCtx c = t->items[ctx_id];
    uint8_t old_d = c.depth;
    ctx_val_pop(&c, ret_pc);
    if (c.depth == old_d) return ctx_id;
    return ctx_intern(t, &c);
}

/* ---------------- Partitioning ---------------- */

#define MAX_PART_BYTES  24
#define MAX_PART_GUARDS 3

typedef struct {
    int      n;
    uint16_t addrs[MAX_PART_BYTES];
    bool     idle_only[MAX_PART_BYTES];
    uint8_t  n_guards[MAX_PART_BYTES];
    uint16_t guard_addr[MAX_PART_BYTES][MAX_PART_GUARDS];
    uint8_t  guard_val[MAX_PART_BYTES][MAX_PART_GUARDS];
    bool     live; /* true = track live partition values; false = entry-only */
} PartConfig;

static inline bool part_guard_holds(const PartConfig *cfg, int idx, const AbsState *st) {
    for (uint8_t g = 0; g < cfg->n_guards[idx]; g++) {
        uint8_t gv;
        if (!val_is_const(st->ram[cfg->guard_addr[idx][g]], &gv) ||
            gv != cfg->guard_val[idx][g]) {
            return false;
        }
    }
    return true;
}

typedef struct {
    uint8_t  vals[MAX_PART_BYTES];
    uint32_t valid_mask; /* bit i = 1 iff vals[i] is concrete */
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
    uint16_t ghost_tick; /* GHOST_NONE or 0..bound_n */
    uint16_t pad;        /* explicit zero padding for hash/memcmp */
} NodeKey;

/* Tracks how many spec_x variants exist for a base (pc, ghost_tick, ctx_id, part_id, spec_local). */
typedef struct {
    uint16_t pc;
    uint16_t ghost_tick;
    uint32_t ctx_id;
    uint32_t part_id;
    int16_t  spec_local;
    uint16_t pad;
} BaseKey;

_Static_assert(sizeof(CallCtx) == 2 + 4 * MAX_CALL_DEPTH, "CallCtx has implicit padding");
_Static_assert(MAX_PART_BYTES % 4 == 0 && sizeof(PartKey) == MAX_PART_BYTES + 4, "PartKey has implicit padding");
_Static_assert(sizeof(NodeKey) == 20, "NodeKey has implicit padding");
_Static_assert(sizeof(BaseKey) == 16, "BaseKey has implicit padding");

typedef struct {
    BaseKey  key;
    uint16_t count;
    bool     collapsed;
    uint32_t first_nodes[32]; /* node IDs created before collapse */
} SpecEntry;

typedef struct {
    NodeKey   key;
    bool      in_queue;
    bool      in_idle_queue;
    uint32_t  visit_count;
} Node;

#define BLOB_CHUNK_SZ  (16u * 1024u * 1024u)
#define STATE_CACHE_SZ 2048u

typedef struct {
    uint32_t page;
    uint32_t off;
    uint16_t len;
    uint16_t pad;
    uint64_t hash;
} RamChunkRef;

typedef struct {
    uint8_t    **pages;
    uint32_t     n_pages;
    uint32_t     cap_pages;
    uint32_t     cur_used;
    RamChunkRef *items;
    uint32_t     count;
    uint32_t     cap;
    int32_t     *ht;
    uint32_t     ht_mask;
} RamChunkTable;

static void rct_init(RamChunkTable *t) {
    memset(t, 0, sizeof(*t));
    t->cap = 4096u;
    t->items = (RamChunkRef *)malloc(t->cap * sizeof(RamChunkRef));
    t->ht_mask = 16383u;
    t->ht = (int32_t *)malloc((t->ht_mask + 1u) * sizeof(int32_t));
    memset(t->ht, 0xFF, (t->ht_mask + 1u) * sizeof(int32_t));
}

static void rct_rehash(RamChunkTable *t) {
    uint32_t nsz = (t->ht_mask + 1u) * 2u;
    free(t->ht);
    t->ht_mask = nsz - 1u;
    t->ht = (int32_t *)malloc(nsz * sizeof(int32_t));
    memset(t->ht, 0xFF, nsz * sizeof(int32_t));
    for (uint32_t i = 0; i < t->count; i++) {
        uint32_t s = (uint32_t)(t->items[i].hash & t->ht_mask);
        while (t->ht[s] != -1) s = (s + 1u) & t->ht_mask;
        t->ht[s] = (int32_t)i;
    }
}

static uint32_t rct_intern(RamChunkTable *t, const uint8_t *buf, uint16_t len) {
    if (t->count * 2u >= t->ht_mask) rct_rehash(t);
    uint64_t h = hash_bytes(buf, len);
    uint32_t s = (uint32_t)(h & t->ht_mask);
    while (t->ht[s] != -1) {
        uint32_t id = (uint32_t)t->ht[s];
        const RamChunkRef *r = &t->items[id];
        if (r->hash == h && r->len == len &&
            memcmp(t->pages[r->page] + r->off, buf, len) == 0) {
            return id;
        }
        s = (s + 1u) & t->ht_mask;
    }
    if (t->n_pages == 0 || t->cur_used + (uint32_t)len > BLOB_CHUNK_SZ) {
        if (t->n_pages == t->cap_pages) {
            t->cap_pages = t->cap_pages ? t->cap_pages * 2u : 64u;
            t->pages = (uint8_t **)realloc(t->pages, t->cap_pages * sizeof(uint8_t *));
        }
        t->pages[t->n_pages] = (uint8_t *)malloc(BLOB_CHUNK_SZ);
        t->n_pages++;
        t->cur_used = 0u;
    }
    if (t->count == t->cap) {
        t->cap *= 2u;
        t->items = (RamChunkRef *)realloc(t->items, t->cap * sizeof(RamChunkRef));
    }
    uint32_t id = t->count++;
    RamChunkRef *r = &t->items[id];
    r->page = t->n_pages - 1u;
    r->off  = t->cur_used;
    r->len  = len;
    r->pad  = 0u;
    r->hash = h;
    memcpy(t->pages[r->page] + r->off, buf, len);
    t->cur_used += (uint32_t)len;
    t->ht[s] = (int32_t)id;
    return id;
}

typedef struct {
    uint32_t ram_cid[CERT_RAM_CHUNKS];
    uint32_t meta_page;
    uint32_t meta_off;
    uint16_t meta_len;
    uint16_t meta_cap;
} BlobRef;

typedef struct {
    RamChunkTable ct;
    uint8_t     **meta_pages;
    uint32_t      n_meta_pages;
    uint32_t      cap_meta_pages;
    uint32_t      meta_cur_used;
    BlobRef      *refs;
    uint32_t      cap_refs;
    AbsState     *cache;
    uint32_t      cache_id[STATE_CACHE_SZ];
    bool          cache_dirty[STATE_CACHE_SZ];
    uint8_t       chunk_tmp[CERT_CHUNK_PACK_MAX];
    uint8_t       meta_tmp[CERT_META_PACK_MAX];
} StateStore;

static StateStore *store_create(void) {
    StateStore *s = (StateStore *)calloc(1, sizeof(StateStore));
    rct_init(&s->ct);
    s->cap_refs = 4096u;
    s->refs = (BlobRef *)calloc(s->cap_refs, sizeof(BlobRef));
    s->cache = (AbsState *)malloc(STATE_CACHE_SZ * sizeof(AbsState));
    for (uint32_t i = 0; i < STATE_CACHE_SZ; i++) s->cache_id[i] = UINT32_MAX;
    return s;
}

static void store_ensure_id(StateStore *s, uint32_t id) {
    if (id < s->cap_refs) return;
    uint32_t ncap = s->cap_refs;
    while (ncap <= id) ncap *= 2u;
    s->refs = (BlobRef *)realloc(s->refs, ncap * sizeof(BlobRef));
    memset(&s->refs[s->cap_refs], 0, (ncap - s->cap_refs) * sizeof(BlobRef));
    s->cap_refs = ncap;
}

static void store_pack_to_blob(StateStore *s, uint32_t id, const AbsState *st) {
    store_ensure_id(s, id);
    BlobRef *r = &s->refs[id];
    for (uint32_t c = 0; c < CERT_RAM_CHUNKS; c++) {
        uint32_t clen = cert_pack_chunk(s->chunk_tmp, CERT_CHUNK_PACK_MAX,
                                        &st->ram[c * CERT_CHUNK_BYTES]);
        if (clen == 0u || clen > 0xFFFFu) {
            fprintf(stderr, "Fatal: cert_pack_chunk overflow for node %u chunk %u\n", id, c);
            abort();
        }
        r->ram_cid[c] = rct_intern(&s->ct, s->chunk_tmp, (uint16_t)clen);
    }
    uint32_t mlen = cert_pack_meta(s->meta_tmp, CERT_META_PACK_MAX, st);
    if (mlen == 0u || mlen > 0xFFFFu) {
        fprintf(stderr, "Fatal: cert_pack_meta overflow for node %u\n", id);
        abort();
    }
    if (r->meta_cap >= mlen) {
        memcpy(s->meta_pages[r->meta_page] + r->meta_off, s->meta_tmp, mlen);
        r->meta_len = (uint16_t)mlen;
        return;
    }
    uint32_t alloc_cap = mlen + 32u;
    if (alloc_cap > 0xFFFFu) alloc_cap = mlen;
    if (s->n_meta_pages == 0 || s->meta_cur_used + alloc_cap > BLOB_CHUNK_SZ) {
        if (s->n_meta_pages == s->cap_meta_pages) {
            s->cap_meta_pages = s->cap_meta_pages ? s->cap_meta_pages * 2u : 64u;
            s->meta_pages = (uint8_t **)realloc(s->meta_pages, s->cap_meta_pages * sizeof(uint8_t *));
        }
        s->meta_pages[s->n_meta_pages] = (uint8_t *)malloc(BLOB_CHUNK_SZ);
        s->n_meta_pages++;
        s->meta_cur_used = 0u;
    }
    r->meta_page = s->n_meta_pages - 1u;
    r->meta_off  = s->meta_cur_used;
    r->meta_len  = (uint16_t)mlen;
    r->meta_cap  = (uint16_t)alloc_cap;
    memcpy(s->meta_pages[r->meta_page] + r->meta_off, s->meta_tmp, mlen);
    s->meta_cur_used += alloc_cap;
}

static AbsState *store_load(StateStore *s, uint32_t id) {
    uint32_t slot = id & (STATE_CACHE_SZ - 1u);
    if (s->cache_id[slot] == id) return &s->cache[slot];
    if (s->cache_id[slot] != UINT32_MAX && s->cache_dirty[slot]) {
        store_pack_to_blob(s, s->cache_id[slot], &s->cache[slot]);
        s->cache_dirty[slot] = false;
    }
    store_ensure_id(s, id);
    const BlobRef *r = &s->refs[id];
    if (r->meta_len == 0u) {
        abs_init_bot(&s->cache[slot]);
    } else {
        if (!cert_unpack_meta(s->meta_pages[r->meta_page] + r->meta_off,
                              r->meta_len, &s->cache[slot])) {
            fprintf(stderr, "Fatal: cert_unpack_meta corrupt for node %u\n", id);
            abort();
        }
        for (uint32_t c = 0; c < CERT_RAM_CHUNKS; c++) {
            const RamChunkRef *cr = &s->ct.items[r->ram_cid[c]];
            if (!cert_unpack_chunk(s->ct.pages[cr->page] + cr->off, cr->len,
                                   &s->cache[slot].ram[c * CERT_CHUNK_BYTES])) {
                fprintf(stderr, "Fatal: cert_unpack_chunk corrupt for node %u chunk %u\n", id, c);
                abort();
            }
        }
    }
    s->cache_id[slot] = id;
    s->cache_dirty[slot] = false;
    return &s->cache[slot];
}

static void store_copy(StateStore *s, uint32_t id, AbsState *out) {
    *out = *store_load(s, id);
}

static void store_set(StateStore *s, uint32_t id, const AbsState *src) {
    uint32_t slot = id & (STATE_CACHE_SZ - 1u);
    if (s->cache_id[slot] != id && s->cache_id[slot] != UINT32_MAX && s->cache_dirty[slot]) {
        store_pack_to_blob(s, s->cache_id[slot], &s->cache[slot]);
    }
    s->cache[slot] = *src;
    s->cache_id[slot] = id;
    s->cache_dirty[slot] = true;
}

static bool store_join(StateStore *s, uint32_t id, const AbsState *src) {
    AbsState *dst = store_load(s, id);
    if (abs_join(dst, src)) {
        s->cache_dirty[id & (STATE_CACHE_SZ - 1u)] = true;
        return true;
    }
    return false;
}

static bool store_subset_of(StateStore *s, const AbsState *a, uint32_t target_id) {
    return abs_subset(a, store_load(s, target_id));
}

static void store_flush_all(StateStore *s) {
    for (uint32_t i = 0; i < STATE_CACHE_SZ; i++) {
        if (s->cache_id[i] != UINT32_MAX && s->cache_dirty[i]) {
            store_pack_to_blob(s, s->cache_id[i], &s->cache[i]);
            s->cache_dirty[i] = false;
        }
    }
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
    EV_NODE_LIMIT,
    EV_GOAL_REACHED,
    EV_R1_PC_RANGE,
    EV_R1_IRQ_CLEAR,
    EV_R1_BRK,
    EV_R1_RMW_4016,
    EV_R1_DMC_ENABLE,
    EV_RANK_DROP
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
    bool     split_ram;    /* split ram[addr] into singletons upon entering win_lo */
} LocalSpecRule;

typedef struct {
    NromRom    rom;
    bool       is_je[32768];
    TableDispatchInfo je_info[32768];
    LocalSpecRule local_rules[128];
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
    const char *init_abs_path;
    uint8_t    seed_ram[2048];
    AbsState   seed_abs;
    uint32_t   seed_node_id;
    uint16_t   init_idle_pc;
    const char *cert_out_path;
    int        n_scope;
    CertScopeClause scope[CERT_MAX_SCOPE];
    uint16_t   bound_n;
    int        n_goal;
    CertScopeClause goal[CERT_MAX_SCOPE];
    uint8_t    n_rel_diff;
    CertRelDiff rel_diff[MAX_REL_DIFF];
    uint8_t    n_rel_bud;
    CertRelBudget rel_bud[MAX_REL_BUDGET];
    uint8_t    n_assume;
    CertAssumeClause assume[CERT_MAX_ASSUME];
    bool       has_rank;
    CertRankSpec rank;
    uint8_t    n_exit_kinds;
    CertExitKind exit_kinds[CERT_MAX_EXIT_KINDS];
    int        widen_thresh;
    bool       no_widen_mask[2048];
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

    StateStore *store;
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
    /* Idle worklist: binary min-heap ordered by (ghost_tick, part_id) so earlier
     * partitions (e.g. Title Screen) reach fixpoint before later ones (e.g. Demo). */
    uint32_t  *q_idle;
    uint32_t   qi_len;
    uint32_t   qi_cap;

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
        fprintf(stderr, "  [DIAG kind=%d pc=$%04X ctx=%u part=%u] %s",
                kind, pc, ctx_id, part_id, detail ? detail : "");
        if (part_id < an->parts.count && an->part_cfg.n > 0) {
            const PartKey *pk = &an->parts.items[part_id];
            fprintf(stderr, " | part={");
            bool first = true;
            for (int pi = 0; pi < an->part_cfg.n; pi++) {
                if (pk->valid_mask & (1u << pi)) {
                    fprintf(stderr, "%s$%04X=%02X", first ? "" : ",",
                            an->part_cfg.addrs[pi] & 0x07FFu, pk->vals[pi]);
                    first = false;
                }
            }
            fprintf(stderr, "}");
        }
        fprintf(stderr, "\n");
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
    an->store = store_create();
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
    an->qi_len = 0;
    an->q_idle = (uint32_t *)malloc(an->qi_cap * sizeof(uint32_t));
}

static inline uint64_t node_prio(const Analyser *an, uint32_t id) {
    const Node *nd = &an->nodes[id];
    uint32_t d = an->ctxs.items[nd->key.ctx_id].depth;
    if (d > MAX_CALL_DEPTH) d = MAX_CALL_DEPTH;
    uint32_t g = (nd->key.ghost_tick == GHOST_NONE) ? 0u : (uint32_t)nd->key.ghost_tick;
    if (an->has_rank) {
        g = (nd->key.ghost_tick == GHOST_NONE) ? 0u : (65535u - (uint32_t)nd->key.ghost_tick);
    }
    /* Lower key pops first: lower ghost_tick (or higher rank), deeper call depth, lower PC, then node id */
    return ((uint64_t)g << 48) | ((uint64_t)(MAX_CALL_DEPTH - d) << 43) |
           ((uint64_t)nd->key.pc << 27) | (uint64_t)(id & 0x07FFFFFFu);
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

static inline uint64_t idle_prio(const Analyser *an, uint32_t id) {
    const Node *nd = &an->nodes[id];
    if (an->has_rank) {
        uint32_t r = (nd->key.ghost_tick == GHOST_NONE) ? 0u : (uint32_t)nd->key.ghost_tick;
        return ((uint64_t)(65535u - r) << 32) |
               ((uint64_t)(nd->visit_count & 0xFFFFu) << 16) |
               (uint64_t)(nd->key.part_id & 0xFFFFu);
    }
    if (an->bound_n == 0) {
        return ((uint64_t)nd->visit_count << 32) | (uint64_t)nd->key.part_id;
    }
    uint32_t g = (nd->key.ghost_tick == GHOST_NONE) ? 0u : (uint32_t)nd->key.ghost_tick;
    return ((uint64_t)g << 32) | (uint64_t)nd->key.part_id;
}

static void q_idle_push(Analyser *an, uint32_t id) {
    if (an->nodes[id].in_idle_queue) return;
    if (an->qi_len == an->qi_cap) {
        an->qi_cap *= 2u;
        an->q_idle = (uint32_t *)realloc(an->q_idle, an->qi_cap * sizeof(uint32_t));
    }
    uint32_t i = an->qi_len++;
    uint64_t pi = idle_prio(an, id);
    while (i > 0) {
        uint32_t p = (i - 1u) >> 1;
        if (idle_prio(an, an->q_idle[p]) <= pi) break;
        an->q_idle[i] = an->q_idle[p];
        i = p;
    }
    an->q_idle[i] = id;
    an->nodes[id].in_idle_queue = true;
}

static bool q_idle_pop(Analyser *an, uint32_t *id_out) {
    if (an->qi_len == 0) return false;
    uint32_t top = an->q_idle[0];
    an->nodes[top].in_idle_queue = false;
    *id_out = top;
    uint32_t last = an->q_idle[--an->qi_len];
    if (an->qi_len > 0) {
        uint64_t pl = idle_prio(an, last);
        uint32_t i = 0;
        for (;;) {
            uint32_t l = (i << 1) + 1u;
            if (l >= an->qi_len) break;
            uint32_t best = l;
            uint64_t pb = idle_prio(an, an->q_idle[l]);
            uint32_t r = l + 1u;
            if (r < an->qi_len) {
                uint64_t pr = idle_prio(an, an->q_idle[r]);
                if (pr < pb) { best = r; pb = pr; }
            }
            if (pl <= pb) break;
            an->q_idle[i] = an->q_idle[best];
            i = best;
        }
        an->q_idle[i] = last;
    }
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
    store_ensure_id(an->store, id);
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

static bool pc_in_local_rule(const Analyser *an, uint16_t pc) {
    for (int ri = 0; ri < an->n_local_rules; ri++) {
        if (pc >= an->local_rules[ri].win_lo && pc <= an->local_rules[ri].jsr_pc) {
            return true;
        }
    }
    return false;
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
        if (r->split_ram) {
            uint8_t yv = 0;
            if (val_is_const(v, &zv)) {
                int yt = (pc > r->win_lo && val_is_const(st->y, &yv)) ? (int)(yv & 7u) : 0;
                return (int16_t)(500 + (int)zv * 8 + yt);
            }
            if (pc > r->win_lo && val_is_const(st->y, &yv)) return (int16_t)(3000 + (int)yv);
            return -1;
        }
        if (val_is_const(v, &zv) && zv <= r->max_val) {
            return (int16_t)zv;
        }
    }
    return -1;
}

static inline int16_t rank_box_tag(const CertRankSpec *rk, const AbsState *st) {
    if (rk->n_bytes <= 1) return -1;
    uint16_t h = 0;
    for (int i = 0; i < (int)rk->n_bytes - 1; i++) {
        Val v = st->ram[rk->addrs[i] & 0x07FFu];
        uint8_t mn = val_min(v);
        uint8_t is_c = (val_count(v) == 1) ? 1u : 0u;
        h = (uint16_t)(h * 37u + mn * 2u + is_c);
    }
    return (int16_t)(h & 0x7FFFu);
}

static void join_into_node(Analyser *an, uint16_t pc, uint32_t ctx_id,
                           uint32_t part_id, const AbsState *st, uint8_t idle_kind) {
    if (an->aborted || abs_is_bot(st)) return;
    if (pc < 0x8000u || pc > 0xFFFDu) {
        record_event(an, EV_R1_PC_RANGE, pc, ctx_id, part_id, "target PC outside R1 range ($8000..$FFFD)");
        if (an->stop_on_error) an->aborted = true;
        return;
    }
    bool is_idle_like = (idle_kind != 0u);
    if (is_idle_like && (st->p_can0 & FLAG_I) != 0 &&
        !(an->bound_n > 0 && st->ghost_tick == an->bound_n)) {
        record_event(an, EV_R1_IRQ_CLEAR, pc, ctx_id, part_id, "R1 violation: interrupt-disable flag I may be clear at idle/preempt");
        if (an->stop_on_error) { an->aborted = true; return; }
    }
    if (idle_kind == 2u) ctx_id = 0u;

    bool idle_rank_exit = (idle_kind == 1u && an->has_rank &&
                           cert_state_exits_scope(st, an->n_scope, an->scope));
    int16_t sloc = is_idle_like
        ? ((idle_kind == 1u && an->has_rank && !idle_rank_exit) ? rank_box_tag(&an->rank, st) : -1)
        : compute_local_spec(an, pc, st);
    /* Pre-dispatch separation: do not merge a branch carrying a concrete
     * dispatch index with a sibling path carrying other indices right before
     * a return-address table dispatch splits on A. */
    if (!is_idle_like && pc >= 0x8000u && nrom_read(&an->rom, pc) == 0x20u) {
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
    if (!is_idle_like && pc >= 0x8000u) {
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

    uint16_t gh = st->ghost_tick;
    if (is_idle_like && an->bound_n > 0 && gh > GHOST_PRE_START && gh < an->bound_n) {
        /* Sound subsumption into PRE_START (ghost=0): because γ(0) ⊇ γ(gh),
         * any post-Start idle/preempt state landing back in an existing PRE_START partition
         * can be soundly folded into the PRE_START node (re-queuing it if widened). */
        NodeKey pre_k = { pc, idle_kind, 0u, part_id, -1, -1, GHOST_PRE_START, 0u };
        int32_t pre_id = find_node(an, pre_k);
        if (pre_id >= 0) {
            if (store_subset_of(an->store, st, (uint32_t)pre_id)) return;
            AbsState s0 = *st;
            s0.ghost_tick = GHOST_PRE_START;
            if (store_join(an->store, (uint32_t)pre_id, &s0)) {
                q_idle_push(an, (uint32_t)pre_id);
                if (idle_kind == 2u) q_body_push(an, (uint32_t)pre_id);
            }
            return;
        }
    }

    int16_t sx = idle_rank_exit ? -2 : -1;
    if (!is_idle_like && an->max_spec_x > 0) {
        BaseKey bk = { pc, gh, ctx_id, part_id, sloc, 0u };
        SpecEntry *se = get_spec_entry(an, bk);
        uint8_t xc;
        if (!se->collapsed && val_is_const(st->x, &xc)) {
            NodeKey test_k = { pc, 0u, ctx_id, part_id, (int16_t)xc, sloc, gh, 0u };
            int32_t existing = find_node(an, test_k);
            if (existing != -1) {
                sx = (int16_t)xc;
            } else if ((int)se->count < an->max_spec_x && se->count < 32) {
                sx = (int16_t)xc;
                bool created = false;
                uint32_t nid = get_or_create_node(an, test_k, &created);
                if (nid == UINT32_MAX) return;
                if (created) se->first_nodes[se->count++] = nid;
                if (store_join(an->store, nid, st)) q_body_push(an, nid);
                return;
            } else {
                /* Overflowed spec_x budget: collapse all existing spec nodes to sx=-1 */
                se->collapsed = true;
                NodeKey ck = { pc, 0u, ctx_id, part_id, -1, sloc, gh, 0u };
                uint32_t cid = get_or_create_node(an, ck, NULL);
                if (cid == UINT32_MAX) return;
                bool ch = false;
                AbsState tmp;
                for (uint16_t i = 0; i < se->count; i++) {
                    store_copy(an->store, se->first_nodes[i], &tmp);
                    ch |= store_join(an->store, cid, &tmp);
                }
                ch |= store_join(an->store, cid, st);
                if (ch) q_body_push(an, cid);
                return;
            }
        } else if (!se->collapsed) {
            /* Non-constant X arrived at a previously specialized point: collapse cleanly */
            se->collapsed = true;
            NodeKey ck = { pc, 0u, ctx_id, part_id, -1, sloc, gh, 0u };
            uint32_t cid = get_or_create_node(an, ck, NULL);
            if (cid == UINT32_MAX) return;
            bool ch = false;
            AbsState tmp;
            for (uint16_t i = 0; i < se->count; i++) {
                store_copy(an->store, se->first_nodes[i], &tmp);
                ch |= store_join(an->store, cid, &tmp);
            }
            ch |= store_join(an->store, cid, st);
            if (ch) q_body_push(an, cid);
            return;
        }
    }

    NodeKey k = { pc, idle_kind, ctx_id, part_id, sx, sloc, gh, 0u };
    uint32_t id = get_or_create_node(an, k, NULL);
    if (id == UINT32_MAX) return;
    if (idle_kind == 1u && an->widen_thresh > 0 && an->nodes[id].visit_count >= 4) {
        const AbsState *old_st = store_load(an->store, id);
        if (old_st && !abs_is_bot(old_st)) {
            AbsState wid = *st;
            bool any_w = false;
            for (int a = 0; a < 2048; a++) {
                Val nv = val_join(old_st->ram[a], wid.ram[a]);
                bool has_even = ((nv.w[0] | nv.w[1] | nv.w[2] | nv.w[3]) & 0x5555555555555555ULL) != 0;
                bool has_odd  = ((nv.w[0] | nv.w[1] | nv.w[2] | nv.w[3]) & 0xAAAAAAAAAAAAAAAAULL) != 0;
                if (!val_eq(nv, old_st->ram[a]) && val_count(nv) >= an->widen_thresh &&
                    val_count(nv) < 256 && has_even && has_odd && !an->no_widen_mask[a]) {
                    bool protected_byte = false;
                    for (int pi = 0; pi < an->part_cfg.n; pi++)
                        if ((an->part_cfg.addrs[pi] & 0x07FFu) == (uint16_t)a) { protected_byte = true; break; }
                    for (int si = 0; !protected_byte && si < an->n_scope; si++)
                        if ((an->scope[si].addr & 0x07FFu) == (uint16_t)a) protected_byte = true;
                    for (int ai = 0; !protected_byte && ai < an->n_assume; ai++)
                        if ((an->assume[ai].addr & 0x07FFu) == (uint16_t)a) protected_byte = true;
                    if (!protected_byte && an->has_rank) {
                        for (int rki = 0; rki < an->rank.n_bytes; rki++)
                            if ((an->rank.addrs[rki] & 0x07FFu) == (uint16_t)a) protected_byte = true;
                    }
                    for (int ri = 0; !protected_byte && ri < an->n_rel_diff; ri++)
                        if (an->rel_diff[ri].addr_a == (uint16_t)a || an->rel_diff[ri].addr_b == (uint16_t)a) protected_byte = true;
                    for (int bi = 0; !protected_byte && bi < an->n_rel_bud; bi++)
                        if (an->rel_bud[bi].ctr_addr == (uint16_t)a ||
                            ((uint16_t)a >= an->rel_bud[bi].reg_lo && (uint16_t)a <= an->rel_bud[bi].reg_hi)) protected_byte = true;
                    if (!protected_byte) {
                        wid.ram[a] = val_top();
                        any_w = true;
                    }
                }
            }
            if (any_w) {
                if (store_join(an->store, id, &wid)) q_idle_push(an, id);
                return;
            }
        }
    }
    if (store_join(an->store, id, st)) {
        if (idle_kind == 1u) {
            if (an->bound_n > 0 && gh == an->bound_n) return; /* saturated sink */
            if (idle_rank_exit) return; /* exiting sink */
            q_idle_push(an, id);
        } else if (idle_kind == 2u) {
            if (an->bound_n > 0 && gh == an->bound_n) return; /* saturated sink */
            if (an->n_scope > 0 && cert_state_exits_scope(st, an->n_scope, an->scope)) return; /* exiting sink */
            q_body_push(an, id);
            q_idle_push(an, id);
        } else {
            q_body_push(an, id);
        }
    }
}

typedef struct {
    Analyser *an;
    uint16_t  pc;
    uint32_t  pid;
    uint16_t  src_rank;
} RankLeafCtx;

static void rank_box_join_cb(const AbsState *box, uint16_t rank_v, void *vctx) {
    RankLeafCtx *rc = (RankLeafCtx *)vctx;
    if (rc->an->aborted) return;
    AbsState b = *box;
    b.ghost_tick = rank_v;
    join_into_node(rc->an, rc->pc, 0, rc->pid, &b, 1u);
}

static void rank_scope_join_cb(const AbsState *piece, bool is_exit, void *vctx) {
    RankLeafCtx *rc = (RankLeafCtx *)vctx;
    Analyser *an = rc->an;
    if (an->aborted || abs_is_bot(piece)) return;
    if (is_exit) {
        AbsState ex = *piece;
        ex.ghost_tick = rc->src_rank;
        join_into_node(an, rc->pc, 0, rc->pid, &ex, 1u);
        return;
    }
    uint32_t rmin = 0, rmax = 0;
    if (!cert_rank_bounds(&an->rank, piece, &rmin, &rmax)) return;
    if (rc->src_rank != GHOST_NONE) {
        uint32_t min_ok = (rc->src_rank > 0u) ? (uint32_t)(rc->src_rank - 1u) : 0u;
        if (rmin < min_ok) {
            char buf[128];
            snprintf(buf, sizeof(buf), "rank drop: src_r=%u -> post_r=[%u..%u] (min_ok=%u, D=%u)",
                     rc->src_rank, rmin, rmax, min_ok, an->rank.divisor);
            record_event(an, EV_RANK_DROP, rc->pc, 0, rc->pid, buf);
            if (an->stop_on_error) { an->aborted = true; return; }
        }
    }
    cert_split_state_by_rank(piece, &an->rank, rank_box_join_cb, rc);
}

static void rank_join_idle_leaf(Analyser *an, uint16_t pc, uint32_t pid, const AbsState *st) {
    AbsState tmp = *st;
    RankLeafCtx rc = { an, pc, pid, st->ghost_tick };
    cert_split_state_by_scope_rec(&tmp, an->n_scope, an->scope, 0, rank_scope_join_cb, &rc);
}

/* Recursively split state over configured partition RAM bytes and join into target */
static void split_and_join_rec(Analyser *an, uint16_t pc, uint32_t ctx_id,
                               AbsState *st, int idx, PartKey *pk,
                               const PartKey *base_pk, uint8_t idle_kind) {
    if (an->aborted) return;
    if (idx == an->part_cfg.n) {
        uint32_t pid = part_intern(&an->parts, pk);
        if (idle_kind == 1u && an->has_rank) {
            rank_join_idle_leaf(an, pc, pid, st);
        } else {
            join_into_node(an, pc, ctx_id, pid, st, idle_kind);
        }
        return;
    }
    if (idle_kind == 0u && an->part_cfg.idle_only[idx]) {
        if (base_pk && (base_pk->valid_mask & (1u << idx)) &&
            part_guard_holds(&an->part_cfg, idx, st)) {
            pk->vals[idx] = base_pk->vals[idx];
            pk->valid_mask |= (uint32_t)(1u << idx);
        } else {
            pk->vals[idx] = 0;
            pk->valid_mask &= ~(uint32_t)(1u << idx);
        }
        split_and_join_rec(an, pc, ctx_id, st, idx + 1, pk, base_pk, idle_kind);
        return;
    }
    if (!part_guard_holds(&an->part_cfg, idx, st)) {
        pk->vals[idx] = 0;
        pk->valid_mask &= ~(uint32_t)(1u << idx);
        split_and_join_rec(an, pc, ctx_id, st, idx + 1, pk, base_pk, idle_kind);
        return;
    }
    uint16_t raw = an->part_cfg.addrs[idx];
    uint16_t addr = raw & 0x07FFu;
    bool is_pred = (raw & CERT_SPLIT_PRED_BIT) != 0;
    uint8_t mod_bits = (uint8_t)((raw & CERT_SPLIT_MOD_MASK) >> CERT_SPLIT_MOD_SHIFT);
    Val saved = st->ram[addr];
    int cnt = val_count(saved);
    if (cnt == 0) return;
    if (mod_bits >= 1u && mod_bits <= 4u) {
        pk->valid_mask |= (uint32_t)(1u << idx);
        int n_rem = 1 << mod_bits;
        for (int rem = 0; rem < n_rem; rem++) {
            Val piece = val_meet(saved, cert_mod_mask_val(mod_bits, (uint8_t)rem));
            if (val_is_bot(piece)) continue;
            pk->vals[idx] = (uint8_t)rem;
            st->ram[addr] = piece;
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
                split_and_join_rec(an, pc, ctx_id, st, idx + 1, pk, base_pk, idle_kind);
            }
            for (int r = 0; r < 3; r++) {
                if (ref_r[r]) *abs_reg_ptr(st, r) = saved_r[r];
            }
        }
        st->ram[addr] = saved;
        return;
    }
    if (is_pred) {
        pk->valid_mask |= (uint32_t)(1u << idx);
        Val parts[2] = {
            val_meet(saved, val_const(0)),
            val_meet(saved, val_range(1, 255))
        };
        for (int k = 0; k < 2; k++) {
            if (val_is_bot(parts[k])) continue;
            pk->vals[idx] = (uint8_t)k;
            st->ram[addr] = parts[k];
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
                split_and_join_rec(an, pc, ctx_id, st, idx + 1, pk, base_pk, idle_kind);
            }
            for (int r = 0; r < 3; r++) {
                if (ref_r[r]) *abs_reg_ptr(st, r) = saved_r[r];
            }
        }
        st->ram[addr] = saved;
        return;
    }
    if (cnt > 32) {
        /* Too wide to split completely; keep unsplit (valid_mask bit = 0) */
        pk->vals[idx] = 0;
        pk->valid_mask &= ~(uint32_t)(1u << idx);
        split_and_join_rec(an, pc, ctx_id, st, idx + 1, pk, base_pk, idle_kind);
        return;
    }
    pk->valid_mask |= (uint32_t)(1u << idx);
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
                split_and_join_rec(an, pc, ctx_id, st, idx + 1, pk, base_pk, idle_kind);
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
                        uint8_t idle_kind) {
    if (an->aborted || abs_is_bot(st)) return;
    if (idle_kind != 0u && an->bound_n > 0 && st->ghost_tick == an->bound_n) {
        /* Collapse all saturated idle/preempt states into a single sink node (part_id = 0) */
        join_into_node(an, pc, 0, 0, st, idle_kind);
        return;
    }
    if (an->part_cfg.n > 0 && (force_split || (an->part_cfg.live && !st->in_reset))) {
        AbsState tmp = *st;
        PartKey pk;
        memset(&pk, 0, sizeof(pk));
        const PartKey *base_pk = (idle_kind != 0u) ? NULL : &an->parts.items[cur_part_id];
        split_and_join_rec(an, pc, ctx_id, &tmp, 0, &pk, base_pk, idle_kind);
    } else if (idle_kind == 1u && an->has_rank) {
        rank_join_idle_leaf(an, pc, cur_part_id, st);
    } else {
        join_into_node(an, pc, ctx_id, cur_part_id, st, idle_kind);
    }
}

/* Pre-scan ROM for return-address table dispatch patterns (completely generic) */
static void scan_table_dispatchers(Analyser *an) {
    int found = 0;
    for (uint32_t off = 0; off < 32768u; off++) {
        uint16_t addr = (uint16_t)(0x8000u + off);
        TableDispatchInfo info;
        if (nrom_is_table_dispatch(&an->rom, addr, &info)) {
            an->is_je[off] = true;
            an->je_info[off] = info;
            found++;
            if (an->verbose) {
                fprintf(stderr, "Detected table dispatcher at $%04X (jmp_pc=$%04X ret_zp=$%02X dst_zp=$%02X len=%u)\n",
                        info.entry, info.jmp_pc, info.ret_zp, info.dst_zp, info.instr_count);
            }
        }
    }
    /* Also detect local ZP offset pattern `ADC zp; JSR dispatch` to keep
     * correlated offset/base values separate across branches feeding dispatch. */
    for (uint32_t off = 2; off + 3 <= 32768u; off++) {
        if (an->rom.prg[off] == 0x20u) {
            uint16_t tgt = (uint16_t)(an->rom.prg[off + 1] | ((uint16_t)an->rom.prg[off + 2] << 8));
            if (tgt >= 0x8000u && an->is_je[tgt - 0x8000u]) {
                if (an->rom.prg[off - 2] == 0x65u && an->n_local_rules < 128) {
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
                        fprintf(stderr, "Detected dispatch ADC-zp correlation at $%04X (zp=$%02X)\n",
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
            an->rom.prg[off + 3] >= 0x80u && an->n_local_rules < 128) {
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
    /* Detect small counted Y countdown loops `DEY; (BPL|BNE) back_target` (Y <= 15) */
    for (uint32_t off = 0; off + 3 <= 32768u; off++) {
        if (an->rom.prg[off] == 0x88u &&
            (an->rom.prg[off + 1] == 0x10u || an->rom.prg[off + 1] == 0xD0u) &&
            an->rom.prg[off + 2] >= 0x80u && an->n_local_rules < 128) {
            uint16_t pc = (uint16_t)(0x8000u + off);
            uint16_t tgt = (uint16_t)(pc + 3u + (int8_t)an->rom.prg[off + 2]);
            if (tgt >= 0x8000u && tgt < pc && (pc - tgt) < 128u) {
                LocalSpecRule *r = &an->local_rules[an->n_local_rules++];
                r->win_lo = tgt;
                r->jsr_pc = (uint16_t)(pc + 3u);
                r->addr = 0xFFFFu; /* specialize on Y */
                r->max_val = 15u;
                if (an->verbose) {
                    fprintf(stderr, "Detected DEY-BPL/BNE loop [$%04X..$%04X] (Y <= 15)\n",
                            r->win_lo, r->jsr_pc);
                }
            }
        }
    }
    /* Detect small counted Y loops `INY; CPY #k; BCC/BNE back_target` (k <= 32) */
    for (uint32_t off = 0; off + 5 <= 32768u; off++) {
        if (an->rom.prg[off] == 0xC8u && an->rom.prg[off + 1] == 0xC0u &&
            an->rom.prg[off + 2] <= 32u &&
            (an->rom.prg[off + 3] == 0x90u || an->rom.prg[off + 3] == 0xD0u) &&
            an->rom.prg[off + 4] >= 0x80u && an->n_local_rules < 128) {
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
            an->n_local_rules < 128) {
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
            an->rom.prg[off + 4] >= 0x80u && an->n_local_rules < 128) {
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
            an->rom.prg[off + 4] >= 0x80u && an->n_local_rules < 128) {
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
            an->n_local_rules < 128) {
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
        if (br_off == 0 || an->n_local_rules >= 128) continue;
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
    /* Detect paired constant-offset updates to a configured RelDiff(a, b) pair:
     *   LDY $src ... TYA ... ADC a; STA a ... ADC b; STA b (within 44 bytes).
     * Splitting $src locally over that short window preserves RelDiff(a - b) exactly
     * without adding $src to the global partition. */
    for (int ri = 0; ri < an->n_rel_diff && an->n_local_rules < 128; ri++) {
        uint16_t ra = an->rel_diff[ri].addr_a & 0x07FFu;
        uint16_t rb = an->rel_diff[ri].addr_b & 0x07FFu;
        if (ra == rb) continue;
        for (uint32_t off = 0; off + 15 <= 32768u && an->n_local_rules < 128; off++) {
            uint8_t op = an->rom.prg[off];
            uint16_t src = 0xFFFFu;
            uint32_t scan_lo = 0;
            if (op == 0xACu && off + 3 <= 32768u) {
                src = (uint16_t)(an->rom.prg[off + 1] | ((uint16_t)an->rom.prg[off + 2] << 8));
                scan_lo = off + 3;
            } else if (op == 0xA4u && off + 2 <= 32768u) {
                src = an->rom.prg[off + 1];
                scan_lo = off + 2;
            } else {
                continue;
            }
            if (src >= 0x0800u || src == ra || src == rb) continue;
            uint32_t scan_hi = (off + 44u < 32768u) ? (off + 44u) : 32768u;
            uint32_t end_a = 0, end_b = 0;
            for (uint32_t k = scan_lo; k + 4 <= scan_hi; k++) {
                if (k + 6 <= scan_hi && an->rom.prg[k] == 0x6Du && an->rom.prg[k + 3] == 0x8Du) {
                    uint16_t a1 = (uint16_t)(an->rom.prg[k + 1] | ((uint16_t)an->rom.prg[k + 2] << 8));
                    uint16_t a2 = (uint16_t)(an->rom.prg[k + 4] | ((uint16_t)an->rom.prg[k + 5] << 8));
                    if (a1 == a2 && a1 < 0x2000u) {
                        uint16_t rm = a1 & 0x07FFu;
                        if (rm == ra) end_a = k + 6;
                        if (rm == rb) end_b = k + 6;
                    }
                } else if (an->rom.prg[k] == 0x65u && an->rom.prg[k + 2] == 0x85u) {
                    uint16_t a1 = an->rom.prg[k + 1];
                    if (a1 == an->rom.prg[k + 3]) {
                        if (a1 == ra) end_a = k + 4;
                        if (a1 == rb) end_b = k + 4;
                    }
                }
            }
            if (end_a && end_b) {
                uint32_t end_off = (end_a > end_b) ? end_a : end_b;
                uint16_t wlo = (uint16_t)(0x8000u + off);
                uint16_t whi = (uint16_t)(0x8000u + end_off - 1u);
                /* Keep only the outermost window for the same end PC */
                bool covered = false;
                for (int ek = 0; ek < an->n_local_rules; ek++) {
                    if (an->local_rules[ek].split_ram && an->local_rules[ek].jsr_pc == whi) {
                        covered = true; break;
                    }
                }
                if (covered) continue;
                LocalSpecRule *r = &an->local_rules[an->n_local_rules++];
                memset(r, 0, sizeof(*r));
                r->win_lo = wlo;
                r->jsr_pc = whi;
                r->addr = src;
                r->max_val = 255u;
                r->split_ram = true;
                an->is_leader[off] = true;
                if (an->verbose) {
                    fprintf(stderr, "Detected RelDiff paired-add window [$%04X..$%04X] (split $%04X for $%04X-$%04X)\n",
                            wlo, whi, src, ra, rb);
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

    AbsState st_a = *next_st;
    if (an->n_assume > 0 && !cert_apply_assume(&st_a, an->n_assume, an->assume)) return;
    next_st = &st_a;

    /* Detect idle loop: JMP self with NMI enabled during Reset */
    if (ec->op == OP_JMP && next_pc == ec->from_pc && next_st->in_reset &&
        next_st->nmi_en == 2) {
        AbsState idle_st = *next_st;
        abs_normalize_idle(&idle_st);
        if (!an->idle_found) {
            an->idle_found = true;
            an->idle_pc = next_pc;
            if (an->verbose) {
                fprintf(stderr, "Detected idle loop at $%04X\n", next_pc);
            }
        }
        route_state(an, next_pc, 0, ec->part_id, &idle_st, true, 1u);
        return;
    }

    /* Finding 3: non-reset JMP self with NMI enabled is an illegal dead body loop */
    if (!ec->is_je_call && ec->op == OP_JMP && next_pc == ec->from_pc &&
        !next_st->in_reset && (next_st->nmi_en & 2u) != 0) {
        record_event(an, EV_SIDE_COND, ec->from_pc, ec->ctx_id, ec->part_id,
                     "non-idle self-loop with NMI enabled (handler exited without RTI)");
        if (an->stop_on_error) an->aborted = true;
        return;
    }

    if (ec->op == OP_RTI) {
        if (an->idle_found && next_pc == an->idle_pc) {
            AbsState idle_st = *next_st;
            abs_normalize_idle(&idle_st);
            route_state(an, next_pc, 0, ec->part_id, &idle_st, true, 1u);
            return;
        }
        /* RTI returning to a non-idle PC (e.g. mid-reset preempted PC): preemptable node */
        AbsState pre_st = *next_st;
        abs_normalize_preempt(&pre_st);
        route_state(an, next_pc, 0, ec->part_id, &pre_st, true, 2u);
        return;
    }

    /* Finding 4: reset transition landing at uninhibited NMI-enabled PC -> preemptable node */
    if (next_st->in_reset && (next_st->nmi_en & 2u) != 0 && !next_st->nmi_inhibit &&
        !(next_pc >= 0x8000u && nrom_read(&an->rom, next_pc) == 0x4Cu &&
          (uint16_t)(nrom_read(&an->rom, (uint16_t)(next_pc + 1u)) |
                     ((uint16_t)nrom_read(&an->rom, (uint16_t)(next_pc + 2u)) << 8)) == next_pc)) {
        AbsState pre_st = *next_st;
        abs_normalize_preempt(&pre_st);
        route_state(an, next_pc, 0, ec->part_id, &pre_st, true, 2u);
        return;
    }

    uint32_t next_ctx = ec->ctx_id;
    if (ec->op == OP_JSR && !ec->is_je_call) {
        uint16_t ret_pc = (uint16_t)(ec->from_pc + 3u);
        int16_t tag = compute_local_spec(an, ec->from_pc, next_st);
        next_ctx = ctx_push(&an->ctxs, ec->ctx_id, ret_pc, tag, an->max_call_depth);
    } else if (ec->op == OP_RTS) {
        next_ctx = ctx_pop(&an->ctxs, ec->ctx_id, next_pc);
    }

    route_state(an, next_pc, next_ctx, ec->part_id, next_st, false, 0u);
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
    if (d->r1_pc_range) {
        snprintf(buf, sizeof(buf), "R1 violation: pc=$%04X outside $8000..$FFFD", pc);
        record_event(an, EV_R1_PC_RANGE, pc, ctx_id, part_id, buf);
        if (an->stop_on_error) an->aborted = true;
    }
    if (d->r1_irq_clear) {
        snprintf(buf, sizeof(buf), "R1 violation: interrupt-disable flag I may be clear (p_can0=$%02X)", st->p_can0);
        record_event(an, EV_R1_IRQ_CLEAR, pc, ctx_id, part_id, buf);
        if (an->stop_on_error) an->aborted = true;
    }
    if (d->r1_brk) {
        snprintf(buf, sizeof(buf), "R1 violation: BRK instruction executed");
        record_event(an, EV_R1_BRK, pc, ctx_id, part_id, buf);
        if (an->stop_on_error) an->aborted = true;
    }
    if (d->r1_rmw_4016) {
        snprintf(buf, sizeof(buf), "R1 violation: RMW instruction targeting $4016");
        record_event(an, EV_R1_RMW_4016, pc, ctx_id, part_id, buf);
        if (an->stop_on_error) an->aborted = true;
    }
    if (d->r1_dmc_enable) {
        snprintf(buf, sizeof(buf), "DmcSilentAt violation: write to $4015 with bit 4 possibly set");
        record_event(an, EV_R1_DMC_ENABLE, pc, ctx_id, part_id, buf);
        if (an->stop_on_error) an->aborted = true;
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

typedef struct {
    Analyser *an;
    uint32_t  ctx_id;
    uint32_t  part_id;
} VsaDispatchChkCtx;

static bool vsa_dispatch_state_cb(uint16_t pc, const AbsState *st, void *vctx) {
    VsaDispatchChkCtx *dc = (VsaDispatchChkCtx *)vctx;
    Analyser *an = dc->an;
    if (pc < 0x8000u || pc > 0xFFFDu) {
        record_event(an, EV_R1_PC_RANGE, pc, dc->ctx_id, dc->part_id, "R1 violation inside table dispatch");
        if (an->stop_on_error) { an->aborted = true; return false; }
    }
    if ((st->p_can0 & FLAG_I) != 0) {
        record_event(an, EV_R1_IRQ_CLEAR, pc, dc->ctx_id, dc->part_id, "R1 I flag clear inside table dispatch");
        if (an->stop_on_error) { an->aborted = true; return false; }
    }
    if (an->bound_n > 0 && st->ghost_tick < an->bound_n &&
        cert_state_can_match_goal(st, an->n_goal, an->goal)) {
        char buf[128];
        snprintf(buf, sizeof(buf), "goal reachable inside table dispatch at pc=$%04X ghost_tick=%u (< bound_n=%u)",
                 pc, st->ghost_tick, an->bound_n);
        record_event(an, EV_GOAL_REACHED, pc, dc->ctx_id, dc->part_id, buf);
        if (an->stop_on_error) { an->aborted = true; return false; }
    }
    return true;
}

/* Process one node from the body worklist: step straight-line until a control-flow
 * instruction or another CFG leader. */
static void process_body_node(Analyser *an, uint32_t node_id) {
    Node *nd = &an->nodes[node_id];
    nd->visit_count++;
    an->total_block_pops++;

    uint16_t pc = nd->key.pc;
    uint32_t ctx_id = nd->key.ctx_id;
    CallCtx local_ctx = an->ctxs.items[ctx_id];
    bool local_ctx_dirty = false;
    uint32_t part_id = nd->key.part_id;
    AbsState cur;
    store_copy(an->store, node_id, &cur);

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

    for (int step = 0; step < 32768 && !an->aborted; step++) {
        if (an->n_assume > 0 && !cert_apply_assume(&cur, an->n_assume, an->assume)) return;
        if (pc < 0x8000u || pc > 0xFFFDu) {
            if (local_ctx_dirty) { ctx_id = ctx_intern(&an->ctxs, &local_ctx); local_ctx_dirty = false; }
            record_event(an, EV_R1_PC_RANGE, pc, ctx_id, part_id, "R1 violation: pc outside $8000..$FFFD");
            if (an->stop_on_error) an->aborted = true;
            return;
        }
        if ((cur.p_can0 & FLAG_I) != 0) {
            if (local_ctx_dirty) { ctx_id = ctx_intern(&an->ctxs, &local_ctx); local_ctx_dirty = false; }
            record_event(an, EV_R1_IRQ_CLEAR, pc, ctx_id, part_id, "R1 violation: interrupt-disable flag I may be clear");
            if (an->stop_on_error) { an->aborted = true; return; }
        }
        if (an->bound_n > 0 && cur.ghost_tick < an->bound_n &&
            cert_state_can_match_goal(&cur, an->n_goal, an->goal)) {
            if (local_ctx_dirty) { ctx_id = ctx_intern(&an->ctxs, &local_ctx); local_ctx_dirty = false; }
            char buf[128];
            snprintf(buf, sizeof(buf), "goal reachable mid-step at pc=$%04X ghost_tick=%u (< bound_n=%u)",
                     pc, cur.ghost_tick, an->bound_n);
            record_event(an, EV_GOAL_REACHED, pc, ctx_id, part_id, buf);
            if (an->stop_on_error) { an->aborted = true; return; }
        }
        an->pc_visited[pc - 0x8000u] = true;
        if (!cur.in_reset) {
            for (int ri = 0; ri < an->n_local_rules; ri++) {
                if (an->local_rules[ri].split_ram && an->local_rules[ri].win_lo == pc) {
                    uint16_t sa = an->local_rules[ri].addr;
                    Val sv = cur.ram[sa];
                    int sc = val_count(sv);
                    if (sc > 1 && sc <= 32) {
                        if (local_ctx_dirty) { ctx_id = ctx_intern(&an->ctxs, &local_ctx); local_ctx_dirty = false; }
                        for (int w = 0; w < 4; w++) {
                            uint64_t m = sv.w[w];
                            while (m) {
                                int b = __builtin_ctzll(m); m &= m - 1;
                                AbsState sub = cur;
                                sub.ram[sa] = val_const((uint8_t)((w << 6) | b));
                                for (int r = 0; r < 3; r++) {
                                    if (sub.prov.reg_alias[r] == (int16_t)sa) {
                                        Val *rp = abs_reg_ptr(&sub, r);
                                        *rp = val_meet(*rp, val_rotl(sub.ram[sa], sub.prov.reg_alias_off[r]));
                                    }
                                }
                                if (!abs_is_bot(&sub)) {
                                    route_state(an, pc, ctx_id, part_id, &sub, false, false);
                                }
                            }
                        }
                        return;
                    }
                    break;
                }
            }
        }
        uint8_t opcode = nrom_read(&an->rom, pc);
        InstrInfo inf = CPU6502_TABLE[opcode];
        /* Finding 4: stop straight-line in reset as soon as NMI is enabled & uninhibited */
        if (step > 0 && cur.in_reset && (cur.nmi_en & 2u) != 0 && !cur.nmi_inhibit &&
            !(opcode == 0x4Cu &&
              (uint16_t)(nrom_read(&an->rom, (uint16_t)(pc + 1u)) |
                         ((uint16_t)nrom_read(&an->rom, (uint16_t)(pc + 2u)) << 8)) == pc)) {
            AbsState pre_st = cur;
            abs_normalize_preempt(&pre_st);
            route_state(an, pc, 0, part_id, &pre_st, true, 2u);
            return;
        }
        an->total_instr_steps++;

        /* Check for table dispatch JSR */
        if (inf.op == OP_JSR) {
            uint16_t tgt = (uint16_t)(nrom_read(&an->rom, (uint16_t)(pc + 1u)) |
                                      ((uint16_t)nrom_read(&an->rom, (uint16_t)(pc + 2u)) << 8));
            if (tgt >= 0x8000u && an->is_je[tgt - 0x8000u]) {
                if (local_ctx_dirty) { ctx_id = ctx_intern(&an->ctxs, &local_ctx); local_ctx_dirty = false; }
                record_je_site(an, pc, cur.a);
                if (val_count(cur.a) > 64) {
                    char buf[128];
                    snprintf(buf, sizeof(buf), "Table dispatch index A wide: count=%d range=[%u..%u]",
                             val_count(cur.a), val_min(cur.a), val_max(cur.a));
                    record_event(an, EV_JE_WIDE_INDEX, pc, ctx_id, part_id, buf);
                }
                EmitCtx ec = { an, pc, ctx_id, part_id, OP_JSR, true, false, false, 0 };
                VsaDispatchChkCtx dchk = { an, ctx_id, part_id };
                StepDiag d;
                abs_step_table_dispatch_ex(&cur, &an->rom, pc, &an->je_info[tgt - 0x8000u],
                                           step_emit_cb, &ec, vsa_dispatch_state_cb, &dchk, &d);
                check_diag(an, pc, ctx_id, part_id, &d, &cur);
                return;
            }
            /* Inline non-dispatch JSR straight-line when target is not a CFG leader,
             * outside local-specialization windows, and non-recursive. */
            uint16_t ret_pc = (uint16_t)(pc + 3u);
            if (!cur.in_reset && tgt >= 0x8000u && !an->is_leader[tgt - 0x8000u] &&
                step < 4096 && !pc_in_local_rule(an, pc) && !pc_in_local_rule(an, tgt) &&
                !ctx_val_has_ret(&local_ctx, ret_pc)) {
                EmitCtx ec = { an, pc, ctx_id, part_id, OP_JSR, false, true, false, 0 };
                StepDiag d;
                abs_step_instr(&cur, &an->rom, pc, step_emit_cb, &ec, &d);
                check_diag(an, pc, ctx_id, part_id, &d, &cur);
                if (!ec.has_single) return;
                ctx_val_push(&local_ctx, ret_pc, -1, an->max_call_depth);
                local_ctx_dirty = true;
                pc = ec.single_pc;
                continue;
            }
        }

        /* Inline forward absolute JMP when target is not a CFG leader or local-spec window */
        if (inf.op == OP_JMP && inf.mode == AM_JMP_ABS && !cur.in_reset &&
            !cur.nmi_inhibit && !(cur.nmi_disabled && (cur.nmi_en & 2u)) && step < 4096) {
            uint16_t tgt = (uint16_t)(nrom_read(&an->rom, (uint16_t)(pc + 1u)) |
                                      ((uint16_t)nrom_read(&an->rom, (uint16_t)(pc + 2u)) << 8));
            if (tgt >= 0x8000u && tgt > pc && !an->is_leader[tgt - 0x8000u] &&
                !pc_in_local_rule(an, pc) && !pc_in_local_rule(an, tgt) &&
                nrom_read(&an->rom, tgt) != 0x20u) {
                pc = tgt;
                continue;
            }
        }

        /* Inline concrete singleton RTS when return PC is not a CFG leader, branch, or local-spec */
        if (inf.op == OP_RTS && !cur.in_reset && step < 4096) {
            uint8_t sv, lo, hi;
            if (val_is_const(cur.s, &sv) &&
                val_is_const(cur.ram[0x0100u | (uint8_t)(sv + 1u)], &lo) &&
                val_is_const(cur.ram[0x0100u | (uint8_t)(sv + 2u)], &hi)) {
                uint16_t ret_pc = (uint16_t)((uint16_t)(lo | ((uint16_t)hi << 8)) + 1u);
                if (ret_pc >= 0x8000u && !an->is_leader[ret_pc - 0x8000u] &&
                    !pc_in_local_rule(an, pc) && !pc_in_local_rule(an, ret_pc) &&
                    CPU6502_TABLE[nrom_read(&an->rom, ret_pc)].mode != AM_REL &&
                    nrom_read(&an->rom, ret_pc) != 0x20u) {
                    EmitCtx ec = { an, pc, ctx_id, part_id, OP_RTS, false, true, false, 0 };
                    StepDiag d;
                    abs_step_instr(&cur, &an->rom, pc, step_emit_cb, &ec, &d);
                    check_diag(an, pc, ctx_id, part_id, &d, &cur);
                    if (!ec.has_single) return;
                    ctx_val_pop(&local_ctx, ret_pc);
                    local_ctx_dirty = true;
                    pc = ec.single_pc;
                    continue;
                }
            }
        }

        /* Deterministic conditional branch: if only one direction is feasible by the
         * tested flag bit, refine in-place and continue straight-line (strong-updates
         * concrete counted loops like memset and buffer copies cleanly). */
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
                if (!cur.in_reset && cur.nmi_disabled && (cur.nmi_en & 2u) != 0) {
                    if (local_ctx_dirty) { ctx_id = ctx_intern(&an->ctxs, &local_ctx); local_ctx_dirty = false; }
                    record_event(an, EV_SIDE_COND, pc, ctx_id, part_id, "branch after NMI re-enable (must be RTI)");
                    if (an->stop_on_error) an->aborted = true;
                    return;
                }
                cur.nmi_inhibit = 0;
                uint8_t rel = nrom_read(&an->rom, (uint16_t)(pc + 1u));
                uint16_t fall_pc = (uint16_t)(pc + 2u);
                uint16_t next_pc = can_take ? (uint16_t)(fall_pc + (int8_t)rel) : fall_pc;
                if (!abs_refine_branch(&cur, &an->rom, inf.op, can_take)) return;
                pc = next_pc;
                continue;
            }
        }

        bool is_cf = (inf.op == OP_ILL || inf.op == OP_JMP || inf.op == OP_JSR ||
                      inf.op == OP_RTS || inf.op == OP_RTI || inf.op == OP_BRK ||
                      inf.mode == AM_REL);

        if (is_cf) {
            if (local_ctx_dirty) { ctx_id = ctx_intern(&an->ctxs, &local_ctx); local_ctx_dirty = false; }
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
        if (abs_diag_has_error(&d)) {
            if (local_ctx_dirty) { ctx_id = ctx_intern(&an->ctxs, &local_ctx); local_ctx_dirty = false; }
        }
        check_diag(an, pc, ctx_id, part_id, &d, &cur);
        if (!ec.has_single) return;
        if (an->n_assume > 0 && !cert_apply_assume(&cur, an->n_assume, an->assume)) return;

        uint16_t next_pc = ec.single_pc;

        /* Check if a live partition byte was modified */
        if (an->part_cfg.live && an->part_cfg.n > 0 && !cur.in_reset && d.ram_written) {
            bool hit_part = false;
            for (int pi = 0; pi < an->part_cfg.n; pi++) {
                if (an->part_cfg.idle_only[pi]) continue;
                uint16_t pa = an->part_cfg.addrs[pi] & 0x07FFu;
                if (pa >= d.write_min && pa <= d.write_max) { hit_part = true; break; }
            }
            if (hit_part) {
                /* If all live partition bytes are still singleton/wide (no split needed),
                 * update part_id in-place without forcing a CFG leader! */
                const PartKey *cur_pk = &an->parts.items[part_id];
                PartKey npk;
                memset(&npk, 0, sizeof(npk));
                bool need_split = false;
                for (int pi = 0; pi < an->part_cfg.n; pi++) {
                    if (an->part_cfg.idle_only[pi]) {
                        if ((cur_pk->valid_mask & (1u << pi)) &&
                            part_guard_holds(&an->part_cfg, pi, &cur)) {
                            npk.vals[pi] = cur_pk->vals[pi];
                            npk.valid_mask |= (uint32_t)(1u << pi);
                        }
                        continue;
                    }
                    if (!part_guard_holds(&an->part_cfg, pi, &cur)) continue;
                    uint16_t raw = an->part_cfg.addrs[pi];
                    Val pv = cur.ram[raw & 0x07FFu];
                    int cnt = val_count(pv);
                    if (cnt == 0) return;
                    uint8_t mb = (uint8_t)((raw & CERT_SPLIT_MOD_MASK) >> CERT_SPLIT_MOD_SHIFT);
                    if (mb >= 1u && mb <= 4u) {
                        uint8_t mask = (uint8_t)((1u << mb) - 1u);
                        int found_rem = -1;
                        bool multi = false;
                        for (int rem = 0; rem < (1 << mb); rem++) {
                            if (!val_is_bot(val_meet(pv, cert_mod_mask_val(mb, (uint8_t)rem)))) {
                                if (found_rem >= 0) { multi = true; break; }
                                found_rem = rem;
                            }
                        }
                        if (multi) { need_split = true; break; }
                        npk.vals[pi] = (uint8_t)(found_rem & mask);
                        npk.valid_mask |= (uint32_t)(1u << pi);
                    } else if (raw & CERT_SPLIT_PRED_BIT) {
                        bool has0 = val_has(pv, 0);
                        bool has_nz = !val_is_bot(val_meet(pv, val_range(1, 255)));
                        if (has0 && has_nz) { need_split = true; break; }
                        npk.vals[pi] = has0 ? 0u : 1u;
                        npk.valid_mask |= (uint32_t)(1u << pi);
                    } else if (cnt == 1) {
                        npk.vals[pi] = val_min(pv);
                        npk.valid_mask |= (uint32_t)(1u << pi);
                    } else if (cnt > 32) {
                        npk.vals[pi] = 0;
                    } else {
                        need_split = true;
                        break;
                    }
                }
                if (need_split) {
                    if (local_ctx_dirty) { ctx_id = ctx_intern(&an->ctxs, &local_ctx); local_ctx_dirty = false; }
                    route_state(an, next_pc, ctx_id, part_id, &cur, true, false);
                    return;
                }
                part_id = part_intern(&an->parts, &npk);
            }
        }
        /* If next_pc is already a known leader, yield to node table */
        if (next_pc >= 0x8000u && an->is_leader[next_pc - 0x8000u] &&
            !(cur.in_reset && an->idle_found && next_pc == an->idle_pc)) {
            if (local_ctx_dirty) { ctx_id = ctx_intern(&an->ctxs, &local_ctx); local_ctx_dirty = false; }
            route_state(an, next_pc, ctx_id, part_id, &cur, false, false);
            return;
        }
        pc = next_pc;
    }
    /* Step cap reached on huge straight-line block: create leader at pc */
    if (local_ctx_dirty) { ctx_id = ctx_intern(&an->ctxs, &local_ctx); local_ctx_dirty = false; }
    route_state(an, pc, ctx_id, part_id, &cur, false, false);
}

static void run_fixpoint(Analyser *an) {
    scan_table_dispatchers(an);

    if (an->init_abs_path) {
        uint16_t ipc = 0;
        if (!cert_read_abs_file(an->init_abs_path, &ipc, &an->seed_abs)) {
            fprintf(stderr, "Cannot read init abs state: %s\n", an->init_abs_path);
            an->aborted = true;
            return;
        }
        if (an->init_idle_pc == 0) an->init_idle_pc = ipc;
        an->idle_found = true;
        an->idle_pc = an->init_idle_pc;
        AbsState st = an->seed_abs;
        st.in_reset = 0;
        st.nmi_en = 2;
        st.nmi_disabled = 1;
        st.vbl_cleared = 1;
        st.start_mode = 1;
        st.ghost_tick = (an->bound_n > 0) ? GHOST_PRE_START : GHOST_NONE;
        if (an->has_rank) {
            uint32_t rmin = 0, rmax = 0;
            if (!cert_state_all_in_scope(&st, an->n_scope, an->scope) ||
                !cert_rank_bounds(&an->rank, &st, &rmin, &rmax) || rmin != rmax) {
                fprintf(stderr, "Error: --init-abs seed must be purely in-scope with a single rank (got [%u..%u])\n",
                        rmin, rmax);
                an->aborted = true;
                return;
            }
            st.ghost_tick = (uint16_t)rmin;
        }
        if (an->n_rel_diff > 0 || an->n_rel_bud > 0) {
            CertHeader rtmp; memset(&rtmp, 0, sizeof(rtmp));
            rtmp.n_rel_diff = an->n_rel_diff;
            rtmp.n_rel_bud  = an->n_rel_bud;
            memcpy(rtmp.rel_diff, an->rel_diff, sizeof(rtmp.rel_diff));
            memcpy(rtmp.rel_bud,  an->rel_bud,  sizeof(rtmp.rel_bud));
            cert_apply_rel_config(&st, &rtmp);
        }
        an->seed_abs = st;
        route_state(an, an->idle_pc, 0, 0, &st, true, true);
        an->seed_node_id = 0;
    } else if (an->init_ram_path) {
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
        st.p_can0 = (uint8_t)(0xFFu & ~(FLAG_U | FLAG_I));
        st.p_can1 = (uint8_t)(0xFFu & ~FLAG_B);
        st.ghost_tick = (an->bound_n > 0) ? GHOST_PRE_START : GHOST_NONE;
        for (int a = 0; a < 2048; a++) st.ram[a] = val_const(raw[a]);
        if (an->has_rank) {
            uint32_t rmin = 0, rmax = 0;
            if (!cert_state_all_in_scope(&st, an->n_scope, an->scope) ||
                !cert_rank_bounds(&an->rank, &st, &rmin, &rmax) || rmin != rmax) {
                fprintf(stderr, "Error: --init-ram seed must be purely in-scope with a single rank\n");
                an->aborted = true;
                return;
            }
            st.ghost_tick = (uint16_t)rmin;
        }
        if (an->n_rel_diff > 0 || an->n_rel_bud > 0) {
            CertHeader rtmp; memset(&rtmp, 0, sizeof(rtmp));
            rtmp.n_rel_diff = an->n_rel_diff;
            rtmp.n_rel_bud  = an->n_rel_bud;
            memcpy(rtmp.rel_diff, an->rel_diff, sizeof(rtmp.rel_diff));
            memcpy(rtmp.rel_bud,  an->rel_bud,  sizeof(rtmp.rel_bud));
            cert_apply_rel_config(&st, &rtmp);
        }
        route_state(an, an->idle_pc, 0, 0, &st, true, true);
        an->seed_node_id = 0; /* single concrete seed creates node 0 */
    } else {
        /* Seed Reset at reset_vec */
        AbsState pwr;
        abs_init_power_on(&pwr);
        pwr.ghost_tick = (an->bound_n > 0) ? GHOST_PRE_START : GHOST_NONE;
        if (an->n_rel_diff > 0 || an->n_rel_bud > 0) {
            CertHeader rtmp; memset(&rtmp, 0, sizeof(rtmp));
            rtmp.n_rel_diff = an->n_rel_diff;
            rtmp.n_rel_bud  = an->n_rel_bud;
            memcpy(rtmp.rel_diff, an->rel_diff, sizeof(rtmp.rel_diff));
            memcpy(rtmp.rel_bud,  an->rel_bud,  sizeof(rtmp.rel_bud));
            cert_apply_rel_config(&pwr, &rtmp);
        }
        NodeKey rk = { an->rom.reset_vec, 0u, 0u, 0u, -1, -1, pwr.ghost_tick, 0u };
        an->reset_node_id = get_or_create_node(an, rk, NULL);
        store_set(an->store, an->reset_node_id, &pwr);
        q_body_push(an, an->reset_node_id);
    }

    bool pre_closed = false;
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
                fprintf(stderr, "  [progress pops=%llu steps=%llu nodes=%u parts=%u g=%u pc=$%04X maxv=%u(@$%04X d=%u) events=%d]\n",
                        (unsigned long long)an->total_block_pops,
                        (unsigned long long)an->total_instr_steps,
                        an->n_nodes, an->parts.count, an->nodes[id].key.ghost_tick,
                        an->nodes[id].key.pc,
                        mv, an->nodes[mid].key.pc, an->ctxs.items[an->nodes[mid].key.ctx_id].depth,
                        an->n_events);
            }
        }
        if (an->aborted) break;

        /* 2. Pop next lowest-priority idle node (or wave of same ghost_tick in Phase 2) */
        bool any_idle = false;
        if (an->bound_n == 0) {
            while (!an->aborted && q_idle_pop(an, &id)) {
                Node *nd = &an->nodes[id];
                nd->visit_count++;
                AbsState ist;
                store_copy(an->store, id, &ist);
                if (an->n_scope > 0 && cert_state_exits_scope(&ist, an->n_scope, an->scope)) {
                    continue;
                }
                if (an->n_assume > 0 && !cert_apply_assume(&ist, an->n_assume, an->assume)) {
                    continue;
                }
                any_idle = true;
                AbsState nmi_st;
                StepDiag d;
                memset(&d, 0, sizeof(d));
                if (an->has_rank) {
                    abs_nmi_entry_ghost(&ist, nd->key.pc, 1u, ist.ghost_tick, &nmi_st, &d);
                } else {
                    abs_nmi_entry(&ist, nd->key.pc, &nmi_st, &d);
                }
                check_diag(an, nd->key.pc, 0, nd->key.part_id, &d, &ist);
                uint32_t nmi_ctx = (nd->key.is_idle == 2u)
                    ? ctx_push(&an->ctxs, 0u, nd->key.pc, 1, an->max_call_depth) : 0u;
                join_into_node(an, an->rom.nmi_vec, nmi_ctx, nd->key.part_id, &nmi_st, 0u);
                break; /* pop one lowest-part_id idle node at a time to converge early states first */
            }
        } else if (!pre_closed) {
            /* Phase 1: converge PRE_START (ghost=0) under start_mode=0 (Start NOT held) */
            while (!an->aborted && q_idle_pop(an, &id)) {
                Node *nd = &an->nodes[id];
                AbsState ist;
                store_copy(an->store, id, &ist);
                if (cert_state_can_match_goal(&ist, an->n_goal, an->goal)) {
                    record_event(an, EV_GOAL_REACHED, nd->key.pc, 0, nd->key.part_id,
                                 "goal reachable in PRE_START (before Start)");
                    if (an->stop_on_error) { an->aborted = true; break; }
                }
                if (an->n_scope > 0 && cert_state_exits_scope(&ist, an->n_scope, an->scope)) {
                    continue;
                }
                any_idle = true;
                AbsState nmi_st;
                StepDiag d;
                memset(&d, 0, sizeof(d));
                abs_nmi_entry_ghost(&ist, nd->key.pc, 0u, GHOST_PRE_START, &nmi_st, &d);
                check_diag(an, nd->key.pc, 0, nd->key.part_id, &d, &ist);
                uint32_t nmi_ctx = (nd->key.is_idle == 2u)
                    ? ctx_push(&an->ctxs, 0u, nd->key.pc, 1, an->max_call_depth) : 0u;
                join_into_node(an, an->rom.nmi_vec, nmi_ctx, nd->key.part_id, &nmi_st, 0u);
                break; /* converge lower part_id (e.g. title screen) completely before later ones */
            }
            if (!any_idle && !an->aborted) {
                /* PRE_START reached fixpoint! Now fire all (start_mode=1 -> ghost=1) edges once. */
                pre_closed = true;
                uint32_t pre_count = 0;
                uint32_t snap_nodes = an->n_nodes;
                for (uint32_t i = 0; i < snap_nodes && !an->aborted; i++) {
                    Node *nd = &an->nodes[i];
                    if (nd->key.is_idle == 0u || nd->key.ghost_tick != GHOST_PRE_START) continue;
                    AbsState ist;
                    store_copy(an->store, i, &ist);
                    if (an->n_scope > 0 && cert_state_exits_scope(&ist, an->n_scope, an->scope)) {
                        continue;
                    }
                    pre_count++;
                    any_idle = true;
                    AbsState nmi_st;
                    StepDiag d;
                    memset(&d, 0, sizeof(d));
                    abs_nmi_entry_ghost(&ist, nd->key.pc, 1u, 1u, &nmi_st, &d);
                    check_diag(an, nd->key.pc, 0, nd->key.part_id, &d, &ist);
                    uint32_t nmi_ctx = (nd->key.is_idle == 2u)
                        ? ctx_push(&an->ctxs, 0u, nd->key.pc, 1, an->max_call_depth) : 0u;
                    join_into_node(an, an->rom.nmi_vec, nmi_ctx, nd->key.part_id, &nmi_st, 0u);
                }
                if (an->verbose) {
                    fprintf(stderr, "PRE_START closed (idle_parts=%u nodes=%u events=%d); launching Start edges (1..%u)\n",
                            pre_count, snap_nodes, an->n_events, an->bound_n);
                }
            }
        } else {
            /* Phase 2: advance ticks 1 -> 2 -> ... -> bound_n one ghost_tick wave at a time */
            uint16_t cur_g = GHOST_NONE;
            uint32_t wave_cnt = 0;
            while (!an->aborted && an->qi_len > 0) {
                uint32_t peek_id = an->q_idle[0];
                uint16_t pgh = an->nodes[peek_id].key.ghost_tick;
                if (cur_g != GHOST_NONE && pgh != cur_g) break;
                q_idle_pop(an, &id);
                Node *nd = &an->nodes[id];
                uint16_t gh = nd->key.ghost_tick;
                if (gh >= an->bound_n) continue; /* saturated */
                AbsState ist;
                store_copy(an->store, id, &ist);
                if (cert_state_can_match_goal(&ist, an->n_goal, an->goal)) {
                    char buf[128];
                    snprintf(buf, sizeof(buf), "goal reachable at ghost_tick=%u (< bound_n=%u)",
                             gh, an->bound_n);
                    record_event(an, EV_GOAL_REACHED, nd->key.pc, 0, nd->key.part_id, buf);
                    if (an->stop_on_error) { an->aborted = true; break; }
                }
                if (an->n_scope > 0 && cert_state_exits_scope(&ist, an->n_scope, an->scope)) {
                    continue;
                }
                any_idle = true;
                cur_g = gh;
                wave_cnt++;
                uint32_t nmi_ctx = (nd->key.is_idle == 2u)
                    ? ctx_push(&an->ctxs, 0u, nd->key.pc, 1, an->max_call_depth) : 0u;
                if (gh == GHOST_PRE_START) {
                    AbsState nmi0;
                    StepDiag d0;
                    memset(&d0, 0, sizeof(d0));
                    abs_nmi_entry_ghost(&ist, nd->key.pc, 0u, GHOST_PRE_START, &nmi0, &d0);
                    check_diag(an, nd->key.pc, 0, nd->key.part_id, &d0, &ist);
                    join_into_node(an, an->rom.nmi_vec, nmi_ctx, nd->key.part_id, &nmi0, 0u);
                }
                AbsState nmi_st;
                StepDiag d;
                memset(&d, 0, sizeof(d));
                abs_nmi_entry_ghost(&ist, nd->key.pc, 1u, (uint16_t)(gh + 1u), &nmi_st, &d);
                check_diag(an, nd->key.pc, 0, nd->key.part_id, &d, &ist);
                join_into_node(an, an->rom.nmi_vec, nmi_ctx, nd->key.part_id, &nmi_st, 0u);
            }
            if (an->verbose && any_idle && (cur_g % 10u == 0u || cur_g <= 5u || cur_g + 1u == an->bound_n)) {
                fprintf(stderr, "Ghost tick %u -> %u: wave_idle=%u nodes=%u parts=%u steps=%llu events=%d\n",
                        cur_g, cur_g + 1u, wave_cnt, an->n_nodes, an->parts.count,
                        (unsigned long long)an->total_instr_steps, an->n_events);
            }
        }
        if (!any_idle) break;
        an->outer_iters++;
        if (an->verbose && (an->bound_n == 0 || !pre_closed) &&
            (an->outer_iters <= 40u || (an->outer_iters % 100u) == 0u)) {
            fprintf(stderr, "Outer NMI iter %u: nodes=%u parts=%u ctxs=%u qi=%u steps=%llu events=%d\n",
                    an->outer_iters, an->n_nodes, an->parts.count, an->ctxs.count, an->qi_len,
                    (unsigned long long)an->total_instr_steps, an->n_events);
        }
    }
}

static void parse_part_addrs(const char *arg, PartConfig *cfg) {
    cfg->n = 0;
    const char *p = arg;
    while (*p && cfg->n < MAX_PART_BYTES) {
        int idx = cfg->n;
        cfg->idle_only[idx] = false;
        cfg->n_guards[idx] = 0;
        /* Optional guard prefix: GADDR=GVAL[&GADDR2=GVAL2]:ADDR[?|@] */
        const char *colon = strchr(p, ':');
        const char *comma = strchr(p, ',');
        if (colon && (!comma || colon < comma)) {
            const char *gp = p;
            while (gp < colon && cfg->n_guards[idx] < MAX_PART_GUARDS) {
                char *e1 = NULL, *e2 = NULL;
                unsigned long ga = strtoul(gp, &e1, 16);
                if (e1 == gp || *e1 != '=') break;
                unsigned long gv = strtoul(e1 + 1, &e2, 16);
                uint8_t gi = cfg->n_guards[idx]++;
                cfg->guard_addr[idx][gi] = (uint16_t)(ga & 0x07FFu);
                cfg->guard_val[idx][gi] = (uint8_t)(gv & 0xFFu);
                gp = e2;
                if (*gp == '&') gp++;
            }
            p = colon + 1;
        }
        char *end = NULL;
        unsigned long a = strtoul(p, &end, 16);
        if (end == p) break;
        uint16_t raw = (uint16_t)(a & 0x07FFu);
        while (*end == '?' || *end == '@' || *end == '%') {
            if (*end == '?') { raw |= CERT_SPLIT_PRED_BIT; end++; }
            else if (*end == '@') { cfg->idle_only[idx] = true; end++; }
            else if (*end == '%') {
                char *me = NULL;
                unsigned long mv = strtoul(end + 1, &me, 10);
                uint8_t mb = 0;
                if (mv == 2) mb = 1;
                else if (mv == 4) mb = 2;
                else if (mv == 8) mb = 3;
                else if (mv == 16) mb = 4;
                raw |= (uint16_t)((uint16_t)mb << CERT_SPLIT_MOD_SHIFT);
                end = me;
            }
        }
        cfg->addrs[cfg->n++] = raw;
        p = end;
        if (*p == ',') p++;
    }
}

static int parse_clauses(const char *arg, CertScopeClause out[CERT_MAX_SCOPE]) {
    const char *p = arg;
    int n = 0;
    while (*p && n < CERT_MAX_SCOPE) {
        char *end = NULL;
        unsigned long a = strtoul(p, &end, 16);
        if (end == p || (*end != '=' && *end != '!')) break;
        uint8_t is_neq = (*end == '!') ? 1u : 0u;
        char *end2 = NULL;
        unsigned long v = strtoul(end + 1, &end2, 16);
        out[n].addr = (uint16_t)(a & 0x07FFu);
        out[n].val = (uint8_t)(v & 0xFFu);
        out[n].is_neq = is_neq;
        n++;
        p = end2;
        if (*p == ',') p++;
    }
    return n;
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
                                     uint32_t part_id, const AbsState *st, uint8_t idle_kind) {
    bool is_idle_like = (idle_kind != 0u);
    if (idle_kind == 2u) ctx_id = 0u;
    bool idle_rank_exit = (idle_kind == 1u && an->has_rank &&
                           cert_state_exits_scope(st, an->n_scope, an->scope));
    int16_t sloc = is_idle_like
        ? ((idle_kind == 1u && an->has_rank && !idle_rank_exit) ? rank_box_tag(&an->rank, st) : -1)
        : compute_local_spec(an, pc, st);
    if (!is_idle_like && pc >= 0x8000u && nrom_read(&an->rom, pc) == 0x20u) {
        uint16_t tgt = (uint16_t)(nrom_read(&an->rom, (uint16_t)(pc + 1u)) |
                                  ((uint16_t)nrom_read(&an->rom, (uint16_t)(pc + 2u)) << 8));
        uint8_t ac;
        if (tgt >= 0x8000u && an->is_je[tgt - 0x8000u] &&
            val_is_const(st->a, &ac) && ac < 64u) {
            sloc = (int16_t)((sloc < 0) ? (300 + (int)ac)
                                        : (400 + ((sloc < 450 ? sloc : 450) * 64) + (int)ac));
        }
    }
    if (!is_idle_like && pc >= 0x8000u) {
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
    uint16_t gh = st->ghost_tick;
    if (is_idle_like && an->bound_n > 0 && gh > GHOST_PRE_START && gh < an->bound_n) {
        NodeKey pre_k = { pc, idle_kind, 0u, part_id, -1, -1, GHOST_PRE_START, 0u };
        int32_t pre_id = find_node(an, pre_k);
        if (pre_id >= 0 && store_subset_of(an->store, st, (uint32_t)pre_id)) return pre_id;
    }
    int16_t sx = idle_rank_exit ? -2 : -1;
    if (!is_idle_like && an->max_spec_x > 0) {
        BaseKey bk = { pc, gh, ctx_id, part_id, sloc, 0u };
        int32_t sei = find_spec_entry_ro(an, bk);
        uint8_t xc;
        if (sei >= 0 && !an->specs[sei].collapsed && val_is_const(st->x, &xc)) {
            sx = (int16_t)xc;
        }
    }
    NodeKey k = { pc, idle_kind, ctx_id, part_id, sx, sloc, gh, 0u };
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
    uint32_t  split_mask;
    bool      has_extra_split;
    uint16_t  extra_split_addr; /* local split_ram rule address if has_extra_split */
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

typedef struct {
    CertCollectCtx *cc;
    uint16_t        pc;
    uint32_t        pid;
    uint16_t        src_rank;
} CertRankLeafCtx;

static void cert_rank_box_cb(const AbsState *box, uint16_t rank_v, void *vctx) {
    CertRankLeafCtx *rc = (CertRankLeafCtx *)vctx;
    const Analyser *an = rc->cc->an;
    AbsState b = *box;
    b.ghost_tick = rank_v;
    int32_t tid = lookup_target_node_ro(an, rc->pc, 0, rc->pid, &b, true);
    if (tid < 0 || !store_subset_of(an->store, &b, (uint32_t)tid)) { rc->cc->err = true; return; }
    cert_add_target(rc->cc, (uint32_t)tid);
}

static void cert_rank_scope_cb(const AbsState *piece, bool is_exit, void *vctx) {
    CertRankLeafCtx *rc = (CertRankLeafCtx *)vctx;
    const Analyser *an = rc->cc->an;
    if (abs_is_bot(piece)) return;
    if (is_exit) {
        AbsState ex = *piece;
        ex.ghost_tick = rc->src_rank;
        int32_t tid = lookup_target_node_ro(an, rc->pc, 0, rc->pid, &ex, true);
        if (tid < 0 || !store_subset_of(an->store, &ex, (uint32_t)tid)) { rc->cc->err = true; return; }
        cert_add_target(rc->cc, (uint32_t)tid);
        return;
    }
    cert_split_state_by_rank(piece, &an->rank, cert_rank_box_cb, rc);
}

static void cert_rank_collect_idle_leaf(CertCollectCtx *cc, uint16_t pc,
                                        uint32_t pid, const AbsState *st) {
    AbsState tmp = *st;
    CertRankLeafCtx rc = { cc, pc, pid, st->ghost_tick };
    cert_split_state_by_scope_rec(&tmp, cc->an->n_scope, cc->an->scope, 0, cert_rank_scope_cb, &rc);
}

static void cert_split_collect_rec(CertCollectCtx *cc, uint16_t pc, uint32_t ctx_id,
                                   AbsState *st, int idx, PartKey *pk,
                                   const PartKey *base_pk, uint8_t idle_kind) {
    const Analyser *an = cc->an;
    if (idx == an->part_cfg.n) {
        int32_t pid = find_part_ro(&an->parts, pk);
        if (pid < 0) { cc->err = true; return; }
        if (idle_kind == 1u && an->has_rank) {
            cert_rank_collect_idle_leaf(cc, pc, (uint32_t)pid, st);
            return;
        }
        int32_t tid = lookup_target_node_ro(an, pc, ctx_id, (uint32_t)pid, st, idle_kind);
        if (tid < 0 || !store_subset_of(an->store, st, (uint32_t)tid)) { cc->err = true; return; }
        cert_add_target(cc, (uint32_t)tid);
        return;
    }
    if (idle_kind == 0u && an->part_cfg.idle_only[idx]) {
        if (base_pk && (base_pk->valid_mask & (1u << idx)) &&
            part_guard_holds(&an->part_cfg, idx, st)) {
            pk->vals[idx] = base_pk->vals[idx];
            pk->valid_mask |= (uint32_t)(1u << idx);
        } else {
            pk->vals[idx] = 0;
            pk->valid_mask &= ~(uint32_t)(1u << idx);
        }
        cert_split_collect_rec(cc, pc, ctx_id, st, idx + 1, pk, base_pk, idle_kind);
        return;
    }
    if (!part_guard_holds(&an->part_cfg, idx, st)) {
        pk->vals[idx] = 0;
        pk->valid_mask &= ~(uint32_t)(1u << idx);
        cert_split_collect_rec(cc, pc, ctx_id, st, idx + 1, pk, base_pk, idle_kind);
        return;
    }
    uint16_t raw = an->part_cfg.addrs[idx];
    uint16_t addr = raw & 0x07FFu;
    bool is_pred = (raw & CERT_SPLIT_PRED_BIT) != 0;
    uint8_t mod_bits = (uint8_t)((raw & CERT_SPLIT_MOD_MASK) >> CERT_SPLIT_MOD_SHIFT);
    Val saved = st->ram[addr];
    int cnt = val_count(saved);
    if (cnt == 0) return;
    if (mod_bits >= 1u && mod_bits <= 4u) {
        cc->split_mask |= (uint32_t)(1u << idx);
        pk->valid_mask |= (uint32_t)(1u << idx);
        int n_rem = 1 << mod_bits;
        for (int rem = 0; rem < n_rem; rem++) {
            Val piece = val_meet(saved, cert_mod_mask_val(mod_bits, (uint8_t)rem));
            if (val_is_bot(piece)) continue;
            pk->vals[idx] = (uint8_t)rem;
            st->ram[addr] = piece;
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
                cert_split_collect_rec(cc, pc, ctx_id, st, idx + 1, pk, base_pk, idle_kind);
            }
            for (int r = 0; r < 3; r++) {
                if (ref_r[r]) *abs_reg_ptr(st, r) = saved_r[r];
            }
        }
        st->ram[addr] = saved;
        return;
    }
    if (is_pred) {
        cc->split_mask |= (uint32_t)(1u << idx);
        pk->valid_mask |= (uint32_t)(1u << idx);
        Val parts[2] = {
            val_meet(saved, val_const(0)),
            val_meet(saved, val_range(1, 255))
        };
        for (int k = 0; k < 2; k++) {
            if (val_is_bot(parts[k])) continue;
            pk->vals[idx] = (uint8_t)k;
            st->ram[addr] = parts[k];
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
                cert_split_collect_rec(cc, pc, ctx_id, st, idx + 1, pk, base_pk, idle_kind);
            }
            for (int r = 0; r < 3; r++) {
                if (ref_r[r]) *abs_reg_ptr(st, r) = saved_r[r];
            }
        }
        st->ram[addr] = saved;
        return;
    }
    if (cnt > 32) {
        pk->vals[idx] = 0;
        pk->valid_mask &= ~(uint32_t)(1u << idx);
        cert_split_collect_rec(cc, pc, ctx_id, st, idx + 1, pk, base_pk, idle_kind);
        return;
    }
    cc->split_mask |= (uint32_t)(1u << idx);
    pk->valid_mask |= (uint32_t)(1u << idx);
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
                cert_split_collect_rec(cc, pc, ctx_id, st, idx + 1, pk, base_pk, idle_kind);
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
                          bool force_split, uint8_t idle_kind) {
    const Analyser *an = cc->an;
    if (abs_is_bot(st)) return;
    if (idle_kind != 0u && an->bound_n > 0 && st->ghost_tick == an->bound_n) {
        int32_t tid = lookup_target_node_ro(an, pc, 0, 0, st, idle_kind);
        if (tid < 0 || !store_subset_of(an->store, st, (uint32_t)tid)) { cc->err = true; return; }
        cert_add_target(cc, (uint32_t)tid);
        return;
    }
    if (an->part_cfg.n > 0 && (force_split || (an->part_cfg.live && !st->in_reset))) {
        AbsState tmp = *st;
        PartKey pk;
        memset(&pk, 0, sizeof(pk));
        const PartKey *base_pk = (idle_kind != 0u) ? NULL : &an->parts.items[cur_part_id];
        cert_split_collect_rec(cc, pc, ctx_id, &tmp, 0, &pk, base_pk, idle_kind);
    } else if (idle_kind == 1u && an->has_rank) {
        cert_rank_collect_idle_leaf(cc, pc, cur_part_id, st);
    } else {
        int32_t tid = lookup_target_node_ro(an, pc, ctx_id, cur_part_id, st, idle_kind);
        if (tid < 0 || !store_subset_of(an->store, st, (uint32_t)tid)) { cc->err = true; return; }
        cert_add_target(cc, (uint32_t)tid);
    }
}

static void cert_emit_cb(uint16_t next_pc, const AbsState *next_st, void *vctx) {
    CertCollectCtx *cc = (CertCollectCtx *)vctx;
    const Analyser *an = cc->an;
    if (abs_is_bot(next_st)) return;
    AbsState st_a = *next_st;
    if (an->n_assume > 0 && !cert_apply_assume(&st_a, an->n_assume, an->assume)) return;
    next_st = &st_a;

    if (!cc->is_yield && !cc->is_je_call && cc->op == OP_JMP &&
        next_pc == cc->from_pc && next_st->in_reset && next_st->nmi_en == 2) {
        AbsState idle_st = *next_st;
        abs_normalize_idle(&idle_st);
        cert_route_ro(cc, next_pc, 0, cc->part_id, &idle_st, true, 1u);
        return;
    }
    if (!cc->is_yield && !cc->is_je_call && cc->op == OP_RTI) {
        if (an->idle_found && next_pc == an->idle_pc) {
            AbsState idle_st = *next_st;
            abs_normalize_idle(&idle_st);
            cert_route_ro(cc, next_pc, 0, cc->part_id, &idle_st, true, 1u);
            return;
        }
        AbsState pre_st = *next_st;
        abs_normalize_preempt(&pre_st);
        cert_route_ro(cc, next_pc, 0, cc->part_id, &pre_st, true, 2u);
        return;
    }
    if (next_st->in_reset && (next_st->nmi_en & 2u) != 0 && !next_st->nmi_inhibit &&
        !(next_pc == an->idle_pc && nrom_read(&an->rom, next_pc) == 0x4Cu)) {
        AbsState pre_st = *next_st;
        abs_normalize_preempt(&pre_st);
        cert_route_ro(cc, next_pc, 0, cc->part_id, &pre_st, true, 2u);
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
    cert_route_ro(cc, next_pc, next_ctx, cc->part_id, next_st, false, 0u);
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

    store_flush_all(an->store);
    /* Ensure every node has a packed blob and collect unique referenced RAM chunks */
    for (uint32_t i = 0; i < an->n_nodes; i++) {
        store_ensure_id(an->store, i);
        if (an->store->refs[i].meta_len == 0u) {
            AbsState bot;
            abs_init_bot(&bot);
            store_pack_to_blob(an->store, i, &bot);
        }
    }
    uint32_t total_ct = an->store->ct.count;
    int32_t  *remap = (int32_t *)malloc((total_ct ? total_ct : 1u) * sizeof(int32_t));
    uint32_t *used_cids = (uint32_t *)malloc((total_ct ? total_ct : 1u) * sizeof(uint32_t));
    if (!remap || !used_cids) {
        free(remap); free(used_cids); fclose(f); return false;
    }
    memset(remap, 0xFF, (total_ct ? total_ct : 1u) * sizeof(int32_t));
    uint32_t n_used_chunks = 0u;
    for (uint32_t i = 0; i < an->n_nodes; i++) {
        const BlobRef *r = &an->store->refs[i];
        for (uint32_t c = 0; c < CERT_RAM_CHUNKS; c++) {
            uint32_t cid = r->ram_cid[c];
            if (remap[cid] < 0) {
                remap[cid] = (int32_t)n_used_chunks;
                used_cids[n_used_chunks++] = cid;
            }
        }
    }

    uint32_t n_idle = 0, n_body = 0;
    for (uint32_t i = 0; i < an->n_nodes; i++) {
        const Node *nd = &an->nodes[i];
        if (nd->key.is_idle == 1u) {
            if (an->bound_n > 0) {
                if (nd->key.ghost_tick >= an->bound_n) continue; /* saturated */
                n_idle += (nd->key.ghost_tick == GHOST_PRE_START) ? 2u : 1u;
            } else {
                if (!(an->n_scope > 0 && cert_state_exits_scope(store_load(an->store, i), an->n_scope, an->scope)))
                    n_idle++;
            }
        } else if (nd->key.is_idle == 2u) {
            if (an->bound_n > 0) {
                if (nd->key.ghost_tick >= an->bound_n) continue; /* saturated */
                n_idle += (nd->key.ghost_tick == GHOST_PRE_START) ? 2u : 1u;
                n_body++;
            } else {
                if (an->n_scope > 0 && cert_state_exits_scope(store_load(an->store, i), an->n_scope, an->scope))
                    continue;
                n_idle++;
                n_body++;
            }
        } else {
            n_body++;
        }
    }

    CertHeader hdr;
    memset(&hdr, 0, sizeof(hdr));
    hdr.rom_hash = cert_rom_hash(&an->rom);
    hdr.idle_pc = an->idle_pc;
    hdr.init_kind = an->init_abs_path ? CERT_INIT_IDLE_ABS
                  : (an->init_ram_path ? CERT_INIT_IDLE_RAM : CERT_INIT_POWER_ON);
    hdr.n_scope = (uint8_t)an->n_scope;
    hdr.bound_n = an->bound_n;
    hdr.n_goal = (uint8_t)an->n_goal;
    hdr.reserved |= CERT_HDR_FLAG_R1;
    hdr.n_ram_chunks = n_used_chunks;
    hdr.n_nodes = an->n_nodes;
    hdr.init_node_id = (an->init_abs_path || an->init_ram_path) ? an->seed_node_id : an->reset_node_id;
    hdr.n_idle_edges = n_idle;
    hdr.n_body_edges = n_body;
    for (int s = 0; s < an->n_scope; s++) hdr.scope[s] = an->scope[s];
    for (int g = 0; g < an->n_goal; g++) hdr.goal[g] = an->goal[g];
    if (an->n_rel_diff > 0 || an->n_rel_bud > 0) {
        hdr.reserved |= CERT_HDR_FLAG_REL;
        hdr.n_rel_diff = an->n_rel_diff;
        hdr.n_rel_bud  = an->n_rel_bud;
        for (int r = 0; r < an->n_rel_diff; r++) hdr.rel_diff[r] = an->rel_diff[r];
        for (int r = 0; r < an->n_rel_bud; r++)  hdr.rel_bud[r]  = an->rel_bud[r];
    }
    if (an->n_assume > 0) {
        hdr.reserved |= CERT_HDR_FLAG_ASSUME;
        hdr.n_assume = an->n_assume;
        for (int a = 0; a < an->n_assume; a++) hdr.assume[a] = an->assume[a];
    }
    if (an->has_rank) {
        hdr.reserved |= CERT_HDR_FLAG_RANK;
        hdr.has_rank = 1;
        hdr.rank = an->rank;
        hdr.n_exit_kinds = an->n_exit_kinds;
        for (int k = 0; k < an->n_exit_kinds; k++) hdr.exit_kinds[k] = an->exit_kinds[k];
    }

    if (!cert_write_header(f, &hdr)) {
        free(remap); free(used_cids); fclose(f); return false;
    }
    if (hdr.init_kind == CERT_INIT_IDLE_RAM) {
        if (fwrite(an->seed_ram, 1, 2048, f) != 2048) {
            free(remap); free(used_cids); fclose(f); return false;
        }
    } else if (hdr.init_kind == CERT_INIT_IDLE_ABS) {
        if (!cert_write_state(f, &an->seed_abs)) {
            free(remap); free(used_cids); fclose(f); return false;
        }
    }

    /* 0. Write deduplicated 64-byte RAM chunk table */
    for (uint32_t k = 0; k < n_used_chunks; k++) {
        const RamChunkRef *cr = &an->store->ct.items[used_cids[k]];
        if (!cert_w_u16(f, cr->len) ||
            fwrite(an->store->ct.pages[cr->page] + cr->off, 1, cr->len, f) != cr->len) {
            free(remap); free(used_cids); fclose(f); return false;
        }
    }

    /* 1. Write all nodes (32 chunk IDs + packed metadata blob) */
    for (uint32_t i = 0; i < an->n_nodes; i++) {
        const Node *nd = &an->nodes[i];
        const BlobRef *r = &an->store->refs[i];
        uint8_t is_idle = (uint8_t)nd->key.is_idle;
        if (!cert_w_u16(f, nd->key.pc) ||
            !cert_w_u8(f, is_idle) ||
            !cert_w_u8(f, 0)) {
            free(remap); free(used_cids); fclose(f); return false;
        }
        for (uint32_t c = 0; c < CERT_RAM_CHUNKS; c++) {
            if (!cert_w_u32(f, (uint32_t)remap[r->ram_cid[c]])) {
                free(remap); free(used_cids); fclose(f); return false;
            }
        }
        if (!cert_w_u16(f, r->meta_len) ||
            fwrite(an->store->meta_pages[r->meta_page] + r->meta_off, 1, r->meta_len, f) != r->meta_len) {
            free(remap); free(used_cids); fclose(f); return false;
        }
    }
    free(remap);
    free(used_cids);

    /* 2. Write idle-loop and preemptable-node NMI entry edges */
    for (uint32_t i = 0; i < an->n_nodes; i++) {
        const Node *nd = &an->nodes[i];
        if (nd->key.is_idle == 0u) continue;
        if (an->bound_n > 0 && nd->key.ghost_tick >= an->bound_n) continue;
        AbsState ist;
        store_copy(an->store, i, &ist);
        if (an->n_scope > 0 && cert_state_exits_scope(&ist, an->n_scope, an->scope)) continue;

        uint8_t modes[2];
        uint16_t next_gs[2];
        int n_e = 0;
        if (an->bound_n == 0) {
            modes[0] = 1u;
            next_gs[0] = an->has_rank ? nd->key.ghost_tick : GHOST_NONE;
            n_e = 1;
        } else if (nd->key.ghost_tick == GHOST_PRE_START) {
            modes[0] = 0u; next_gs[0] = GHOST_PRE_START;
            modes[1] = 1u; next_gs[1] = 1u;
            n_e = 2;
        } else {
            modes[0] = 1u; next_gs[0] = (uint16_t)(nd->key.ghost_tick + 1u);
            n_e = 1;
        }
        for (int ei = 0; ei < n_e; ei++) {
            AbsState nmi_st;
            StepDiag d;
            memset(&d, 0, sizeof(d));
            if (an->bound_n == 0 && !an->has_rank)
                abs_nmi_entry(&ist, nd->key.pc, &nmi_st, &d);
            else
                abs_nmi_entry_ghost(&ist, nd->key.pc, modes[ei], next_gs[ei], &nmi_st, &d);
            uint32_t nmi_ctx = (nd->key.is_idle == 2u)
                ? ctx_push_ro(&an->ctxs, 0u, nd->key.pc, 1, an->max_call_depth) : 0u;
            int32_t tid = (nmi_ctx == UINT32_MAX) ? -1
                : lookup_target_node_ro(an, an->rom.nmi_vec, nmi_ctx, nd->key.part_id, &nmi_st, 0u);
            if (tid < 0 || !store_subset_of(an->store, &nmi_st, (uint32_t)tid)) {
                fprintf(stderr, "Cert error: missing/uncovered NMI target for idle/preempt node %u (mode=%u next_g=%u)\n",
                        i, modes[ei], next_gs[ei]);
                fclose(f); return false;
            }
            if (!cert_w_u32(f, i) || !cert_w_u8(f, modes[ei]) || !cert_w_u8(f, 0u) ||
                !cert_w_u16(f, next_gs[ei]) || !cert_w_u32(f, (uint32_t)tid)) {
                fclose(f); return false;
            }
        }
    }

    /* 3. Write body node transitions (including non-saturated preemptable nodes) */
    for (uint32_t i = 0; i < an->n_nodes; i++) {
        const Node *nd = &an->nodes[i];
        if (nd->key.is_idle == 1u) continue;
        if (nd->key.is_idle == 2u) {
            if (an->bound_n > 0 && nd->key.ghost_tick >= an->bound_n) continue;
            if (an->n_scope > 0 && cert_state_exits_scope(store_load(an->store, i), an->n_scope, an->scope)) continue;
        }

        uint16_t pc = nd->key.pc;
        uint32_t ctx_id = nd->key.ctx_id;
        CallCtx local_ctx = an->ctxs.items[ctx_id];
        uint32_t part_id = nd->key.part_id;
        AbsState cur;
        store_copy(an->store, i, &cur);
        uint16_t straight_steps = 0;
        uint8_t term_kind = CERT_TERM_YIELD;
        CertCollectCtx cc;
        memset(&cc, 0, sizeof(cc));
        cc.an = an;
        cc.ctx_id = ctx_id;

        bool emitted = false;
        for (int step = 0; step < 32768; step++) {
            if (an->n_assume > 0 && !cert_apply_assume(&cur, an->n_assume, an->assume)) {
                term_kind = CERT_TERM_YIELD; emitted = true; break;
            }
            if (!cur.in_reset) {
                bool did_ls = false;
                for (int ri = 0; ri < an->n_local_rules; ri++) {
                    if (an->local_rules[ri].split_ram && an->local_rules[ri].win_lo == pc) {
                        uint16_t sa = an->local_rules[ri].addr;
                        Val sv = cur.ram[sa];
                        int sc = val_count(sv);
                        if (sc > 1 && sc <= 32) {
                            int32_t cid = find_ctx_ro(&an->ctxs, &local_ctx);
                            if (cid < 0) { cc.err = true; emitted = true; did_ls = true; break; }
                            term_kind = CERT_TERM_YIELD;
                            cc.ctx_id = (uint32_t)cid;
                            cc.from_pc = pc; cc.part_id = part_id; cc.is_yield = true;
                            cc.has_extra_split = true;
                            cc.extra_split_addr = sa;
                            for (int w = 0; w < 4; w++) {
                                uint64_t m = sv.w[w];
                                while (m) {
                                    int b = __builtin_ctzll(m); m &= m - 1;
                                    AbsState sub = cur;
                                    sub.ram[sa] = val_const((uint8_t)((w << 6) | b));
                                    for (int r = 0; r < 3; r++) {
                                        if (sub.prov.reg_alias[r] == (int16_t)sa) {
                                            Val *rp = abs_reg_ptr(&sub, r);
                                            *rp = val_meet(*rp, val_rotl(sub.ram[sa], sub.prov.reg_alias_off[r]));
                                        }
                                    }
                                    if (!abs_is_bot(&sub)) {
                                        cert_route_ro(&cc, pc, (uint32_t)cid, part_id, &sub, false, false);
                                    }
                                }
                            }
                            emitted = true;
                            did_ls = true;
                        }
                        break;
                    }
                }
                if (did_ls) break;
            }
            uint8_t opcode = nrom_read(&an->rom, pc);
            InstrInfo inf = CPU6502_TABLE[opcode];

            if (step > 0 && cur.in_reset && (cur.nmi_en & 2u) != 0 && !cur.nmi_inhibit &&
                !(pc == an->idle_pc && opcode == 0x4Cu)) {
                term_kind = CERT_TERM_YIELD;
                cc.ctx_id = 0;
                cc.from_pc = pc; cc.part_id = part_id; cc.is_yield = true;
                AbsState pre_st = cur;
                abs_normalize_preempt(&pre_st);
                cert_route_ro(&cc, pc, 0, part_id, &pre_st, true, 2u);
                emitted = true;
                break;
            }

            if (inf.op == OP_JSR) {
                uint16_t tgt = (uint16_t)(nrom_read(&an->rom, (uint16_t)(pc + 1u)) |
                                          ((uint16_t)nrom_read(&an->rom, (uint16_t)(pc + 2u)) << 8));
                if (tgt >= 0x8000u && an->is_je[tgt - 0x8000u]) {
                    int32_t cid = find_ctx_ro(&an->ctxs, &local_ctx);
                    if (cid < 0) { cc.err = true; emitted = true; break; }
                    term_kind = CERT_TERM_JUMP_ENGINE;
                    cc.ctx_id = (uint32_t)cid;
                    cc.from_pc = pc; cc.part_id = part_id; cc.op = OP_JSR;
                    cc.is_je_call = true; cc.is_yield = false;
                    StepDiag d;
                    abs_step_table_dispatch(&cur, &an->rom, pc, &an->je_info[tgt - 0x8000u],
                                            cert_emit_cb, &cc, &d);
                    emitted = true;
                    break;
                }
                uint16_t ret_pc = (uint16_t)(pc + 3u);
                if (!cur.in_reset && tgt >= 0x8000u && step < 4096 &&
                    !pc_in_local_rule(an, pc) && !pc_in_local_rule(an, tgt) &&
                    !ctx_val_has_ret(&local_ctx, ret_pc)) {
                    /* If a covering target node exists, emit JSR; else inline straight-line */
                    if (an->is_leader[tgt - 0x8000u]) {
                        int32_t cid = find_ctx_ro(&an->ctxs, &local_ctx);
                        if (cid >= 0) {
                            AbsState pcur = cur;
                            CertCollectCtx probe;
                            memset(&probe, 0, sizeof(probe));
                            probe.an = an; probe.ctx_id = (uint32_t)cid;
                            probe.from_pc = pc; probe.part_id = part_id;
                            probe.op = OP_JSR; probe.is_je_call = false; probe.is_yield = false;
                            StepDiag pd;
                            abs_step_instr(&pcur, &an->rom, pc, cert_emit_cb, &probe, &pd);
                            if (!probe.err && probe.n_targets > 0) {
                                term_kind = CERT_TERM_INSTR;
                                cc = probe;
                                emitted = true;
                                break;
                            }
                        }
                    }
                    CertSLCtx sc = { false, 0 };
                    StepDiag d;
                    abs_step_instr(&cur, &an->rom, pc, cert_sl_cb, &sc, &d);
                    straight_steps++;
                    if (!sc.has_single) { term_kind = CERT_TERM_YIELD; emitted = true; break; }
                    ctx_val_push(&local_ctx, ret_pc, -1, an->max_call_depth);
                    pc = sc.single_pc;
                    continue;
                }
            }

            if (inf.op == OP_JMP && inf.mode == AM_JMP_ABS && !cur.in_reset &&
                !cur.nmi_inhibit && !(cur.nmi_disabled && (cur.nmi_en & 2u)) && step < 4096) {
                uint16_t tgt = (uint16_t)(nrom_read(&an->rom, (uint16_t)(pc + 1u)) |
                                          ((uint16_t)nrom_read(&an->rom, (uint16_t)(pc + 2u)) << 8));
                if (tgt >= 0x8000u && tgt > pc &&
                    !pc_in_local_rule(an, pc) && !pc_in_local_rule(an, tgt) &&
                    nrom_read(&an->rom, tgt) != 0x20u) {
                    if (an->is_leader[tgt - 0x8000u]) {
                        int32_t cid = find_ctx_ro(&an->ctxs, &local_ctx);
                        if (cid >= 0) {
                            AbsState pcur = cur;
                            CertCollectCtx probe;
                            memset(&probe, 0, sizeof(probe));
                            probe.an = an; probe.ctx_id = (uint32_t)cid;
                            probe.from_pc = pc; probe.part_id = part_id;
                            probe.op = OP_JMP; probe.is_je_call = false; probe.is_yield = false;
                            StepDiag pd;
                            abs_step_instr(&pcur, &an->rom, pc, cert_emit_cb, &probe, &pd);
                            if (!probe.err && probe.n_targets > 0) {
                                term_kind = CERT_TERM_INSTR;
                                cc = probe;
                                emitted = true;
                                break;
                            }
                        }
                    }
                    straight_steps++;
                    pc = tgt;
                    continue;
                }
            }

            if (inf.op == OP_RTS && !cur.in_reset && step < 4096) {
                uint8_t sv, lo, hi;
                if (val_is_const(cur.s, &sv) &&
                    val_is_const(cur.ram[0x0100u | (uint8_t)(sv + 1u)], &lo) &&
                    val_is_const(cur.ram[0x0100u | (uint8_t)(sv + 2u)], &hi)) {
                    uint16_t ret_pc = (uint16_t)((uint16_t)(lo | ((uint16_t)hi << 8)) + 1u);
                    if (ret_pc >= 0x8000u &&
                        !pc_in_local_rule(an, pc) && !pc_in_local_rule(an, ret_pc) &&
                        CPU6502_TABLE[nrom_read(&an->rom, ret_pc)].mode != AM_REL &&
                        nrom_read(&an->rom, ret_pc) != 0x20u) {
                        if (an->is_leader[ret_pc - 0x8000u]) {
                            int32_t cid = find_ctx_ro(&an->ctxs, &local_ctx);
                            if (cid >= 0) {
                                AbsState pcur = cur;
                                CertCollectCtx probe;
                                memset(&probe, 0, sizeof(probe));
                                probe.an = an; probe.ctx_id = (uint32_t)cid;
                                probe.from_pc = pc; probe.part_id = part_id;
                                probe.op = OP_RTS; probe.is_je_call = false; probe.is_yield = false;
                                StepDiag pd;
                                abs_step_instr(&pcur, &an->rom, pc, cert_emit_cb, &probe, &pd);
                                if (!probe.err && probe.n_targets > 0) {
                                    term_kind = CERT_TERM_INSTR;
                                    cc = probe;
                                    emitted = true;
                                    break;
                                }
                            }
                        }
                        CertSLCtx sc = { false, 0 };
                        StepDiag d;
                        abs_step_instr(&cur, &an->rom, pc, cert_sl_cb, &sc, &d);
                        straight_steps++;
                        if (!sc.has_single) { term_kind = CERT_TERM_YIELD; emitted = true; break; }
                        ctx_val_pop(&local_ctx, ret_pc);
                        pc = sc.single_pc;
                        continue;
                    }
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
                    cur.nmi_inhibit = 0;
                    uint8_t rel = nrom_read(&an->rom, (uint16_t)(pc + 1u));
                    uint16_t fall_pc = (uint16_t)(pc + 2u);
                    uint16_t next_pc = can_take ? (uint16_t)(fall_pc + (int8_t)rel) : fall_pc;
                    straight_steps++;
                    if (!abs_refine_branch(&cur, &an->rom, inf.op, can_take)) {
                        term_kind = CERT_TERM_YIELD;
                        emitted = true;
                        break;
                    }
                    pc = next_pc;
                    continue;
                }
            }

            bool is_cf = (inf.op == OP_ILL || inf.op == OP_JMP || inf.op == OP_JSR ||
                          inf.op == OP_RTS || inf.op == OP_RTI || inf.op == OP_BRK ||
                          inf.mode == AM_REL);
            if (is_cf) {
                int32_t cid = find_ctx_ro(&an->ctxs, &local_ctx);
                if (cid < 0) {
                    if (inf.op == OP_RTI || (inf.op == OP_JMP && cur.in_reset != 0)) cid = 0;
                    else { cc.err = true; emitted = true; break; }
                }
                term_kind = CERT_TERM_INSTR;
                cc.ctx_id = (uint32_t)cid;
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
            if (!sc.has_single || (an->n_assume > 0 && !cert_apply_assume(&cur, an->n_assume, an->assume))) {
                term_kind = CERT_TERM_YIELD;
                emitted = true;
                break;
            }
            uint16_t next_pc = sc.single_pc;
            if (an->part_cfg.live && an->part_cfg.n > 0 && !cur.in_reset && d.ram_written) {
                bool hit_part = false;
                for (int pi = 0; pi < an->part_cfg.n; pi++) {
                    if (an->part_cfg.idle_only[pi]) continue;
                    uint16_t pa = an->part_cfg.addrs[pi] & 0x07FFu;
                    if (pa >= d.write_min && pa <= d.write_max) { hit_part = true; break; }
                }
                if (hit_part) {
                    const PartKey *cur_pk = &an->parts.items[part_id];
                    PartKey npk;
                    memset(&npk, 0, sizeof(npk));
                    bool need_split = false;
                    for (int pi = 0; pi < an->part_cfg.n; pi++) {
                        if (an->part_cfg.idle_only[pi]) {
                            if ((cur_pk->valid_mask & (1u << pi)) &&
                                part_guard_holds(&an->part_cfg, pi, &cur)) {
                                npk.vals[pi] = cur_pk->vals[pi];
                                npk.valid_mask |= (uint32_t)(1u << pi);
                            }
                            continue;
                        }
                        if (!part_guard_holds(&an->part_cfg, pi, &cur)) continue;
                        uint16_t raw = an->part_cfg.addrs[pi];
                        Val pv = cur.ram[raw & 0x07FFu];
                        int cnt = val_count(pv);
                        if (cnt == 0) { emitted = true; break; }
                        uint8_t mb = (uint8_t)((raw & CERT_SPLIT_MOD_MASK) >> CERT_SPLIT_MOD_SHIFT);
                        if (mb >= 1u && mb <= 4u) {
                            uint8_t mask = (uint8_t)((1u << mb) - 1u);
                            int found_rem = -1;
                            bool multi = false;
                            for (int rem = 0; rem < (1 << mb); rem++) {
                                if (!val_is_bot(val_meet(pv, cert_mod_mask_val(mb, (uint8_t)rem)))) {
                                    if (found_rem >= 0) { multi = true; break; }
                                    found_rem = rem;
                                }
                            }
                            if (multi) { need_split = true; break; }
                            npk.vals[pi] = (uint8_t)(found_rem & mask);
                            npk.valid_mask |= (uint32_t)(1u << pi);
                        } else if (raw & CERT_SPLIT_PRED_BIT) {
                            bool has0 = val_has(pv, 0);
                            bool has_nz = !val_is_bot(val_meet(pv, val_range(1, 255)));
                            if (has0 && has_nz) { need_split = true; break; }
                            npk.vals[pi] = has0 ? 0u : 1u;
                            npk.valid_mask |= (uint32_t)(1u << pi);
                        } else if (cnt == 1) {
                            npk.vals[pi] = val_min(pv);
                            npk.valid_mask |= (uint32_t)(1u << pi);
                        } else if (cnt > 32) {
                            npk.vals[pi] = 0;
                        } else {
                            need_split = true;
                            break;
                        }
                    }
                    if (emitted) break;
                    if (need_split) {
                        int32_t cid = find_ctx_ro(&an->ctxs, &local_ctx);
                        if (cid < 0) { cc.err = true; emitted = true; break; }
                        term_kind = CERT_TERM_YIELD;
                        cc.ctx_id = (uint32_t)cid;
                        cc.from_pc = next_pc; cc.part_id = part_id; cc.is_yield = true;
                        cert_route_ro(&cc, next_pc, (uint32_t)cid, part_id, &cur, true, false);
                        emitted = true;
                        break;
                    }
                    int32_t npid = find_part_ro(&an->parts, &npk);
                    if (npid >= 0) part_id = (uint32_t)npid;
                }
            }
            if (next_pc >= 0x8000u && an->is_leader[next_pc - 0x8000u] &&
                !(cur.in_reset && an->idle_found && next_pc == an->idle_pc)) {
                int32_t cid = find_ctx_ro(&an->ctxs, &local_ctx);
                if (cid >= 0) {
                    CertCollectCtx probe;
                    memset(&probe, 0, sizeof(probe));
                    probe.an = an; probe.ctx_id = (uint32_t)cid; probe.part_id = part_id;
                    probe.from_pc = next_pc; probe.is_yield = true;
                    cert_route_ro(&probe, next_pc, (uint32_t)cid, part_id, &cur, false, false);
                    if (!probe.err && probe.n_targets > 0) {
                        term_kind = CERT_TERM_YIELD;
                        cc = probe;
                        emitted = true;
                        break;
                    }
                }
            }
            pc = next_pc;
        }
        if (!emitted) {
            int32_t cid = find_ctx_ro(&an->ctxs, &local_ctx);
            if (cid < 0) { cc.err = true; }
            else {
                term_kind = CERT_TERM_YIELD;
                cc.ctx_id = (uint32_t)cid;
                cc.from_pc = pc; cc.part_id = part_id; cc.is_yield = true;
                cert_route_ro(&cc, pc, (uint32_t)cid, part_id, &cur, false, false);
            }
        }
        if (cc.err) {
            fprintf(stderr, "Cert error: failed to collect targets for body node %u (pc=$%04X)\n",
                    i, nd->key.pc);
            fclose(f); return false;
        }
        uint8_t n_splits = 0u;
        uint16_t split_list[CERT_MAX_SPLITS];
        if (cc.has_extra_split && n_splits < CERT_MAX_SPLITS) {
            split_list[n_splits++] = cc.extra_split_addr;
        }
        for (int k = 0; k < an->part_cfg.n && n_splits < CERT_MAX_SPLITS; k++) {
            if (cc.split_mask & (1u << k)) {
                if (cc.has_extra_split && an->part_cfg.addrs[k] == cc.extra_split_addr) continue;
                split_list[n_splits++] = an->part_cfg.addrs[k];
            }
        }
        if (!cert_w_u32(f, i) ||
            !cert_w_u16(f, straight_steps) ||
            !cert_w_u8(f, term_kind) ||
            !cert_w_u8(f, n_splits)) {
            fclose(f); return false;
        }
        for (uint8_t k = 0; k < n_splits; k++) {
            if (!cert_w_u16(f, split_list[k])) { fclose(f); return false; }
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
                abs_join(&joined, store_load(an->store, i));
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
        AbsState cur;
        store_copy(an->store, i, &cur);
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
                    pc = next_pc;
                    continue;
                }
                break;
            }
            bool is_cf = (inf.op == OP_ILL || inf.op == OP_RTI || inf.op == OP_BRK ||
                          (inf.op == OP_JMP && inf.mode != AM_JMP_ABS));
            if (inf.op == OP_JMP && inf.mode == AM_JMP_ABS) {
                uint16_t tgt = (uint16_t)(nrom_read(&an->rom, (uint16_t)(pc + 1u)) |
                                          ((uint16_t)nrom_read(&an->rom, (uint16_t)(pc + 2u)) << 8));
                if (tgt <= pc || tgt < 0x8000u || an->is_leader[tgt - 0x8000u]) is_cf = true;
            } else if (inf.op == OP_JSR) {
                uint16_t tgt = (uint16_t)(nrom_read(&an->rom, (uint16_t)(pc + 1u)) |
                                          ((uint16_t)nrom_read(&an->rom, (uint16_t)(pc + 2u)) << 8));
                if (tgt < 0x8000u || an->is_leader[tgt - 0x8000u] || step >= 4096) is_cf = true;
            } else if (inf.op == OP_RTS) {
                uint8_t sv, lo, hi;
                if (step >= 4096 || !val_is_const(cur.s, &sv) ||
                    !val_is_const(cur.ram[0x0100u | (uint8_t)(sv + 1u)], &lo) ||
                    !val_is_const(cur.ram[0x0100u | (uint8_t)(sv + 2u)], &hi)) {
                    is_cf = true;
                } else {
                    uint16_t r = (uint16_t)((uint16_t)(lo | ((uint16_t)hi << 8)) + 1u);
                    if (r < 0x8000u || an->is_leader[r - 0x8000u]) is_cf = true;
                }
            }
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
            abs_join(&joined, store_load(an->store, i));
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
    if (an->bound_n > 0) {
        int pre_idle = 0, active_idle = 0, sat_idle = 0;
        for (uint32_t i = 0; i < an->n_nodes; i++) {
            if (!an->nodes[i].key.is_idle) continue;
            uint16_t g = an->nodes[i].key.ghost_tick;
            if (g == GHOST_PRE_START) pre_idle++;
            else if (g == an->bound_n) sat_idle++;
            else active_idle++;
        }
        printf("bound: N=%u pre_idle=%d active_idle=%d sat_idle=%d goal_clauses=%d\n",
               an->bound_n, pre_idle, active_idle, sat_idle, an->n_goal);
    }
    if (an->has_rank) {
        int in_idle = 0, ex_idle = 0;
        uint32_t min_r = UINT32_MAX, max_r = 0;
        int32_t max_ek[CERT_MAX_EXIT_KINDS];
        for (int k = 0; k < CERT_MAX_EXIT_KINDS; k++) max_ek[k] = -1;
        int32_t other_max = -1;
        for (uint32_t i = 0; i < an->n_nodes; i++) {
            if (an->nodes[i].key.is_idle != 1u) continue;
            const AbsState *ist = store_load(an->store, i);
            uint16_t r = an->nodes[i].key.ghost_tick;
            if (cert_state_exits_scope(ist, an->n_scope, an->scope)) {
                ex_idle++;
                for (int k = 0; k < an->n_exit_kinds; k++) {
                    if (cert_exit_kind_can_match(ist, &an->exit_kinds[k])) {
                        if ((int32_t)r > max_ek[k]) max_ek[k] = (int32_t)r;
                    }
                }
                if (cert_state_has_unnamed_exit(ist, an->n_exit_kinds, an->exit_kinds) &&
                    (int32_t)r > other_max) other_max = (int32_t)r;
            } else {
                in_idle++;
                if (r < min_r) min_r = r;
                if (r > max_r) max_r = r;
            }
        }
        printf("rank: D=%u target=%u in_scope_idle=%d exit_idle=%d r_range=[%u..%u]",
               an->rank.divisor, an->rank.target, in_idle, ex_idle,
               in_idle ? min_r : 0u, max_r);
        if (an->n_exit_kinds > 0 || other_max >= 0) {
            printf(" exits=[");
            bool first = true;
            for (int k = 0; k < an->n_exit_kinds; k++) {
                if (!first) printf(",");
                first = false;
                if (max_ek[k] < 0) printf("%s:unreach", an->exit_kinds[k].name);
                else printf("%s:max_r=%d", an->exit_kinds[k].name, max_ek[k]);
            }
            if (other_max >= 0) {
                if (!first) printf(",");
                printf("other:max_r=%d", other_max);
            }
            printf("]");
        }
        printf("\n");
    }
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
        } else if (strcmp(argv[i], "--init-abs") == 0 && i + 1 < argc) {
            an->init_abs_path = argv[++i];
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
        } else if (strcmp(argv[i], "--rel-diff") == 0 && i + 1 < argc) {
            /* Format: A-B[,A-B...] in hex (tracks (ram[A] - ram[B]) mod 256) */
            const char *p = argv[++i];
            while (*p && an->n_rel_diff < MAX_REL_DIFF) {
                char *e1 = NULL, *e2 = NULL;
                unsigned long a = strtoul(p, &e1, 16);
                if (e1 == p || *e1 != '-') break;
                unsigned long b = strtoul(e1 + 1, &e2, 16);
                if (e2 == e1 + 1) break;
                an->rel_diff[an->n_rel_diff].addr_a = (uint16_t)(a & 0x07FFu);
                an->rel_diff[an->n_rel_diff].addr_b = (uint16_t)(b & 0x07FFu);
                an->n_rel_diff++;
                p = e2;
                if (*p == ',') p++;
            }
        } else if (strcmp(argv[i], "--rel-budget") == 0 && i + 1 < argc) {
            /* Format: CTR:LO-HI:W1[/W2][,...] in hex (tracks ram[CTR] + count([LO..HI] in {W1,W2})) */
            const char *p = argv[++i];
            while (*p && an->n_rel_bud < MAX_REL_BUDGET) {
                char *e1 = NULL, *e2 = NULL, *e3 = NULL, *e4 = NULL;
                unsigned long ctr = strtoul(p, &e1, 16);
                if (e1 == p || *e1 != ':') break;
                unsigned long lo = strtoul(e1 + 1, &e2, 16);
                if (e2 == e1 + 1 || *e2 != '-') break;
                unsigned long hi = strtoul(e2 + 1, &e3, 16);
                if (e3 == e2 + 1 || *e3 != ':') break;
                unsigned long w1 = strtoul(e3 + 1, &e4, 16);
                if (e4 == e3 + 1) break;
                unsigned long w2 = w1;
                p = e4;
                if (*p == '/') {
                    char *e5 = NULL;
                    w2 = strtoul(p + 1, &e5, 16);
                    if (e5 == p + 1) break;
                    p = e5;
                }
                an->rel_bud[an->n_rel_bud].ctr_addr = (uint16_t)(ctr & 0x07FFu);
                an->rel_bud[an->n_rel_bud].reg_lo   = (uint16_t)(lo & 0x07FFu);
                an->rel_bud[an->n_rel_bud].reg_hi   = (uint16_t)(hi & 0x07FFu);
                an->rel_bud[an->n_rel_bud].watch1   = (uint8_t)(w1 & 0xFFu);
                an->rel_bud[an->n_rel_bud].watch2   = (uint8_t)(w2 & 0xFFu);
                an->n_rel_bud++;
                if (*p == ',') p++;
            }
        } else if (strcmp(argv[i], "--write-cert") == 0 && i + 1 < argc) {
            an->cert_out_path = argv[++i];
        } else if (strcmp(argv[i], "--assume") == 0 && i + 1 < argc) {
            const char *p = argv[++i];
            while (*p && an->n_assume < CERT_MAX_ASSUME) {
                char *end = NULL;
                unsigned long a = strtoul(p, &end, 16);
                if (end == p) break;
                uint8_t op = ASSUME_EQ;
                if (end[0] == '!' && end[1] == '=') { op = ASSUME_NE; end += 2; }
                else if (end[0] == '!') { op = ASSUME_NE; end += 1; }
                else if (end[0] == '<' && end[1] == '=') { op = ASSUME_LE; end += 2; }
                else if (end[0] == '<') { op = ASSUME_LT; end += 1; }
                else if (end[0] == '>' && end[1] == '=') { op = ASSUME_GE; end += 2; }
                else if (end[0] == '>') { op = ASSUME_GT; end += 1; }
                else if (end[0] == '=') { op = ASSUME_EQ; end += 1; }
                else break;
                char *end2 = NULL;
                unsigned long v = strtoul(end, &end2, 16);
                if (end2 == end) break;
                an->assume[an->n_assume].addr = (uint16_t)(a & 0x07FFu);
                an->assume[an->n_assume].val  = (uint8_t)(v & 0xFFu);
                an->assume[an->n_assume].op   = op;
                an->n_assume++;
                p = end2;
                if (*p == ',') p++;
            }
        } else if (strcmp(argv[i], "--widen-thresh") == 0 && i + 1 < argc) {
            an->widen_thresh = atoi(argv[++i]);
        } else if (strcmp(argv[i], "--no-widen") == 0 && i + 1 < argc) {
            parse_addr_mask(argv[++i], an->no_widen_mask);
        } else if (strcmp(argv[i], "--scope") == 0 && i + 1 < argc) {
            an->n_scope = parse_clauses(argv[++i], an->scope);
        } else if (strcmp(argv[i], "--bound") == 0 && i + 1 < argc) {
            an->bound_n = (uint16_t)strtoul(argv[++i], NULL, 10);
        } else if (strcmp(argv[i], "--rank") == 0 && i + 1 < argc) {
            /* Format: ADDR[,ADDR...]:TARGET:DIV (addrs hex, target/div decimal or 0x) */
            const char *p = argv[++i];
            memset(&an->rank, 0, sizeof(an->rank));
            while (*p && *p != ':' && an->rank.n_bytes < CERT_MAX_RANK_BYTES) {
                char *end = NULL;
                unsigned long a = strtoul(p, &end, 16);
                if (end == p) break;
                an->rank.addrs[an->rank.n_bytes++] = (uint16_t)(a & 0x07FFu);
                p = end;
                if (*p == ',') p++;
            }
            if (*p == ':') {
                char *e1 = NULL, *e2 = NULL;
                unsigned long tgt = strtoul(p + 1, &e1, 0);
                if (e1 != p + 1 && *e1 == ':') {
                    unsigned long div = strtoul(e1 + 1, &e2, 0);
                    if (e2 != e1 + 1 && div > 0 && an->rank.n_bytes > 0) {
                        an->rank.target = (uint32_t)tgt;
                        an->rank.divisor = (uint32_t)div;
                        an->has_rank = true;
                    }
                }
            }
            if (!an->has_rank) {
                fprintf(stderr, "Error: invalid --rank syntax (expected ADDR[,ADDR...]:TARGET:DIV)\n");
                free(an); return 2;
            }
        } else if (strcmp(argv[i], "--exit-kind") == 0 && i + 1 < argc) {
            /* Format: name:ADDR=VAL[,ADDR!VAL...][;name2:...] */
            const char *p = argv[++i];
            while (*p && an->n_exit_kinds < CERT_MAX_EXIT_KINDS) {
                const char *colon = strchr(p, ':');
                if (!colon || colon == p) break;
                CertExitKind *ek = &an->exit_kinds[an->n_exit_kinds];
                memset(ek, 0, sizeof(*ek));
                size_t nlen = (size_t)(colon - p);
                if (nlen > 15) nlen = 15;
                memcpy(ek->name, p, nlen);
                ek->name[nlen] = '\0';
                p = colon + 1;
                while (*p && *p != ';' && ek->n_clauses < CERT_MAX_EXIT_CLAUSES) {
                    char *e1 = NULL, *e2 = NULL;
                    unsigned long a = strtoul(p, &e1, 16);
                    if (e1 == p || (*e1 != '=' && *e1 != '!')) break;
                    uint8_t is_neq = (*e1 == '!') ? 1u : 0u;
                    unsigned long v = strtoul(e1 + 1, &e2, 16);
                    if (e2 == e1 + 1) break;
                    ek->clauses[ek->n_clauses].addr = (uint16_t)(a & 0x07FFu);
                    ek->clauses[ek->n_clauses].val = (uint8_t)(v & 0xFFu);
                    ek->clauses[ek->n_clauses].is_neq = is_neq;
                    ek->n_clauses++;
                    p = e2;
                    if (*p == ',') p++;
                }
                if (ek->n_clauses > 0) an->n_exit_kinds++;
                if (*p == ';') p++;
            }
        } else if (strcmp(argv[i], "--goal") == 0 && i + 1 < argc) {
            an->n_goal = parse_clauses(argv[++i], an->goal);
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

    if (an->bound_n > 0 && an->n_goal == 0) {
        fprintf(stderr, "Error: --bound N requires --goal ADDR=VAL[,...]\n");
        free(an);
        return 2;
    }
    if (an->bound_n > 0 && an->n_scope > 0) {
        fprintf(stderr, "Error: --bound cannot be combined with --scope\n");
        free(an);
        return 2;
    }
    if (an->has_rank) {
        if (an->bound_n > 0) {
            fprintf(stderr, "Error: --rank cannot be combined with --bound\n");
            free(an); return 2;
        }
        if (an->n_scope == 0) {
            fprintf(stderr, "Error: --rank requires --scope\n");
            free(an); return 2;
        }
        if ((an->rank.target / an->rank.divisor) >= GHOST_NONE) {
            fprintf(stderr, "Error: --rank target/divisor must be < %u\n", GHOST_NONE);
            free(an); return 2;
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
