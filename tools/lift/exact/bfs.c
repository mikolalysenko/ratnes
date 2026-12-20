/*
 * bfs.c — Exact/keyed BFS (Section 5) and multi-threaded 65,536-button sweep (Section 4).
 */

#include "bfs.h"

#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

static double now_sec(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec * 1e-9;
}

static int default_threads(int requested) {
    if (requested > 0) return requested;
    long n = sysconf(_SC_NPROCESSORS_ONLN);
    if (n < 1) n = 1;
    if (n > 16) n = 16;
    return (int)n;
}

typedef struct {
    uint64_t wmask[LIFT_RAM_SIZE / 8]; /* 256 64-bit word masks */
    uint16_t active_words[LIFT_RAM_SIZE / 8];
    int n_active_words;
    uint16_t addrs[LIFT_RAM_SIZE];
    uint8_t masks[LIFT_RAM_SIZE];
    int len;
    int full_ram; /* 1 iff all 2048 bytes have mask 0xFF */
} KeySpec;

static void build_key_spec(const uint8_t byte_mask[LIFT_RAM_SIZE], KeySpec *ks) {
    memset(ks, 0, sizeof(*ks));
    int all_ff = 1;
    for (int a = 0; a < LIFT_RAM_SIZE; a++) {
        if (byte_mask[a] != 0xFFu) all_ff = 0;
        if (byte_mask[a] != 0) {
            ks->addrs[ks->len] = (uint16_t)a;
            ks->masks[ks->len] = byte_mask[a];
            ks->len++;
        }
    }
    memcpy(ks->wmask, byte_mask, LIFT_RAM_SIZE);
    for (int w = 0; w < LIFT_RAM_SIZE / 8; w++) {
        if (ks->wmask[w] != 0) {
            ks->active_words[ks->n_active_words++] = (uint16_t)w;
        }
    }
    ks->full_ram = all_ff;
}

static inline uint64_t hash_key_spec(const uint8_t *ram, const KeySpec *ks) {
    uint64_t h = 14695981039346656037ULL;
    const uint64_t *rw = (const uint64_t *)ram;
    if (ks->full_ram) {
        for (int i = 0; i < LIFT_RAM_SIZE / 8; i++) {
            h ^= rw[i];
            h *= 1099511628211ULL;
        }
    } else {
        for (int i = 0; i < ks->n_active_words; i++) {
            int w = ks->active_words[i];
            h ^= (rw[w] & ks->wmask[w]);
            h *= 1099511628211ULL;
        }
    }
    h ^= h >> 33;
    h *= 0xFF51AFD7ED558CCDULL;
    h ^= h >> 33;
    return h;
}

static inline int eq_key_spec(const uint8_t *a, const uint8_t *b, const KeySpec *ks) {
    if (ks->full_ram) return memcmp(a, b, LIFT_RAM_SIZE) == 0;
    const uint64_t *aw = (const uint64_t *)a;
    const uint64_t *bw = (const uint64_t *)b;
    for (int i = 0; i < ks->n_active_words; i++) {
        int w = ks->active_words[i];
        if (((aw[w] ^ bw[w]) & ks->wmask[w]) != 0) return 0;
    }
    return 1;
}

static inline int eq_ram_vs_packed(const uint8_t *ram, const uint64_t *packed, const KeySpec *ks) {
    const uint64_t *rw = (const uint64_t *)ram;
    for (int i = 0; i < ks->n_active_words; i++) {
        int w = ks->active_words[i];
        if ((rw[w] & ks->wmask[w]) != packed[i]) return 0;
    }
    return 1;
}

static inline void pack_key_words(const uint8_t *ram, const KeySpec *ks, uint64_t *dst) {
    const uint64_t *rw = (const uint64_t *)ram;
    for (int i = 0; i < ks->n_active_words; i++) {
        int w = ks->active_words[i];
        dst[i] = rw[w] & ks->wmask[w];
    }
}

/* ==================== Section 5: Exact & Budgeted BFS ==================== */

typedef struct {
    uint32_t idx;
    uint32_t h32;
} HtSlot;

typedef struct {
    LiftState *states;
    size_t count;
    size_t cap;

    HtSlot *slots;
    size_t ht_cap;

    const KeySpec *ks;
    size_t max_bytes;
    size_t fixed_overhead;
    int oom;
} LayerSet;

static int ls_init(LayerSet *ls, const KeySpec *ks, size_t max_bytes, size_t fixed_overhead) {
    memset(ls, 0, sizeof(*ls));
    ls->ks = ks;
    ls->max_bytes = max_bytes;
    ls->fixed_overhead = fixed_overhead;

    ls->cap = 1024;
    ls->ht_cap = 4096;
    if (fixed_overhead + ls->cap * sizeof(LiftState) + ls->ht_cap * sizeof(HtSlot) > max_bytes) {
        ls->oom = 1;
        return -1;
    }
    ls->states = (LiftState *)malloc(ls->cap * sizeof(LiftState));
    ls->slots = (HtSlot *)calloc(ls->ht_cap, sizeof(HtSlot));
    if (!ls->states || !ls->slots) {
        free(ls->states);
        free(ls->slots);
        ls->states = NULL;
        ls->slots = NULL;
        ls->oom = 1;
        return -1;
    }
    return 0;
}

static void ls_free_ht(LayerSet *ls) {
    free(ls->slots);
    ls->slots = NULL;
    ls->ht_cap = 0;
}

static void ls_free_all(LayerSet *ls) {
    free(ls->states);
    free(ls->slots);
    memset(ls, 0, sizeof(*ls));
}

static int ls_rehash(LayerSet *ls, size_t new_ht_cap) {
    size_t cur_state_bytes = ls->cap * sizeof(LiftState);
    if (ls->fixed_overhead + cur_state_bytes + new_ht_cap * sizeof(HtSlot) > ls->max_bytes) {
        ls->oom = 1;
        return -1;
    }
    HtSlot *ns = (HtSlot *)calloc(new_ht_cap, sizeof(HtSlot));
    if (!ns) {
        ls->oom = 1;
        return -1;
    }
    size_t mask = new_ht_cap - 1;
    for (size_t i = 0; i < ls->count; i++) {
        uint64_t h = hash_key_spec(ls->states[i].ram, ls->ks);
        uint32_t h32 = (uint32_t)(h >> 32);
        size_t pos = (size_t)h & mask;
        while (ns[pos].idx != 0) pos = (pos + 1) & mask;
        ns[pos].idx = (uint32_t)(i + 1);
        ns[pos].h32 = h32;
    }
    free(ls->slots);
    ls->slots = ns;
    ls->ht_cap = new_ht_cap;
    return 0;
}

static int ls_insert(LayerSet *ls, const LiftState *st) {
    if (ls->oom) return -1;
    uint64_t h = hash_key_spec(st->ram, ls->ks);
    uint32_t h32 = (uint32_t)(h >> 32);
    size_t mask = ls->ht_cap - 1;
    size_t pos = (size_t)h & mask;
    while (ls->slots[pos].idx != 0) {
        if (ls->slots[pos].h32 == h32) {
            const LiftState *ex = &ls->states[ls->slots[pos].idx - 1];
            if (eq_key_spec(ex->ram, st->ram, ls->ks)) {
                return 0;
            }
        }
        pos = (pos + 1) & mask;
    }

    if (ls->count == ls->cap) {
        size_t ht_bytes = ls->ht_cap * sizeof(HtSlot);
        size_t avail = (ls->max_bytes > ls->fixed_overhead + ht_bytes)
                       ? (ls->max_bytes - ls->fixed_overhead - ht_bytes) : 0;
        size_t max_states = avail / sizeof(LiftState);
        if (max_states <= ls->cap) {
            ls->oom = 1;
            return -1;
        }
        size_t new_cap = ls->cap + (ls->cap < 32768 ? ls->cap : ls->cap / 2);
        if (new_cap > max_states) new_cap = max_states;
        LiftState *tmp = (LiftState *)realloc(ls->states, new_cap * sizeof(LiftState));
        if (!tmp) {
            ls->oom = 1;
            return -1;
        }
        ls->states = tmp;
        ls->cap = new_cap;
    }

    if ((ls->count + 1) * 8 >= ls->ht_cap * 5) {
        if (ls_rehash(ls, ls->ht_cap * 2) != 0) {
            return -1;
        }
        mask = ls->ht_cap - 1;
        pos = (size_t)h & mask;
        while (ls->slots[pos].idx != 0) pos = (pos + 1) & mask;
    }

    ls->states[ls->count] = *st;
    ls->slots[pos].idx = (uint32_t)(ls->count + 1);
    ls->slots[pos].h32 = h32;
    ls->count++;
    return 1;
}

typedef struct {
    const LiftRom *rom;
    const BfsConfig *cfg;
    const LiftState *cur_states;
    size_t cur_count;
    int depth;
    const KeySpec *ks;

    pthread_mutex_t mu;
    size_t next_idx;
    LayerSet *next_set;
    uint64_t expanded;
    uint64_t pruned;
    uint64_t dups;
    LiftError first_err;
} BfsShared;

static void *bfs_worker(void *arg) {
    BfsShared *sh = (BfsShared *)arg;
    LiftState local_buf[256];
    uint64_t local_h[256];
    const size_t BATCH = 16;

    for (;;) {
        size_t start_i, end_i;
        pthread_mutex_lock(&sh->mu);
        if (sh->next_set->oom || sh->first_err != LIFT_OK || sh->next_idx >= sh->cur_count) {
            pthread_mutex_unlock(&sh->mu);
            break;
        }
        start_i = sh->next_idx;
        end_i = start_i + BATCH;
        if (end_i > sh->cur_count) end_i = sh->cur_count;
        sh->next_idx = end_i;
        pthread_mutex_unlock(&sh->mu);

        uint64_t loc_exp = 0, loc_pruned = 0, loc_dup = 0;

        for (size_t pi = start_i; pi < end_i; pi++) {
            const LiftState *parent = &sh->cur_states[pi];
            int n_loc = 0;
            uint16_t ht_idx[512];
            memset(ht_idx, 0, sizeof(ht_idx));

            for (int p1 = 0; p1 < 256; p1++) {
                LiftState child = *parent;
                LiftError err = lift_step_fast(sh->rom, &child, (uint8_t)p1, 0u);
                loc_exp++;
                if (__builtin_expect(err != LIFT_OK, 0)) {
                    pthread_mutex_lock(&sh->mu);
                    if (sh->first_err == LIFT_OK) sh->first_err = err;
                    pthread_mutex_unlock(&sh->mu);
                    return NULL;
                }
                if (sh->cfg->use_budget) {
                    uint16_t pos = (uint16_t)(((uint16_t)child.ram[sh->cfg->pos_hi_addr] << 8) |
                                              child.ram[sh->cfg->pos_lo_addr]);
                    uint16_t ref = sh->cfg->ref_pos[sh->depth];
                    if ((int)pos + sh->cfg->budget_W < (int)ref) {
                        loc_pruned++;
                        continue;
                    }
                }
                uint64_t h = hash_key_spec(child.ram, sh->ks);
                uint32_t slot = (uint32_t)h & 511u;
                int dup = 0;
                while (ht_idx[slot] != 0) {
                    int k = ht_idx[slot] - 1;
                    if (local_h[k] == h && eq_key_spec(local_buf[k].ram, child.ram, sh->ks)) {
                        dup = 1;
                        break;
                    }
                    slot = (slot + 1u) & 511u;
                }
                if (dup) {
                    loc_dup++;
                } else {
                    local_buf[n_loc] = child;
                    local_h[n_loc] = h;
                    ht_idx[slot] = (uint16_t)(n_loc + 1);
                    n_loc++;
                }
            }

            pthread_mutex_lock(&sh->mu);
            sh->expanded += loc_exp; loc_exp = 0;
            sh->pruned += loc_pruned; loc_pruned = 0;
            sh->dups += loc_dup; loc_dup = 0;
            if (!sh->next_set->oom) {
                for (int k = 0; k < n_loc; k++) {
                    int rc = ls_insert(sh->next_set, &local_buf[k]);
                    if (rc == 0) sh->dups++;
                    else if (rc < 0) break;
                }
            }
            int stop = sh->next_set->oom || sh->first_err != LIFT_OK;
            pthread_mutex_unlock(&sh->mu);
            if (stop) return NULL;
        }
    }
    return NULL;
}

int bfs_run(const LiftRom *rom, const LiftState *start_state, const BfsConfig *cfg, FILE *out) {
    KeySpec ks;
    build_key_spec(cfg->key_byte_mask, &ks);
    int key_bits = 0;
    for (int i = 0; i < ks.len; i++) key_bits += __builtin_popcount((unsigned)ks.masks[i]);
    int nthreads = default_threads(cfg->num_threads);

    LiftState *cur_states = (LiftState *)malloc(sizeof(LiftState));
    if (!cur_states) return -1;
    cur_states[0] = *start_state;
    size_t cur_count = 1;

    fprintf(out, "bfs_config: key_bytes=%d key_bits=%d max_depth=%d max_mem_mb=%zu threads=%d budget=%s",
            ks.len, key_bits, cfg->max_depth, cfg->max_mem_bytes / (1024u * 1024u), nthreads,
            cfg->use_budget ? "yes" : "no");
    if (cfg->use_budget) {
        fprintf(out, " pos=%04X:%04X W=%d", cfg->pos_hi_addr, cfg->pos_lo_addr, cfg->budget_W);
    }
    fprintf(out, "\n");
    fprintf(out, "depth 0 states 1\n");
    fflush(out);

    for (int d = 1; d <= cfg->max_depth; d++) {
        double t0 = now_sec();
        size_t cur_bytes = cur_count * sizeof(LiftState);
        LayerSet next_set;
        if (ls_init(&next_set, &ks, cfg->max_mem_bytes, cur_bytes) != 0) {
            fprintf(out, "depth %d OOM before start (cur_bytes=%zu)\n", d, cur_bytes);
            break;
        }

        BfsShared sh;
        memset(&sh, 0, sizeof(sh));
        sh.rom = rom;
        sh.cfg = cfg;
        sh.cur_states = cur_states;
        sh.cur_count = cur_count;
        sh.depth = d;
        sh.ks = &ks;
        sh.next_set = &next_set;
        pthread_mutex_init(&sh.mu, NULL);

        int active_threads = nthreads;
        if ((size_t)active_threads > cur_count) active_threads = (int)cur_count;
        if (active_threads <= 1) {
            bfs_worker(&sh);
        } else {
            pthread_t tids[16];
            for (int i = 0; i < active_threads; i++) {
                pthread_create(&tids[i], NULL, bfs_worker, &sh);
            }
            for (int i = 0; i < active_threads; i++) {
                pthread_join(tids[i], NULL);
            }
        }
        pthread_mutex_destroy(&sh.mu);
        double dt = now_sec() - t0;

        if (sh.first_err != LIFT_OK) {
            fprintf(out, "depth %d ERROR: %s\n", d, lift_error_name(sh.first_err));
            ls_free_all(&next_set);
            free(cur_states);
            return -1;
        }

        size_t peak_mb = (cur_bytes + next_set.cap * sizeof(LiftState) +
                          next_set.ht_cap * sizeof(HtSlot)) / (1024u * 1024u);

        if (next_set.oom) {
            fprintf(out, "depth %d OOM_PARTIAL states>=%zu parents_done=%zu/%zu expanded=%llu pruned=%llu dups=%llu peak_mb=%zu time=%.2fs\n",
                    d, next_set.count, sh.next_idx, cur_count,
                    (unsigned long long)sh.expanded, (unsigned long long)sh.pruned,
                    (unsigned long long)sh.dups, peak_mb, dt);
            fflush(out);
            ls_free_all(&next_set);
            break;
        }

        fprintf(out, "depth %d states %zu expanded %llu pruned %llu dups %llu peak_mb %zu time %.3fs",
                d, next_set.count, (unsigned long long)sh.expanded,
                (unsigned long long)sh.pruned, (unsigned long long)sh.dups, peak_mb, dt);
        if (cfg->use_budget && next_set.count > 0) {
            uint16_t max_pos = 0;
            for (size_t i = 0; i < next_set.count; i++) {
                uint16_t p = (uint16_t)(((uint16_t)next_set.states[i].ram[cfg->pos_hi_addr] << 8) |
                                        next_set.states[i].ram[cfg->pos_lo_addr]);
                if (p > max_pos) max_pos = p;
            }
            fprintf(out, " ref_pos %u max_pos %u", cfg->ref_pos[d], max_pos);
        }
        fprintf(out, "\n");
        fflush(out);

        ls_free_ht(&next_set);
        free(cur_states);
        if (next_set.count == 0) {
            cur_states = NULL;
            cur_count = 0;
            break;
        }
        LiftState *shrunk = (LiftState *)realloc(next_set.states, next_set.count * sizeof(LiftState));
        cur_states = shrunk ? shrunk : next_set.states;
        cur_count = next_set.count;
    }

    free(cur_states);
    return 0;
}

/* ==================== Section 4: 65,536-Button Sweep ==================== */

#define BTN_HT_SIZE (1u << 17)

typedef struct {
    uint32_t gen;
    uint32_t idx;
    uint32_t h32;
} BtnSlot;

typedef struct {
    BtnSlot *ht;
    uint64_t *pool;
    size_t pool_cap;
    size_t words_per_key;
    uint32_t gen;
    uint32_t distinct;
    const KeySpec *ks;
} BtnTable;

static int bt_init(BtnTable *bt, const KeySpec *ks) {
    memset(bt, 0, sizeof(*bt));
    bt->ks = ks;
    bt->words_per_key = (size_t)(ks->n_active_words ? ks->n_active_words : 1);
    bt->pool_cap = 1024;
    bt->ht = (BtnSlot *)calloc(BTN_HT_SIZE, sizeof(BtnSlot));
    bt->pool = (uint64_t *)malloc(bt->pool_cap * bt->words_per_key * sizeof(uint64_t));
    return (bt->ht && bt->pool) ? 0 : -1;
}

static void bt_free(BtnTable *bt) {
    free(bt->ht);
    free(bt->pool);
}

static void bt_reset(BtnTable *bt) {
    bt->gen++;
    if (bt->gen == 0) {
        memset(bt->ht, 0, BTN_HT_SIZE * sizeof(BtnSlot));
        bt->gen = 1;
    }
    bt->distinct = 0;
}

static int bt_add(BtnTable *bt, const uint8_t *ram) {
    uint64_t h = hash_key_spec(ram, bt->ks);
    uint32_t h32 = (uint32_t)(h >> 32);
    uint32_t slot = (uint32_t)h & (BTN_HT_SIZE - 1u);
    while (bt->ht[slot].gen == bt->gen) {
        if (bt->ht[slot].h32 == h32 &&
            eq_ram_vs_packed(ram, bt->pool + (size_t)bt->ht[slot].idx * bt->words_per_key, bt->ks)) {
            return 0;
        }
        slot = (slot + 1u) & (BTN_HT_SIZE - 1u);
    }
    if (bt->distinct == bt->pool_cap) {
        bt->pool_cap *= 2;
        uint64_t *np = (uint64_t *)realloc(bt->pool, bt->pool_cap * bt->words_per_key * sizeof(uint64_t));
        if (!np) return -1;
        bt->pool = np;
    }
    pack_key_words(ram, bt->ks, bt->pool + (size_t)bt->distinct * bt->words_per_key);
    bt->ht[slot].gen = bt->gen;
    bt->ht[slot].idx = bt->distinct;
    bt->ht[slot].h32 = h32;
    bt->distinct++;
    return 1;
}

typedef struct {
    const LiftRom *rom;
    const LiftState *states;
    size_t nsteps;
    KeySpec ks1;
    KeySpec ks2;
    int has_ks2;

    uint32_t *out_65536;
    uint32_t *out_256;
    uint32_t *out2_65536;
    uint32_t *out2_256;

    pthread_mutex_t mu;
    size_t next_step;
    size_t done_steps;
    double t0;
    FILE *progress_out;
    LiftError first_err;
} BtnShared;

static void *buttons_worker(void *arg) {
    BtnShared *sh = (BtnShared *)arg;
    BtnTable bt1, bt2;
    if (bt_init(&bt1, &sh->ks1) != 0) return NULL;
    if (sh->has_ks2 && bt_init(&bt2, &sh->ks2) != 0) {
        bt_free(&bt1);
        return NULL;
    }

    for (;;) {
        size_t s;
        pthread_mutex_lock(&sh->mu);
        if (sh->first_err != LIFT_OK || sh->next_step >= sh->nsteps) {
            pthread_mutex_unlock(&sh->mu);
            break;
        }
        s = sh->next_step++;
        pthread_mutex_unlock(&sh->mu);

        const LiftState *base = &sh->states[s];
        bt_reset(&bt1);
        if (sh->has_ks2) bt_reset(&bt2);
        uint32_t d1_256 = 0, d2_256 = 0;

        for (int p2 = 0; p2 < 256; p2++) {
            for (int p1 = 0; p1 < 256; p1++) {
                LiftState st = *base;
                LiftError err = lift_step_fast(sh->rom, &st, (uint8_t)p1, (uint8_t)p2);
                if (__builtin_expect(err != LIFT_OK, 0)) {
                    pthread_mutex_lock(&sh->mu);
                    if (sh->first_err == LIFT_OK) sh->first_err = err;
                    pthread_mutex_unlock(&sh->mu);
                    goto cleanup;
                }
                if (bt_add(&bt1, st.ram) < 0) goto cleanup;
                if (sh->has_ks2 && bt_add(&bt2, st.ram) < 0) goto cleanup;
            }
            if (p2 == 0) {
                d1_256 = bt1.distinct;
                if (sh->has_ks2) d2_256 = bt2.distinct;
            }
        }

        sh->out_65536[s] = bt1.distinct;
        if (sh->out_256) sh->out_256[s] = d1_256;
        if (sh->has_ks2) {
            sh->out2_65536[s] = bt2.distinct;
            if (sh->out2_256) sh->out2_256[s] = d2_256;
        }

        pthread_mutex_lock(&sh->mu);
        sh->done_steps++;
        if (sh->progress_out && (sh->done_steps % 500 == 0 || sh->done_steps == sh->nsteps)) {
            double dt = now_sec() - sh->t0;
            fprintf(sh->progress_out, "buttons progress: %zu/%zu steps (%.1fs, %.1f steps/s)\n",
                    sh->done_steps, sh->nsteps, dt, (double)sh->done_steps / (dt > 1e-6 ? dt : 1e-6));
            fflush(sh->progress_out);
        }
        pthread_mutex_unlock(&sh->mu);
    }

cleanup:
    bt_free(&bt1);
    if (sh->has_ks2) bt_free(&bt2);
    return NULL;
}

int buttons_sweep(const LiftRom *rom, const LiftState *init_state,
                  const uint8_t *step_p1, const uint8_t *step_p2, size_t nsteps,
                  const uint8_t key_byte_mask[LIFT_RAM_SIZE],
                  const uint8_t *key_byte_mask2,
                  int num_threads,
                  uint32_t *distinct_65536_out, uint32_t *distinct_256_out,
                  uint32_t *distinct2_65536_out, uint32_t *distinct2_256_out,
                  FILE *progress_out) {
    LiftState *states = (LiftState *)malloc(nsteps * sizeof(LiftState));
    if (!states) return -1;

    LiftState cur = *init_state;
    for (size_t s = 0; s < nsteps; s++) {
        states[s] = cur;
        LiftError err = lift_step_fast(rom, &cur, step_p1[s], step_p2[s]);
        if (err != LIFT_OK) {
            free(states);
            return -1;
        }
    }

    BtnShared sh;
    memset(&sh, 0, sizeof(sh));
    sh.rom = rom;
    sh.states = states;
    sh.nsteps = nsteps;
    build_key_spec(key_byte_mask, &sh.ks1);
    if (key_byte_mask2 && distinct2_65536_out) {
        build_key_spec(key_byte_mask2, &sh.ks2);
        sh.has_ks2 = 1;
    }
    sh.out_65536 = distinct_65536_out;
    sh.out_256 = distinct_256_out;
    sh.out2_65536 = distinct2_65536_out;
    sh.out2_256 = distinct2_256_out;
    sh.t0 = now_sec();
    sh.progress_out = progress_out;
    pthread_mutex_init(&sh.mu, NULL);

    int nt = default_threads(num_threads);
    pthread_t tids[16];
    for (int i = 0; i < nt; i++) {
        pthread_create(&tids[i], NULL, buttons_worker, &sh);
    }
    for (int i = 0; i < nt; i++) {
        pthread_join(tids[i], NULL);
    }
    pthread_mutex_destroy(&sh.mu);
    free(states);
    return sh.first_err == LIFT_OK ? 0 : -1;
}
