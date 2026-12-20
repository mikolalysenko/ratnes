/*
 * novelty.c — Coverage-guided novelty tracker, damage measures, and
 *             Theorem R1 / memory-safety oracles for machine L.
 *
 * Operates directly on LiftRom / LiftState (tools/lift/exact/lift.h).
 * Contains no game-specific addresses, values, or tables.
 */

#include "novelty.h"

#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static const uint8_t N_NZ[256] = {
    0x02,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,
    0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,
    0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,
    0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,
    0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,
    0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,
    0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,
    0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,
    0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,
    0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,
    0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,
    0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,
    0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,
    0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,
    0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,
    0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80
};

static inline uint32_t hash32(uint32_t x) {
    x ^= x >> 16;
    x *= 0x7FEB352Du;
    x ^= x >> 15;
    x *= 0x846CA68Bu;
    x ^= x >> 16;
    return x;
}

static inline uint32_t pack_pair(uint16_t pc, uint16_t addr) {
    return 0x80000000u | (((uint32_t)(pc & 0x7FFFu)) << 11) | (uint32_t)(addr & 0x7FFu);
}

static inline uint32_t pack_disp(uint16_t site, uint16_t targ) {
    return 0x40000000u | (((uint32_t)(site & 0x7FFFu)) << 15) | (uint32_t)(targ & 0x7FFFu);
}

static inline uint32_t pack_didx(uint16_t site, uint8_t reg_id, uint8_t val) {
    return 0x40000000u | (((uint32_t)(site & 0x7FFFu)) << 10) |
           (((uint32_t)(reg_id & 3u)) << 8) | (uint32_t)val;
}

static int tbl_insert_non_atomic(uint32_t *tbl, uint32_t mask, uint32_t key) {
    uint32_t idx = hash32(key) & mask;
    for (uint32_t probe = 0; probe <= mask; probe++) {
        uint32_t cur = tbl[idx];
        if (cur == key) return 0;
        if (cur == 0u) {
            tbl[idx] = key;
            return 1;
        }
        idx = (idx + 1u) & mask;
    }
    return 0;
}

static inline int tbl_contains(const uint32_t *tbl, uint32_t mask, uint32_t key) {
    uint32_t idx = hash32(key) & mask;
    for (uint32_t probe = 0; probe < 128u; probe++) {
        uint32_t cur = tbl[idx];
        if (cur == key) return 1;
        if (cur == 0u) return 0;
        idx = (idx + 1u) & mask;
    }
    return 0;
}

static inline int tbl_insert_atomic(_Atomic uint32_t *tbl, uint32_t mask, uint32_t key) {
    uint32_t idx = hash32(key) & mask;
    for (uint32_t probe = 0; probe < 256u; probe++) {
        uint32_t cur = atomic_load_explicit(&tbl[idx], memory_order_relaxed);
        if (cur == key) return 0;
        if (cur == 0u) {
            uint32_t exp = 0u;
            if (atomic_compare_exchange_strong_explicit(
                    &tbl[idx], &exp, key, memory_order_relaxed, memory_order_relaxed)) {
                return 1;
            }
            if (exp == key) return 0;
        }
        idx = (idx + 1u) & mask;
    }
    return 0;
}

void novel_cov_init(NovelCov *cov) {
    memset(cov, 0, sizeof(*cov));
    for (int i = 0; i < 32768; i++) {
        cov->corpus_idx_min[i] = 0xFFFFu;
        cov->corpus_idx_max[i] = 0xFFFFu;
        atomic_init(&cov->search_idx_min[i], 0xFFFFu);
        atomic_init(&cov->search_idx_max[i], 0xFFFFu);
    }
    for (int i = 0; i < NOVEL_MAX_MEAS_WHI; i++) {
        atomic_init(&cov->meas_whi[i].max_addr, 0xFFFFu);
    }
    cov->allow_page1_corpus = 1u;
}

void novel_cov_freeze_corpus(NovelCov *cov) {
    for (uint32_t i = 0; i < NOVEL_PAIR_CAP; i++) {
        atomic_store_explicit(&cov->search_pairs[i], cov->corpus_pairs[i], memory_order_relaxed);
    }
    for (int i = 0; i < 32768; i++) {
        atomic_store_explicit(&cov->search_idx_min[i], cov->corpus_idx_min[i], memory_order_relaxed);
        atomic_store_explicit(&cov->search_idx_max[i], cov->corpus_idx_max[i], memory_order_relaxed);
    }
    for (uint32_t i = 0; i < NOVEL_DISP_CAP; i++) {
        atomic_store_explicit(&cov->search_disp[i], cov->corpus_disp[i], memory_order_relaxed);
    }
    for (uint32_t i = 0; i < NOVEL_DIDX_CAP; i++) {
        atomic_store_explicit(&cov->search_didx[i], cov->corpus_didx[i], memory_order_relaxed);
    }
}

static int parse_hex16_n(const char *s, uint16_t *out) {
    if (!s || !*s) return -1;
    while (*s && isspace((unsigned char)*s)) s++;
    if (s[0] == '$') s++;
    else if (s[0] == '0' && (s[1] == 'x' || s[1] == 'X')) s += 2;
    char *end = NULL;
    unsigned long v = strtoul(s, &end, 16);
    if (!end || end == s) return -1;
    while (*end && isspace((unsigned char)*end)) end++;
    if (*end != '\0' || v > 0xFFFFul) return -1;
    *out = (uint16_t)v;
    return 0;
}

void novel_add_watch_byte(NovelCov *cov, uint16_t addr) {
    addr &= 0x7FFu;
    cov->watch_novel_mask[addr >> 6] |= (1ULL << (addr & 63u));
}

int novel_load_watch_file(NovelCov *cov, const char *path, char *err, size_t errlen) {
    FILE *f = fopen(path, "r");
    if (!f) {
        if (err) snprintf(err, errlen, "cannot open watch file '%s'", path);
        return -1;
    }
    char line[256];
    int lineno = 0;
    while (fgets(line, sizeof(line), f)) {
        lineno++;
        char *p = line;
        while (*p && isspace((unsigned char)*p)) p++;
        if (*p == '\0' || *p == '#') continue;
        /* Strip trailing comments */
        char *hash = strchr(p, '#');
        if (hash) *hash = '\0';
        char *tok = p;
        while (*tok) {
            while (*tok && (isspace((unsigned char)*tok) || *tok == ',')) tok++;
            if (!*tok) break;
            char *end = tok;
            while (*end && !isspace((unsigned char)*end) && *end != ',') end++;
            char saved = *end;
            *end = '\0';
            uint16_t a = 0;
            if (parse_hex16_n(tok, &a) != 0) {
                if (err) snprintf(err, errlen, "%s:%d: bad hex addr '%s'", path, lineno, tok);
                fclose(f);
                return -1;
            }
            novel_add_watch_byte(cov, a);
            *end = saved;
            tok = end;
        }
    }
    fclose(f);
    return 0;
}

static int parse_optional_gate(char *spec, uint8_t *has_gate, uint16_t *gaddr, uint8_t *gval) {
    *has_gate = 0; *gaddr = 0; *gval = 0;
    char *at = strchr(spec, '@');
    if (!at) return 0;
    *at = '\0';
    char *eq = strchr(at + 1, '=');
    if (!eq) return -1;
    *eq = '\0';
    uint16_t ga = 0, gv = 0;
    if (parse_hex16_n(at + 1, &ga) != 0 || parse_hex16_n(eq + 1, &gv) != 0 || gv > 0xFFu) return -1;
    *has_gate = 1;
    *gaddr = (uint16_t)(ga & 0x7FFu);
    *gval = (uint8_t)gv;
    return 0;
}

int novel_add_measure_max(NovelCov *cov, const char *spec, char *err, size_t errlen) {
    if (cov->num_meas_max >= NOVEL_MAX_MEAS_MAX) {
        if (err) snprintf(err, errlen, "too many --measure-max");
        return -1;
    }
    char copy[128];
    snprintf(copy, sizeof(copy), "%s", spec);
    MeasureMax *m = &cov->meas_max[cov->num_meas_max];
    if (parse_optional_gate(copy, &m->has_gate, &m->gate_addr, &m->gate_val) != 0) {
        if (err) snprintf(err, errlen, "bad gate in --measure-max '%s'", spec);
        return -1;
    }
    uint16_t a = 0;
    if (parse_hex16_n(copy, &a) != 0) {
        if (err) snprintf(err, errlen, "bad addr in --measure-max '%s'", spec);
        return -1;
    }
    m->addr = (uint16_t)(a & 0x7FFu);
    atomic_init(&m->max_val, 0u);
    atomic_init(&m->best_pc, 0u);
    cov->num_meas_max++;
    return 0;
}

int novel_add_measure_values(NovelCov *cov, const char *spec, char *err, size_t errlen) {
    if (cov->num_meas_vals >= NOVEL_MAX_MEAS_VALS) {
        if (err) snprintf(err, errlen, "too many --measure-values");
        return -1;
    }
    char copy[128];
    snprintf(copy, sizeof(copy), "%s", spec);
    MeasureValues *m = &cov->meas_vals[cov->num_meas_vals];
    if (parse_optional_gate(copy, &m->has_gate, &m->gate_addr, &m->gate_val) != 0) {
        if (err) snprintf(err, errlen, "bad gate in --measure-values '%s'", spec);
        return -1;
    }
    uint16_t a = 0;
    if (parse_hex16_n(copy, &a) != 0) {
        if (err) snprintf(err, errlen, "bad addr in --measure-values '%s'", spec);
        return -1;
    }
    m->addr = (uint16_t)(a & 0x7FFu);
    for (int i = 0; i < 4; i++) atomic_init(&m->seen_bits[i], 0ULL);
    for (int i = 0; i < 256; i++) atomic_init(&m->writer_pc[i], 0u);
    cov->num_meas_vals++;
    return 0;
}

int novel_add_measure_write_hi(NovelCov *cov, const char *spec, char *err, size_t errlen) {
    if (cov->num_meas_whi >= NOVEL_MAX_MEAS_WHI) {
        if (err) snprintf(err, errlen, "too many write-hi measures");
        return -1;
    }
    char full[512];
    snprintf(full, sizeof(full), "%s", spec);
    int idx = cov->num_meas_whi;
    MeasureWriteHi *m = &cov->meas_whi[idx];
    if (parse_optional_gate(full, &m->has_gate, &m->gate_addr, &m->gate_val) != 0) {
        if (err) snprintf(err, errlen, "bad gate in --measure-write-hi '%s'", spec);
        return -1;
    }
    const char *colon = strchr(full, ':');
    if (!colon) {
        if (err) snprintf(err, errlen, "bad --measure-write-hi '%s' (expected NAME:PC1,PC2,...[@ADDR=VAL])", spec);
        return -1;
    }
    size_t nlen = (size_t)(colon - full);
    if (nlen == 0 || nlen >= sizeof(m->name)) {
        if (err) snprintf(err, errlen, "bad name in '%s'", spec);
        return -1;
    }
    memcpy(m->name, full, nlen);
    m->name[nlen] = '\0';
    m->num_pcs = 0;
    atomic_init(&m->max_addr, 0xFFFFu);
    atomic_init(&m->best_pc, 0u);
    atomic_init(&m->best_val, 0u);

    char copy[512];
    snprintf(copy, sizeof(copy), "%s", colon + 1);
    char *p = copy;
    while (*p) {
        char *c = strchr(p, ',');
        if (c) *c = '\0';
        uint16_t pc = 0;
        if (parse_hex16_n(p, &pc) != 0 || pc < 0x8000u) {
            if (err) snprintf(err, errlen, "bad ROM PC '%s' in '%s'", p, spec);
            return -1;
        }
        if (m->num_pcs < NOVEL_MAX_WHI_PCS) {
            m->pcs[m->num_pcs++] = pc;
            cov->whi_pc_map[pc & 0x7FFFu] |= (uint8_t)(1u << idx);
        }
        if (!c) break;
        p = c + 1;
    }
    if (m->num_pcs == 0) {
        if (err) snprintf(err, errlen, "no PCs in '%s'", spec);
        return -1;
    }
    cov->num_meas_whi++;
    return 0;
}

int novel_add_target_range(NovelCov *cov, uint16_t lo, uint16_t hi) {
    if (cov->num_targets >= NOVEL_MAX_TARGETS) return -1;
    lo &= 0x7FFu; hi &= 0x7FFu;
    if (lo > hi) { uint16_t t = lo; lo = hi; hi = t; }
    cov->targets[cov->num_targets].lo = lo;
    cov->targets[cov->num_targets].hi = hi;
    cov->num_targets++;
    return 0;
}

void novel_add_dispatch_rts_pc(NovelCov *cov, uint16_t pc) {
    if (pc >= 0x8000u) cov->corpus_dispatch_rts[pc & 0x7FFFu] = 1u;
}

static inline void rec_event(NovelStepResult *res, NovelEventKind k,
                             uint16_t pc, uint16_t addr, uint16_t aux, uint8_t val,
                             int weight) {
    res->novelty_score += weight;
    if (res->num_events < NOVEL_MAX_EVENTS) {
        NovelEvent *e = &res->events[res->num_events++];
        e->kind = k;
        e->pc = pc;
        e->addr = addr;
        e->aux = aux;
        e->val = val;
    }
}

static inline void rec_oracle(NovelCov *cov, NovelStepResult *res,
                              NovelOracleKind k, uint16_t pc, uint16_t addr,
                              uint8_t op, uint8_t val, uint8_t sp) {
    atomic_fetch_add_explicit(&cov->oracle_counts[k], 1u, memory_order_relaxed);
    if (res->oracle == ORACLE_NONE) {
        res->oracle = k;
        res->oracle_pc = pc;
        res->oracle_addr = addr;
        res->oracle_op = op;
        res->oracle_val = val;
        res->oracle_sp = sp;
    }
}

static inline void observe_ram_write(NovelCov *cov, NovelStepResult *res,
                                     const uint8_t *ram,
                                     uint16_t cur_pc, uint8_t op,
                                     uint16_t addr, uint8_t val,
                                     uint8_t sp, int is_indexed, int is_corpus) {
    uint16_t a = addr & 0x7FFu;
    uint16_t pcoff = cur_pc & 0x7FFFu;
    uint32_t pk = pack_pair(cur_pc, a);

    /* Update max-value, value-set & write-hi measures even during corpus build */
    for (int i = 0; i < cov->num_meas_max; i++) {
        if (cov->meas_max[i].addr == a &&
            (!cov->meas_max[i].has_gate || ram[cov->meas_max[i].gate_addr] == cov->meas_max[i].gate_val)) {
            uint8_t cur_m = atomic_load_explicit(&cov->meas_max[i].max_val, memory_order_relaxed);
            while (val > cur_m) {
                if (atomic_compare_exchange_weak_explicit(
                        &cov->meas_max[i].max_val, &cur_m, val,
                        memory_order_relaxed, memory_order_relaxed)) {
                    atomic_store_explicit(&cov->meas_max[i].best_pc, cur_pc, memory_order_relaxed);
                    if (!is_corpus) {
                        rec_event(res, NOVEL_MEAS_MAX, cur_pc, a, (uint16_t)i, val, 80);
                    }
                    break;
                }
            }
        }
    }
    for (int i = 0; i < cov->num_meas_vals; i++) {
        if (cov->meas_vals[i].addr == a &&
            (!cov->meas_vals[i].has_gate || ram[cov->meas_vals[i].gate_addr] == cov->meas_vals[i].gate_val)) {
            uint64_t bit = 1ULL << (val & 63u);
            uint64_t old = atomic_fetch_or_explicit(
                &cov->meas_vals[i].seen_bits[val >> 6], bit, memory_order_relaxed);
            if (!(old & bit)) {
                atomic_store_explicit(&cov->meas_vals[i].writer_pc[val], cur_pc, memory_order_relaxed);
                if (!is_corpus) {
                    rec_event(res, NOVEL_MEAS_VAL, cur_pc, a, (uint16_t)i, val, 40);
                }
            }
        }
    }
    uint8_t wm = cov->whi_pc_map[pcoff];
    if (__builtin_expect(wm != 0u, 0)) {
        for (int i = 0; i < cov->num_meas_whi; i++) {
            if ((wm & (1u << i)) &&
                (!cov->meas_whi[i].has_gate || ram[cov->meas_whi[i].gate_addr] == cov->meas_whi[i].gate_val)) {
                uint16_t cur_hi = atomic_load_explicit(&cov->meas_whi[i].max_addr, memory_order_relaxed);
                while (cur_hi == 0xFFFFu || a > cur_hi) {
                    if (atomic_compare_exchange_weak_explicit(
                            &cov->meas_whi[i].max_addr, &cur_hi, a,
                            memory_order_relaxed, memory_order_relaxed)) {
                        atomic_store_explicit(&cov->meas_whi[i].best_pc, cur_pc, memory_order_relaxed);
                        atomic_store_explicit(&cov->meas_whi[i].best_val, val, memory_order_relaxed);
                        if (!is_corpus) {
                            rec_event(res, NOVEL_MEAS_WRITE_HI, cur_pc, a, (uint16_t)i, val, 100);
                        }
                        break;
                    }
                }
            }
        }
    }

    if (is_corpus) {
        if (tbl_insert_non_atomic(cov->corpus_pairs, NOVEL_PAIR_MASK, pk)) {
            cov->corpus_pair_count++;
        }
        if (is_indexed) {
            if (cov->corpus_idx_min[pcoff] == 0xFFFFu || a < cov->corpus_idx_min[pcoff]) {
                cov->corpus_idx_min[pcoff] = a;
            }
            if (cov->corpus_idx_max[pcoff] == 0xFFFFu || a > cov->corpus_idx_max[pcoff]) {
                cov->corpus_idx_max[pcoff] = a;
            }
        }
        return;
    }

    /* Search-mode oracles */
    /* 1. Non-push write into page 1 ($0100..$01FF) */
    if (__builtin_expect((a & 0x700u) == 0x100u, 0)) {
        uint8_t lo = (uint8_t)(a & 0xFFu);
        int is_live_stack = (lo > sp);
        if (is_live_stack || cov->strict_page1 || !cov->allow_page1_corpus ||
            !tbl_contains(cov->corpus_pairs, NOVEL_PAIR_MASK, pk)) {
            rec_oracle(cov, res, ORACLE_PAGE1_NONPUSH, cur_pc, a, op, val, sp);
        }
    }

    /* 2. Watched byte written by a writer PC outside the corpus */
    if (__builtin_expect((cov->watch_novel_mask[a >> 6] & (1ULL << (a & 63u))) != 0ULL, 0)) {
        if (!tbl_contains(cov->corpus_pairs, NOVEL_PAIR_MASK, pk)) {
            rec_oracle(cov, res, ORACLE_NOVEL_WATCH, cur_pc, a, op, val, sp);
        }
    }

    /* 3. Novelty: new (writer_pc, ram_addr) pair */
    if (__builtin_expect(tbl_insert_atomic(cov->search_pairs, NOVEL_PAIR_MASK, pk), 0)) {
        atomic_fetch_add_explicit(&cov->novel_pair_added, 1u, memory_order_relaxed);
        rec_event(res, NOVEL_NEW_PAIR, cur_pc, a, 0u, val, 25);
    }

    /* 4. Novelty: extended indexed/indirect write effective-address range */
    if (is_indexed) {
        uint16_t mn = atomic_load_explicit(&cov->search_idx_min[pcoff], memory_order_relaxed);
        if (__builtin_expect(mn == 0xFFFFu || a < mn, 0)) {
            uint16_t cur = mn;
            while (cur == 0xFFFFu || a < cur) {
                if (atomic_compare_exchange_weak_explicit(
                        &cov->search_idx_min[pcoff], &cur, a,
                        memory_order_relaxed, memory_order_relaxed)) {
                    atomic_fetch_add_explicit(&cov->novel_range_ext, 1u, memory_order_relaxed);
                    rec_event(res, NOVEL_RANGE_EXT, cur_pc, a, cur, val, 30);
                    break;
                }
            }
        }
        uint16_t mx = atomic_load_explicit(&cov->search_idx_max[pcoff], memory_order_relaxed);
        if (__builtin_expect(mx == 0xFFFFu || a > mx, 0)) {
            uint16_t cur = mx;
            while (cur == 0xFFFFu || a > cur) {
                if (atomic_compare_exchange_weak_explicit(
                        &cov->search_idx_max[pcoff], &cur, a,
                        memory_order_relaxed, memory_order_relaxed)) {
                    atomic_fetch_add_explicit(&cov->novel_range_ext, 1u, memory_order_relaxed);
                    rec_event(res, NOVEL_RANGE_EXT, cur_pc, a, cur, val, 30);
                    break;
                }
            }
        }

        /* Optional target-range proximity guidance */
        for (int i = 0; i < cov->num_targets; i++) {
            uint16_t lo = cov->targets[i].lo, hi = cov->targets[i].hi;
            int dist = 0;
            if (a < lo) dist = (int)(lo - a);
            else if (a > hi) dist = (int)(a - hi);
            if (dist == 0) {
                if (res->proximity_score < 500) res->proximity_score = 500;
            } else if (dist < 24) {
                int sc = 120 - dist * 4;
                if (sc > res->proximity_score) res->proximity_score = sc;
            }
        }
    }
}

static inline void observe_dispatch(NovelCov *cov, NovelStepResult *res,
                                    uint16_t site_pc, uint16_t target_pc,
                                    uint8_t A, uint8_t X, uint8_t Y, int is_corpus) {
    uint32_t dk = pack_disp(site_pc, target_pc);
    uint32_t ik0 = pack_didx(site_pc, 0u, A);
    uint32_t ik1 = pack_didx(site_pc, 1u, X);
    uint32_t ik2 = pack_didx(site_pc, 2u, Y);
    if (is_corpus) {
        if (tbl_insert_non_atomic(cov->corpus_disp, NOVEL_DISP_MASK, dk)) cov->corpus_disp_count++;
        if (tbl_insert_non_atomic(cov->corpus_didx, NOVEL_DIDX_MASK, ik0)) cov->corpus_didx_count++;
        if (tbl_insert_non_atomic(cov->corpus_didx, NOVEL_DIDX_MASK, ik1)) cov->corpus_didx_count++;
        if (tbl_insert_non_atomic(cov->corpus_didx, NOVEL_DIDX_MASK, ik2)) cov->corpus_didx_count++;
        return;
    }
    if (__builtin_expect(tbl_insert_atomic(cov->search_disp, NOVEL_DISP_MASK, dk), 0)) {
        atomic_fetch_add_explicit(&cov->novel_disp_target, 1u, memory_order_relaxed);
        rec_event(res, NOVEL_DISP_TARGET, site_pc, target_pc, 0u, A, 60);
    }
    if (__builtin_expect(tbl_insert_atomic(cov->search_didx, NOVEL_DIDX_MASK, ik0), 0)) {
        atomic_fetch_add_explicit(&cov->novel_disp_index, 1u, memory_order_relaxed);
        rec_event(res, NOVEL_DISP_INDEX, site_pc, target_pc, 0u, A, 15);
    }
    if (__builtin_expect(tbl_insert_atomic(cov->search_didx, NOVEL_DIDX_MASK, ik1), 0)) {
        atomic_fetch_add_explicit(&cov->novel_disp_index, 1u, memory_order_relaxed);
        rec_event(res, NOVEL_DISP_INDEX, site_pc, target_pc, 1u, X, 15);
    }
    if (__builtin_expect(tbl_insert_atomic(cov->search_didx, NOVEL_DIDX_MASK, ik2), 0)) {
        atomic_fetch_add_explicit(&cov->novel_disp_index, 1u, memory_order_relaxed);
        rec_event(res, NOVEL_DISP_INDEX, site_pc, target_pc, 2u, Y, 15);
    }
}

static __attribute__((noinline)) uint8_t n_mmio_read(
    const LiftRom *rom, LiftState *st, uint16_t addr,
    uint8_t pad1, uint8_t pad2, uint32_t *poll_cnt,
    uint8_t saw_dis, uint8_t *saw_2002)
{
    if (addr < 0x4000u) {
        uint8_t reg = (uint8_t)(addr & 7u);
        if (reg == 2u) {
            uint32_t n = (*poll_cnt)++;
            uint8_t vb = st->vblank ? 0x80u : 0x00u;
            uint8_t low = (n & 1u) ? 0x7Fu : 0x00u;
            st->vblank = 0u;
            st->ppu_w = 0u;
            if (saw_dis) *saw_2002 = 1u;
            return (uint8_t)(vb | low);
        }
        if (reg == 7u) {
            uint8_t ret = st->ppu_buf;
            uint16_t v = st->ppu_v & 0x3FFFu;
            if (v < LIFT_CHR_SIZE && rom->chr_banks >= 1) st->ppu_buf = rom->chr[v];
            else st->ppu_buf = 0x00u;
            st->ppu_v = (uint16_t)((st->ppu_v + (st->vram_inc32 ? 32u : 1u)) & 0x3FFFu);
            return ret;
        }
        return 0x00u;
    }
    if (addr == 0x4016u || addr == 0x4017u) {
        int port = (int)(addr - 0x4016u);
        if (st->strobe) {
            st->shift[0] = pad1;
            st->shift[1] = pad2;
        }
        uint8_t bit = st->shift[port] & 1u;
        if (!st->strobe) {
            st->shift[port] = (uint8_t)((st->shift[port] >> 1) | 0x80u);
        }
        return bit;
    }
    return 0x00u;
}

static __attribute__((noinline)) void n_mmio_write(
    LiftState *st, uint16_t addr, uint8_t val,
    uint8_t pad1, uint8_t pad2,
    uint8_t *saw_dis, uint8_t *saw_2002, uint8_t *saw_en)
{
    if (addr < 0x4000u) {
        uint8_t reg = (uint8_t)(addr & 7u);
        if (reg == 0u) {
            uint8_t en = (val & 0x80u) ? 1u : 0u;
            st->vram_inc32 = (val & 0x04u) ? 1u : 0u;
            if (!en) {
                *saw_dis = 1u;
                *saw_2002 = 0u;
            } else {
                *saw_en = 1u;
            }
            st->nmi_enabled = en;
        } else if (reg == 5u) {
            st->ppu_w ^= 1u;
        } else if (reg == 6u) {
            if (!st->ppu_w) {
                st->ppu_t = (uint16_t)((st->ppu_t & 0x00FFu) | (((uint16_t)val & 0x3Fu) << 8));
                st->ppu_w = 1u;
            } else {
                st->ppu_t = (uint16_t)((st->ppu_t & 0xFF00u) | val);
                st->ppu_v = st->ppu_t;
                st->ppu_w = 0u;
            }
        } else if (reg == 7u) {
            st->ppu_v = (uint16_t)((st->ppu_v + (st->vram_inc32 ? 32u : 1u)) & 0x3FFFu);
        }
        return;
    }
    if (addr == 0x4016u) {
        uint8_t s = val & 1u;
        if (s || st->strobe) {
            st->shift[0] = pad1;
            st->shift[1] = pad2;
        }
        st->strobe = s;
    }
}

LiftError novel_step(const LiftRom *rom, LiftState *state,
                     uint8_t pad1, uint8_t pad2,
                     NovelCov *cov, int is_corpus,
                     NovelStepResult *res)
{
    memset(res, 0, sizeof(*res));
    res->min_sp = state->s;
    res->max_sp = state->s;

    if (!state->nmi_enabled) return LIFT_ERR_NMI_NOT_ENABLED;

    uint8_t * restrict ram = state->ram;
    const uint8_t * restrict prg = rom->prg;
    uint16_t expected_ret_pc = state->idle_pc;
    uint8_t expected_ret_s = state->s;

    uint8_t A = state->a, X = state->x, Y = state->y, S = state->s, P = state->p;
    uint16_t pc = state->pc;

    if (__builtin_expect((uint16_t)(pc - 0x8000u) > 0x7FFDu, 0)) {
        if (!is_corpus) rec_oracle(cov, res, ORACLE_R1_PC_RANGE, pc, pc, 0, 0, S);
        return (pc < 0x2000u) ? LIFT_ERR_JUMP_RAM : LIFT_ERR_PC_OUT_OF_ROM;
    }
    if (__builtin_expect(!(P & LIFT_FLAG_I), 0)) {
        if (!is_corpus) rec_oracle(cov, res, ORACLE_R1_I_CLEAR, pc, pc, 0, P, S);
    }

    state->vblank = 1u;
    if (__builtin_expect(S < 3u, 0)) {
        if (!is_corpus) rec_oracle(cov, res, ORACLE_SP_WRAP, pc, (uint16_t)(0x0100u | S), 0, S, S);
        return LIFT_ERR_SP_WRAP;
    }
    ram[0x0100u | S] = (uint8_t)(pc >> 8); S--;
    ram[0x0100u | S] = (uint8_t)(pc & 0xFFu); S--;
    ram[0x0100u | S] = (uint8_t)((P & ~LIFT_FLAG_B) | LIFT_FLAG_U); S--;
    uint8_t min_s = S, max_s = state->s;
    P |= LIFT_FLAG_I;
    pc = (uint16_t)(prg[0x7FFAu] | ((uint16_t)prg[0x7FFBu] << 8));
    if (__builtin_expect((uint16_t)(pc - 0x8000u) > 0x7FFDu, 0)) {
        if (!is_corpus) rec_oracle(cov, res, ORACLE_R1_PC_RANGE, 0xFFFAu, pc, 0, 0, S);
        return (pc < 0x2000u) ? LIFT_ERR_JUMP_RAM : LIFT_ERR_PC_OUT_OF_ROM;
    }

    /* Shadow call stack for bad-return-address oracle */
    uint16_t sh_ret[64];
    uint8_t sh_sp[64];
    int sh_top = 0;

    uint32_t poll_cnt = 0;
    uint8_t saw_dis = 0, saw_2002 = 0, saw_en = 0;
    uint32_t limit = 500000u;

    #define N_UPD_SP() do { if (S < min_s) min_s = S; if (S > max_s) max_s = S; } while (0)
    #define N_NZ_SET(v) do { P = (uint8_t)((P & ~(LIFT_FLAG_N | LIFT_FLAG_Z)) | N_NZ[(uint8_t)(v)]); } while (0)
    #define N_FETCH8() (prg[(pc++) & 0x7FFFu])
    #define N_FETCH16(dst) do { uint8_t _lo = prg[(pc++) & 0x7FFFu]; uint8_t _hi = prg[(pc++) & 0x7FFFu]; dst = (uint16_t)(_lo | ((uint16_t)_hi << 8)); } while (0)
    #define N_READ(addr, dst) do { \
        uint16_t _a = (addr); \
        if (_a < 0x2000u) dst = ram[_a & 0x07FFu]; \
        else if (_a >= 0x8000u) dst = prg[_a & 0x7FFFu]; \
        else dst = n_mmio_read(rom, state, _a, pad1, pad2, &poll_cnt, saw_dis, &saw_2002); \
    } while (0)
    #define N_WRITE(addr, val, is_idx) do { \
        uint16_t _a = (addr); uint8_t _v = (val); \
        if (__builtin_expect(_a < 0x2000u, 1)) { \
            ram[_a & 0x07FFu] = _v; \
            observe_ram_write(cov, res, ram, cur_pc, op, _a, _v, S, (is_idx), is_corpus); \
        } else { \
            n_mmio_write(state, _a, _v, pad1, pad2, &saw_dis, &saw_2002, &saw_en); \
        } \
    } while (0)
    #define N_CHK_RMW4016(a) do { \
        if (__builtin_expect((a) == 0x4016u && !is_corpus, 0)) { \
            rec_oracle(cov, res, ORACLE_R1_RMW_4016, cur_pc, (a), op, 0, S); \
        } \
    } while (0)
    #define N_ADC(val) do { \
        uint8_t _v = (val); \
        uint16_t _sum = (uint16_t)A + (uint16_t)_v + (P & LIFT_FLAG_C); \
        uint8_t _r = (uint8_t)_sum; \
        uint8_t _ov = (~(A ^ _v) & (A ^ _r) & 0x80u) ? LIFT_FLAG_V : 0u; \
        A = _r; \
        P = (uint8_t)((P & ~(LIFT_FLAG_C | LIFT_FLAG_V | LIFT_FLAG_N | LIFT_FLAG_Z)) | (_sum >> 8) | _ov | N_NZ[_r]); \
    } while (0)
    #define N_CMP(reg, val) do { \
        uint8_t _v = (val); \
        uint8_t _r = (uint8_t)((reg) - _v); \
        P = (uint8_t)((P & ~(LIFT_FLAG_C | LIFT_FLAG_N | LIFT_FLAG_Z)) | ((reg) >= _v ? LIFT_FLAG_C : 0u) | N_NZ[_r]); \
    } while (0)
    #define N_ZP() (N_FETCH8())
    #define N_ZPX() ((uint8_t)(N_FETCH8() + X))
    #define N_ZPY() ((uint8_t)(N_FETCH8() + Y))
    #define N_ABX(dst) do { N_FETCH16(dst); dst = (uint16_t)(dst + X); } while (0)
    #define N_ABY(dst) do { N_FETCH16(dst); dst = (uint16_t)(dst + Y); } while (0)
    #define N_IZX(dst) do { uint8_t _p = (uint8_t)(N_FETCH8() + X); dst = (uint16_t)(ram[_p] | ((uint16_t)ram[(uint8_t)(_p + 1u)] << 8)); } while (0)
    #define N_IZY(dst) do { uint8_t _p = N_FETCH8(); dst = (uint16_t)((uint16_t)(ram[_p] | ((uint16_t)ram[(uint8_t)(_p + 1u)] << 8)) + Y); } while (0)

    while (limit--) {
        if (__builtin_expect((uint16_t)(pc - 0x8000u) > 0x7FFDu, 0)) {
            res->min_sp = min_s; res->max_sp = max_s;
            if (!is_corpus) rec_oracle(cov, res, ORACLE_R1_PC_RANGE, pc, pc, 0, 0, S);
            state->a = A; state->x = X; state->y = Y; state->s = S; state->p = P; state->pc = pc;
            return (pc < 0x2000u) ? LIFT_ERR_JUMP_RAM : LIFT_ERR_PC_OUT_OF_ROM;
        }
        if (__builtin_expect(!(P & LIFT_FLAG_I), 0)) {
            if (!is_corpus) rec_oracle(cov, res, ORACLE_R1_I_CLEAR, pc, pc, prg[pc & 0x7FFFu], P, S);
        }

        uint16_t cur_pc = pc;
        uint8_t op = prg[(pc++) & 0x7FFFu];

        switch (op) {
            /* ORA */
            case 0x09: A |= N_FETCH8(); N_NZ_SET(A); break;
            case 0x05: A |= ram[N_ZP()]; N_NZ_SET(A); break;
            case 0x15: A |= ram[N_ZPX()]; N_NZ_SET(A); break;
            case 0x0D: { uint16_t a; uint8_t v; N_FETCH16(a); N_READ(a, v); A |= v; N_NZ_SET(A); break; }
            case 0x1D: { uint16_t a; uint8_t v; N_ABX(a); N_READ(a, v); A |= v; N_NZ_SET(A); break; }
            case 0x19: { uint16_t a; uint8_t v; N_ABY(a); N_READ(a, v); A |= v; N_NZ_SET(A); break; }
            case 0x01: { uint16_t a; uint8_t v; N_IZX(a); N_READ(a, v); A |= v; N_NZ_SET(A); break; }
            case 0x11: { uint16_t a; uint8_t v; N_IZY(a); N_READ(a, v); A |= v; N_NZ_SET(A); break; }

            /* AND */
            case 0x29: A &= N_FETCH8(); N_NZ_SET(A); break;
            case 0x25: A &= ram[N_ZP()]; N_NZ_SET(A); break;
            case 0x35: A &= ram[N_ZPX()]; N_NZ_SET(A); break;
            case 0x2D: { uint16_t a; uint8_t v; N_FETCH16(a); N_READ(a, v); A &= v; N_NZ_SET(A); break; }
            case 0x3D: { uint16_t a; uint8_t v; N_ABX(a); N_READ(a, v); A &= v; N_NZ_SET(A); break; }
            case 0x39: { uint16_t a; uint8_t v; N_ABY(a); N_READ(a, v); A &= v; N_NZ_SET(A); break; }
            case 0x21: { uint16_t a; uint8_t v; N_IZX(a); N_READ(a, v); A &= v; N_NZ_SET(A); break; }
            case 0x31: { uint16_t a; uint8_t v; N_IZY(a); N_READ(a, v); A &= v; N_NZ_SET(A); break; }

            /* EOR */
            case 0x49: A ^= N_FETCH8(); N_NZ_SET(A); break;
            case 0x45: A ^= ram[N_ZP()]; N_NZ_SET(A); break;
            case 0x55: A ^= ram[N_ZPX()]; N_NZ_SET(A); break;
            case 0x4D: { uint16_t a; uint8_t v; N_FETCH16(a); N_READ(a, v); A ^= v; N_NZ_SET(A); break; }
            case 0x5D: { uint16_t a; uint8_t v; N_ABX(a); N_READ(a, v); A ^= v; N_NZ_SET(A); break; }
            case 0x59: { uint16_t a; uint8_t v; N_ABY(a); N_READ(a, v); A ^= v; N_NZ_SET(A); break; }
            case 0x41: { uint16_t a; uint8_t v; N_IZX(a); N_READ(a, v); A ^= v; N_NZ_SET(A); break; }
            case 0x51: { uint16_t a; uint8_t v; N_IZY(a); N_READ(a, v); A ^= v; N_NZ_SET(A); break; }

            /* ADC */
            case 0x69: N_ADC(N_FETCH8()); break;
            case 0x65: N_ADC(ram[N_ZP()]); break;
            case 0x75: N_ADC(ram[N_ZPX()]); break;
            case 0x6D: { uint16_t a; uint8_t v; N_FETCH16(a); N_READ(a, v); N_ADC(v); break; }
            case 0x7D: { uint16_t a; uint8_t v; N_ABX(a); N_READ(a, v); N_ADC(v); break; }
            case 0x79: { uint16_t a; uint8_t v; N_ABY(a); N_READ(a, v); N_ADC(v); break; }
            case 0x61: { uint16_t a; uint8_t v; N_IZX(a); N_READ(a, v); N_ADC(v); break; }
            case 0x71: { uint16_t a; uint8_t v; N_IZY(a); N_READ(a, v); N_ADC(v); break; }

            /* SBC */
            case 0xE9: N_ADC((uint8_t)(N_FETCH8() ^ 0xFFu)); break;
            case 0xE5: N_ADC((uint8_t)(ram[N_ZP()] ^ 0xFFu)); break;
            case 0xF5: N_ADC((uint8_t)(ram[N_ZPX()] ^ 0xFFu)); break;
            case 0xED: { uint16_t a; uint8_t v; N_FETCH16(a); N_READ(a, v); N_ADC((uint8_t)(v ^ 0xFFu)); break; }
            case 0xFD: { uint16_t a; uint8_t v; N_ABX(a); N_READ(a, v); N_ADC((uint8_t)(v ^ 0xFFu)); break; }
            case 0xF9: { uint16_t a; uint8_t v; N_ABY(a); N_READ(a, v); N_ADC((uint8_t)(v ^ 0xFFu)); break; }
            case 0xE1: { uint16_t a; uint8_t v; N_IZX(a); N_READ(a, v); N_ADC((uint8_t)(v ^ 0xFFu)); break; }
            case 0xF1: { uint16_t a; uint8_t v; N_IZY(a); N_READ(a, v); N_ADC((uint8_t)(v ^ 0xFFu)); break; }

            /* CMP / CPX / CPY */
            case 0xC9: N_CMP(A, N_FETCH8()); break;
            case 0xC5: N_CMP(A, ram[N_ZP()]); break;
            case 0xD5: N_CMP(A, ram[N_ZPX()]); break;
            case 0xCD: { uint16_t a; uint8_t v; N_FETCH16(a); N_READ(a, v); N_CMP(A, v); break; }
            case 0xDD: { uint16_t a; uint8_t v; N_ABX(a); N_READ(a, v); N_CMP(A, v); break; }
            case 0xD9: { uint16_t a; uint8_t v; N_ABY(a); N_READ(a, v); N_CMP(A, v); break; }
            case 0xC1: { uint16_t a; uint8_t v; N_IZX(a); N_READ(a, v); N_CMP(A, v); break; }
            case 0xD1: { uint16_t a; uint8_t v; N_IZY(a); N_READ(a, v); N_CMP(A, v); break; }
            case 0xE0: N_CMP(X, N_FETCH8()); break;
            case 0xE4: N_CMP(X, ram[N_ZP()]); break;
            case 0xEC: { uint16_t a; uint8_t v; N_FETCH16(a); N_READ(a, v); N_CMP(X, v); break; }
            case 0xC0: N_CMP(Y, N_FETCH8()); break;
            case 0xC4: N_CMP(Y, ram[N_ZP()]); break;
            case 0xCC: { uint16_t a; uint8_t v; N_FETCH16(a); N_READ(a, v); N_CMP(Y, v); break; }

            /* BIT */
            case 0x24: { uint8_t v = ram[N_ZP()]; P = (uint8_t)((P & ~(LIFT_FLAG_N | LIFT_FLAG_V | LIFT_FLAG_Z)) | (v & 0xC0u) | ((A & v) == 0 ? LIFT_FLAG_Z : 0u)); break; }
            case 0x2C: { uint16_t a; uint8_t v; N_FETCH16(a); N_READ(a, v); P = (uint8_t)((P & ~(LIFT_FLAG_N | LIFT_FLAG_V | LIFT_FLAG_Z)) | (v & 0xC0u) | ((A & v) == 0 ? LIFT_FLAG_Z : 0u)); break; }

            /* LDA / LDX / LDY */
            case 0xA9: A = N_FETCH8(); N_NZ_SET(A); break;
            case 0xA5: A = ram[N_ZP()]; N_NZ_SET(A); break;
            case 0xB5: A = ram[N_ZPX()]; N_NZ_SET(A); break;
            case 0xAD: { uint16_t a; N_FETCH16(a); N_READ(a, A); N_NZ_SET(A); break; }
            case 0xBD: { uint16_t a; N_ABX(a); N_READ(a, A); N_NZ_SET(A); break; }
            case 0xB9: { uint16_t a; N_ABY(a); N_READ(a, A); N_NZ_SET(A); break; }
            case 0xA1: { uint16_t a; N_IZX(a); N_READ(a, A); N_NZ_SET(A); break; }
            case 0xB1: { uint16_t a; N_IZY(a); N_READ(a, A); N_NZ_SET(A); break; }
            case 0xA2: X = N_FETCH8(); N_NZ_SET(X); break;
            case 0xA6: X = ram[N_ZP()]; N_NZ_SET(X); break;
            case 0xB6: X = ram[N_ZPY()]; N_NZ_SET(X); break;
            case 0xAE: { uint16_t a; N_FETCH16(a); N_READ(a, X); N_NZ_SET(X); break; }
            case 0xBE: { uint16_t a; N_ABY(a); N_READ(a, X); N_NZ_SET(X); break; }
            case 0xA0: Y = N_FETCH8(); N_NZ_SET(Y); break;
            case 0xA4: Y = ram[N_ZP()]; N_NZ_SET(Y); break;
            case 0xB4: Y = ram[N_ZPX()]; N_NZ_SET(Y); break;
            case 0xAC: { uint16_t a; N_FETCH16(a); N_READ(a, Y); N_NZ_SET(Y); break; }
            case 0xBC: { uint16_t a; N_ABX(a); N_READ(a, Y); N_NZ_SET(Y); break; }

            /* STA / STX / STY (mark indexed & indirect addressing modes!) */
            case 0x85: { uint8_t a = N_ZP(); N_WRITE(a, A, 0); break; }
            case 0x95: { uint8_t a = N_ZPX(); N_WRITE(a, A, 1); break; }
            case 0x8D: { uint16_t a; N_FETCH16(a); N_WRITE(a, A, 0); break; }
            case 0x9D: { uint16_t a; N_ABX(a); N_WRITE(a, A, 1); break; }
            case 0x99: { uint16_t a; N_ABY(a); N_WRITE(a, A, 1); break; }
            case 0x81: { uint16_t a; N_IZX(a); N_WRITE(a, A, 1); break; }
            case 0x91: { uint16_t a; N_IZY(a); N_WRITE(a, A, 1); break; }
            case 0x86: { uint8_t a = N_ZP(); N_WRITE(a, X, 0); break; }
            case 0x96: { uint8_t a = N_ZPY(); N_WRITE(a, X, 1); break; }
            case 0x8E: { uint16_t a; N_FETCH16(a); N_WRITE(a, X, 0); break; }
            case 0x84: { uint8_t a = N_ZP(); N_WRITE(a, Y, 0); break; }
            case 0x94: { uint8_t a = N_ZPX(); N_WRITE(a, Y, 1); break; }
            case 0x8C: { uint16_t a; N_FETCH16(a); N_WRITE(a, Y, 0); break; }

            /* RMW */
            case 0x0A: { uint8_t c = (A >> 7); A = (uint8_t)(A << 1); P = (uint8_t)((P & ~0x83u) | c | N_NZ[A]); break; }
            case 0x06: { uint8_t a = N_ZP(), v = ram[a]; uint8_t c = (v >> 7); v = (uint8_t)(v << 1); P = (uint8_t)((P & ~0x83u) | c | N_NZ[v]); N_WRITE(a, v, 0); break; }
            case 0x16: { uint8_t a = N_ZPX(), v = ram[a]; uint8_t c = (v >> 7); v = (uint8_t)(v << 1); P = (uint8_t)((P & ~0x83u) | c | N_NZ[v]); N_WRITE(a, v, 1); break; }
            case 0x0E: { uint16_t a; uint8_t v; N_FETCH16(a); N_CHK_RMW4016(a); N_READ(a, v); uint8_t c = (v >> 7); v = (uint8_t)(v << 1); P = (uint8_t)((P & ~0x83u) | c | N_NZ[v]); N_WRITE(a, v, 0); break; }
            case 0x1E: { uint16_t a; uint8_t v; N_ABX(a); N_CHK_RMW4016(a); N_READ(a, v); uint8_t c = (v >> 7); v = (uint8_t)(v << 1); P = (uint8_t)((P & ~0x83u) | c | N_NZ[v]); N_WRITE(a, v, 1); break; }

            case 0x4A: { uint8_t c = (A & 1u); A = (uint8_t)(A >> 1); P = (uint8_t)((P & ~0x83u) | c | N_NZ[A]); break; }
            case 0x46: { uint8_t a = N_ZP(), v = ram[a]; uint8_t c = (v & 1u); v = (uint8_t)(v >> 1); P = (uint8_t)((P & ~0x83u) | c | N_NZ[v]); N_WRITE(a, v, 0); break; }
            case 0x56: { uint8_t a = N_ZPX(), v = ram[a]; uint8_t c = (v & 1u); v = (uint8_t)(v >> 1); P = (uint8_t)((P & ~0x83u) | c | N_NZ[v]); N_WRITE(a, v, 1); break; }
            case 0x4E: { uint16_t a; uint8_t v; N_FETCH16(a); N_CHK_RMW4016(a); N_READ(a, v); uint8_t c = (v & 1u); v = (uint8_t)(v >> 1); P = (uint8_t)((P & ~0x83u) | c | N_NZ[v]); N_WRITE(a, v, 0); break; }
            case 0x5E: { uint16_t a; uint8_t v; N_ABX(a); N_CHK_RMW4016(a); N_READ(a, v); uint8_t c = (v & 1u); v = (uint8_t)(v >> 1); P = (uint8_t)((P & ~0x83u) | c | N_NZ[v]); N_WRITE(a, v, 1); break; }

            case 0x2A: { uint8_t oc = (P & 1u), nc = (A >> 7); A = (uint8_t)((A << 1) | oc); P = (uint8_t)((P & ~0x83u) | nc | N_NZ[A]); break; }
            case 0x26: { uint8_t a = N_ZP(), v = ram[a], oc = (P & 1u), nc = (v >> 7); v = (uint8_t)((v << 1) | oc); P = (uint8_t)((P & ~0x83u) | nc | N_NZ[v]); N_WRITE(a, v, 0); break; }
            case 0x36: { uint8_t a = N_ZPX(), v = ram[a], oc = (P & 1u), nc = (v >> 7); v = (uint8_t)((v << 1) | oc); P = (uint8_t)((P & ~0x83u) | nc | N_NZ[v]); N_WRITE(a, v, 1); break; }
            case 0x2E: { uint16_t a; uint8_t v; N_FETCH16(a); N_CHK_RMW4016(a); N_READ(a, v); uint8_t oc = (P & 1u), nc = (v >> 7); v = (uint8_t)((v << 1) | oc); P = (uint8_t)((P & ~0x83u) | nc | N_NZ[v]); N_WRITE(a, v, 0); break; }
            case 0x3E: { uint16_t a; uint8_t v; N_ABX(a); N_CHK_RMW4016(a); N_READ(a, v); uint8_t oc = (P & 1u), nc = (v >> 7); v = (uint8_t)((v << 1) | oc); P = (uint8_t)((P & ~0x83u) | nc | N_NZ[v]); N_WRITE(a, v, 1); break; }

            case 0x6A: { uint8_t oc = (P & 1u) ? 0x80u : 0u, nc = (A & 1u); A = (uint8_t)((A >> 1) | oc); P = (uint8_t)((P & ~0x83u) | nc | N_NZ[A]); break; }
            case 0x66: { uint8_t a = N_ZP(), v = ram[a], oc = (P & 1u) ? 0x80u : 0u, nc = (v & 1u); v = (uint8_t)((v >> 1) | oc); P = (uint8_t)((P & ~0x83u) | nc | N_NZ[v]); N_WRITE(a, v, 0); break; }
            case 0x76: { uint8_t a = N_ZPX(), v = ram[a], oc = (P & 1u) ? 0x80u : 0u, nc = (v & 1u); v = (uint8_t)((v >> 1) | oc); P = (uint8_t)((P & ~0x83u) | nc | N_NZ[v]); N_WRITE(a, v, 1); break; }
            case 0x6E: { uint16_t a; uint8_t v; N_FETCH16(a); N_CHK_RMW4016(a); N_READ(a, v); uint8_t oc = (P & 1u) ? 0x80u : 0u, nc = (v & 1u); v = (uint8_t)((v >> 1) | oc); P = (uint8_t)((P & ~0x83u) | nc | N_NZ[v]); N_WRITE(a, v, 0); break; }
            case 0x7E: { uint16_t a; uint8_t v; N_ABX(a); N_CHK_RMW4016(a); N_READ(a, v); uint8_t oc = (P & 1u) ? 0x80u : 0u, nc = (v & 1u); v = (uint8_t)((v >> 1) | oc); P = (uint8_t)((P & ~0x83u) | nc | N_NZ[v]); N_WRITE(a, v, 1); break; }

            case 0xE6: { uint8_t a = N_ZP(); uint8_t v = (uint8_t)(ram[a] + 1u); N_NZ_SET(v); N_WRITE(a, v, 0); break; }
            case 0xF6: { uint8_t a = N_ZPX(); uint8_t v = (uint8_t)(ram[a] + 1u); N_NZ_SET(v); N_WRITE(a, v, 1); break; }
            case 0xEE: { uint16_t a; uint8_t v; N_FETCH16(a); N_CHK_RMW4016(a); N_READ(a, v); v = (uint8_t)(v + 1u); N_NZ_SET(v); N_WRITE(a, v, 0); break; }
            case 0xFE: { uint16_t a; uint8_t v; N_ABX(a); N_CHK_RMW4016(a); N_READ(a, v); v = (uint8_t)(v + 1u); N_NZ_SET(v); N_WRITE(a, v, 1); break; }

            case 0xC6: { uint8_t a = N_ZP(); uint8_t v = (uint8_t)(ram[a] - 1u); N_NZ_SET(v); N_WRITE(a, v, 0); break; }
            case 0xD6: { uint8_t a = N_ZPX(); uint8_t v = (uint8_t)(ram[a] - 1u); N_NZ_SET(v); N_WRITE(a, v, 1); break; }
            case 0xCE: { uint16_t a; uint8_t v; N_FETCH16(a); N_CHK_RMW4016(a); N_READ(a, v); v = (uint8_t)(v - 1u); N_NZ_SET(v); N_WRITE(a, v, 0); break; }
            case 0xDE: { uint16_t a; uint8_t v; N_ABX(a); N_CHK_RMW4016(a); N_READ(a, v); v = (uint8_t)(v - 1u); N_NZ_SET(v); N_WRITE(a, v, 1); break; }

            /* Regs / transfers */
            case 0xE8: X = (uint8_t)(X + 1u); N_NZ_SET(X); break;
            case 0xC8: Y = (uint8_t)(Y + 1u); N_NZ_SET(Y); break;
            case 0xCA: X = (uint8_t)(X - 1u); N_NZ_SET(X); break;
            case 0x88: Y = (uint8_t)(Y - 1u); N_NZ_SET(Y); break;
            case 0xAA: X = A; N_NZ_SET(X); break;
            case 0xA8: Y = A; N_NZ_SET(Y); break;
            case 0x8A: A = X; N_NZ_SET(A); break;
            case 0x98: A = Y; N_NZ_SET(A); break;
            case 0xBA: X = S; N_NZ_SET(X); break;
            case 0x9A: S = X; N_UPD_SP(); break;

            /* Flags */
            case 0x18: P &= (uint8_t)~LIFT_FLAG_C; break;
            case 0x38: P |= LIFT_FLAG_C; break;
            case 0x58: P &= (uint8_t)~LIFT_FLAG_I; break;
            case 0x78: P |= LIFT_FLAG_I; break;
            case 0xB8: P &= (uint8_t)~LIFT_FLAG_V; break;
            case 0xD8: P &= (uint8_t)~LIFT_FLAG_D; break;
            case 0xF8: P |= LIFT_FLAG_D; break;

            /* Stack pushes / pops (pushes are legitimate stack writes, NOT non-push page-1 writes) */
            case 0x48:
                if (__builtin_expect(S == 0, 0)) { if (!is_corpus) rec_oracle(cov, res, ORACLE_SP_WRAP, cur_pc, 0x0100u, op, 0, S); return LIFT_ERR_SP_WRAP; }
                ram[0x0100u | S] = A; S--; N_UPD_SP(); break;
            case 0x08:
                if (__builtin_expect(S == 0, 0)) { if (!is_corpus) rec_oracle(cov, res, ORACLE_SP_WRAP, cur_pc, 0x0100u, op, 0, S); return LIFT_ERR_SP_WRAP; }
                ram[0x0100u | S] = (uint8_t)(P | 0x30u); S--; N_UPD_SP(); break;
            case 0x68:
                if (__builtin_expect(S == 0xFFu, 0)) { if (!is_corpus) rec_oracle(cov, res, ORACLE_SP_WRAP, cur_pc, 0x01FFu, op, 0, S); return LIFT_ERR_SP_WRAP; }
                S++; N_UPD_SP(); A = ram[0x0100u | S]; N_NZ_SET(A); break;
            case 0x28:
                if (__builtin_expect(S == 0xFFu, 0)) { if (!is_corpus) rec_oracle(cov, res, ORACLE_SP_WRAP, cur_pc, 0x01FFu, op, 0, S); return LIFT_ERR_SP_WRAP; }
                S++; N_UPD_SP(); P = (uint8_t)((ram[0x0100u | S] | LIFT_FLAG_U) & ~LIFT_FLAG_B); break;

            /* Branches */
            case 0x10: { int8_t r = (int8_t)N_FETCH8(); if (!(P & LIFT_FLAG_N)) pc = (uint16_t)(pc + (int16_t)r); break; }
            case 0x30: { int8_t r = (int8_t)N_FETCH8(); if ( (P & LIFT_FLAG_N)) pc = (uint16_t)(pc + (int16_t)r); break; }
            case 0x50: { int8_t r = (int8_t)N_FETCH8(); if (!(P & LIFT_FLAG_V)) pc = (uint16_t)(pc + (int16_t)r); break; }
            case 0x70: { int8_t r = (int8_t)N_FETCH8(); if ( (P & LIFT_FLAG_V)) pc = (uint16_t)(pc + (int16_t)r); break; }
            case 0x90: { int8_t r = (int8_t)N_FETCH8(); if (!(P & LIFT_FLAG_C)) pc = (uint16_t)(pc + (int16_t)r); break; }
            case 0xB0: { int8_t r = (int8_t)N_FETCH8(); if ( (P & LIFT_FLAG_C)) pc = (uint16_t)(pc + (int16_t)r); break; }
            case 0xD0: { int8_t r = (int8_t)N_FETCH8(); if (!(P & LIFT_FLAG_Z)) pc = (uint16_t)(pc + (int16_t)r); break; }
            case 0xF0: { int8_t r = (int8_t)N_FETCH8(); if ( (P & LIFT_FLAG_Z)) pc = (uint16_t)(pc + (int16_t)r); break; }

            /* Control flow & dispatches */
            case 0x4C:
                N_FETCH16(pc);
                if (__builtin_expect((uint16_t)(pc - 0x8000u) > 0x7FFDu, 0)) {
                    res->min_sp = min_s; res->max_sp = max_s;
                    if (!is_corpus) rec_oracle(cov, res, ORACLE_R1_PC_RANGE, cur_pc, pc, op, 0, S);
                    state->a = A; state->x = X; state->y = Y; state->s = S; state->p = P; state->pc = pc;
                    return (pc < 0x2000u) ? LIFT_ERR_JUMP_RAM : LIFT_ERR_PC_OUT_OF_ROM;
                }
                break;
            case 0x6C: { /* JMP (ind) */
                uint16_t ptr; N_FETCH16(ptr);
                uint8_t lo, hi;
                N_READ(ptr, lo);
                N_READ((uint16_t)((ptr & 0xFF00u) | ((ptr + 1u) & 0x00FFu)), hi);
                pc = (uint16_t)(lo | ((uint16_t)hi << 8));
                if (__builtin_expect((uint16_t)(pc - 0x8000u) > 0x7FFDu, 0)) {
                    res->min_sp = min_s; res->max_sp = max_s;
                    if (!is_corpus) rec_oracle(cov, res, ORACLE_R1_PC_RANGE, cur_pc, pc, op, 0, S);
                    state->a = A; state->x = X; state->y = Y; state->s = S; state->p = P; state->pc = pc;
                    return (pc < 0x2000u) ? LIFT_ERR_JUMP_RAM : LIFT_ERR_PC_OUT_OF_ROM;
                }
                observe_dispatch(cov, res, cur_pc, pc, A, X, Y, is_corpus);
                break;
            }
            case 0x20: { /* JSR */
                uint16_t targ; N_FETCH16(targ);
                uint16_t ret = (uint16_t)(pc - 1u);
                if (__builtin_expect(S < 2u, 0)) { if (!is_corpus) rec_oracle(cov, res, ORACLE_SP_WRAP, cur_pc, (uint16_t)(0x0100u | S), op, S, S); return LIFT_ERR_SP_WRAP; }
                ram[0x0100u | S] = (uint8_t)(ret >> 8); S--;
                ram[0x0100u | S] = (uint8_t)(ret & 0xFFu); S--;
                N_UPD_SP();
                if (sh_top < 64) {
                    sh_ret[sh_top] = ret;
                    sh_sp[sh_top] = S;
                    sh_top++;
                }
                pc = targ;
                if (__builtin_expect((uint16_t)(pc - 0x8000u) > 0x7FFDu, 0)) {
                    res->min_sp = min_s; res->max_sp = max_s;
                    if (!is_corpus) rec_oracle(cov, res, ORACLE_R1_PC_RANGE, cur_pc, pc, op, 0, S);
                    state->a = A; state->x = X; state->y = Y; state->s = S; state->p = P; state->pc = pc;
                    return (pc < 0x2000u) ? LIFT_ERR_JUMP_RAM : LIFT_ERR_PC_OUT_OF_ROM;
                }
                break;
            }
            case 0x60: { /* RTS */
                if (__builtin_expect(S >= 0xFEu, 0)) { if (!is_corpus) rec_oracle(cov, res, ORACLE_SP_WRAP, cur_pc, (uint16_t)(0x0100u | S), op, S, S); return LIFT_ERR_SP_WRAP; }
                uint8_t s_before = S;
                S++; uint8_t lo = ram[0x0100u | S];
                S++; uint8_t hi = ram[0x0100u | S];
                N_UPD_SP();
                uint16_t raw = (uint16_t)(lo | ((uint16_t)hi << 8));
                pc = (uint16_t)(raw + 1u);
                if (__builtin_expect((uint16_t)(pc - 0x8000u) > 0x7FFDu, 0)) {
                    res->min_sp = min_s; res->max_sp = max_s;
                    if (!is_corpus) rec_oracle(cov, res, ORACLE_R1_PC_RANGE, cur_pc, pc, op, 0, S);
                    state->a = A; state->x = X; state->y = Y; state->s = S; state->p = P; state->pc = pc;
                    return (pc < 0x2000u) ? LIFT_ERR_JUMP_RAM : LIFT_ERR_PC_OUT_OF_ROM;
                }
                /* Verify against shadow call stack */
                int matched = 0;
                if (sh_top > 0 && sh_sp[sh_top - 1] == s_before && sh_ret[sh_top - 1] == raw) {
                    sh_top--;
                    matched = 1;
                } else {
                    /* Unwind stale frames if a callee discarded its own return address via PLA;PLA */
                    while (sh_top > 0 && sh_sp[sh_top - 1] < s_before) sh_top--;
                    if (sh_top > 0 && sh_sp[sh_top - 1] == s_before && sh_ret[sh_top - 1] == raw) {
                        sh_top--;
                        matched = 1;
                    }
                }
                if (!matched) {
                    if (is_corpus) {
                        /* Learn corpus jump-table RTS dispatch site (e.g. PHA;PHA;RTS) */
                        cov->corpus_dispatch_rts[cur_pc & 0x7FFFu] = 1u;
                        observe_dispatch(cov, res, cur_pc, pc, A, X, Y, 1);
                    } else if (!cov->strict_rts && cov->corpus_dispatch_rts[cur_pc & 0x7FFFu]) {
                        observe_dispatch(cov, res, cur_pc, pc, A, X, Y, 0);
                    } else {
                        rec_oracle(cov, res, ORACLE_BAD_RET_ADDR, cur_pc, pc, op, S, S);
                    }
                }
                break;
            }
            case 0x40: { /* RTI */
                if (__builtin_expect(S >= 0xFDu, 0)) { if (!is_corpus) rec_oracle(cov, res, ORACLE_SP_WRAP, cur_pc, (uint16_t)(0x0100u | S), op, S, S); return LIFT_ERR_SP_WRAP; }
                S++; P = (uint8_t)((ram[0x0100u | S] | LIFT_FLAG_U) & ~LIFT_FLAG_B);
                S++; uint8_t lo = ram[0x0100u | S];
                S++; uint8_t hi = ram[0x0100u | S];
                N_UPD_SP();
                pc = (uint16_t)(lo | ((uint16_t)hi << 8));
                state->a = A; state->x = X; state->y = Y; state->s = S; state->p = P; state->pc = pc;
                res->min_sp = min_s; res->max_sp = max_s;
                if (__builtin_expect((uint16_t)(pc - 0x8000u) > 0x7FFDu, 0)) {
                    if (!is_corpus) rec_oracle(cov, res, ORACLE_R1_PC_RANGE, cur_pc, pc, op, 0, S);
                    return (pc < 0x2000u) ? LIFT_ERR_JUMP_RAM : LIFT_ERR_PC_OUT_OF_ROM;
                }
                if (__builtin_expect(!(P & LIFT_FLAG_I), 0)) {
                    if (!is_corpus) rec_oracle(cov, res, ORACLE_R1_I_CLEAR, cur_pc, pc, op, P, S);
                }
                /* End-of-step max-value measures */
                for (int i = 0; i < cov->num_meas_max; i++) {
                    if (cov->meas_max[i].has_gate && ram[cov->meas_max[i].gate_addr] != cov->meas_max[i].gate_val) continue;
                    uint16_t ma = cov->meas_max[i].addr;
                    uint8_t mv = ram[ma];
                    uint8_t cur_m = atomic_load_explicit(&cov->meas_max[i].max_val, memory_order_relaxed);
                    while (mv > cur_m) {
                        if (atomic_compare_exchange_weak_explicit(
                                &cov->meas_max[i].max_val, &cur_m, mv,
                                memory_order_relaxed, memory_order_relaxed)) {
                            if (!is_corpus) {
                                rec_event(res, NOVEL_MEAS_MAX, cur_pc, ma, (uint16_t)i, mv, 80);
                            }
                            break;
                        }
                    }
                }
                if (pc != expected_ret_pc || S != expected_ret_s) {
                    if (!is_corpus && pc != expected_ret_pc) {
                        rec_oracle(cov, res, ORACLE_BAD_RET_ADDR, cur_pc, pc, op, S, S);
                    }
                    return LIFT_ERR_RTI_BAD_RETURN;
                }
                if (!state->nmi_enabled) return LIFT_ERR_NMI_DISABLED_AT_RTI;
                if (!saw_dis || !saw_2002 || !saw_en) return LIFT_ERR_NO_2002_READ;
                return LIFT_OK;
            }
            case 0x00: { /* BRK */
                if (!is_corpus) rec_oracle(cov, res, ORACLE_R1_BRK, cur_pc, cur_pc, op, 0, S);
                pc++;
                if (__builtin_expect(S < 3u, 0)) { if (!is_corpus) rec_oracle(cov, res, ORACLE_SP_WRAP, cur_pc, (uint16_t)(0x0100u | S), op, S, S); return LIFT_ERR_SP_WRAP; }
                ram[0x0100u | S] = (uint8_t)(pc >> 8); S--;
                ram[0x0100u | S] = (uint8_t)(pc & 0xFFu); S--;
                ram[0x0100u | S] = (uint8_t)(P | 0x30u); S--;
                N_UPD_SP();
                P |= LIFT_FLAG_I;
                pc = (uint16_t)(prg[0x7FFEu] | ((uint16_t)prg[0x7FFFu] << 8));
                if (__builtin_expect((uint16_t)(pc - 0x8000u) > 0x7FFDu, 0)) {
                    res->min_sp = min_s; res->max_sp = max_s;
                    if (!is_corpus) rec_oracle(cov, res, ORACLE_R1_PC_RANGE, cur_pc, pc, op, 0, S);
                    state->a = A; state->x = X; state->y = Y; state->s = S; state->p = P; state->pc = pc;
                    return (pc < 0x2000u) ? LIFT_ERR_JUMP_RAM : LIFT_ERR_PC_OUT_OF_ROM;
                }
                break;
            }
            case 0xEA: break;
            default:
                res->min_sp = min_s; res->max_sp = max_s;
                if (!is_corpus) rec_oracle(cov, res, ORACLE_UNOFFICIAL_OP, cur_pc, cur_pc, op, 0, S);
                state->a = A; state->x = X; state->y = Y; state->s = S; state->p = P; state->pc = pc;
                return LIFT_ERR_UNOFFICIAL_OPCODE;
        }
    }

    #undef N_UPD_SP
    #undef N_NZ_SET
    #undef N_FETCH8
    #undef N_FETCH16
    #undef N_READ
    #undef N_WRITE
    #undef N_CHK_RMW4016
    #undef N_ADC
    #undef N_CMP
    #undef N_ZP
    #undef N_ZPX
    #undef N_ZPY
    #undef N_ABX
    #undef N_ABY
    #undef N_IZX
    #undef N_IZY

    res->min_sp = min_s; res->max_sp = max_s;
    if (!is_corpus) rec_oracle(cov, res, ORACLE_STEP_LIMIT, pc, pc, 0, 0, S);
    state->a = A; state->x = X; state->y = Y; state->s = S; state->p = P; state->pc = pc;
    return LIFT_ERR_STEP_LIMIT;
}

const char *novel_oracle_name(NovelOracleKind k) {
    switch (k) {
        case ORACLE_NONE:          return "none";
        case ORACLE_R1_PC_RANGE:   return "r1_pc_range";
        case ORACLE_R1_I_CLEAR:    return "r1_i_clear";
        case ORACLE_R1_BRK:        return "r1_brk";
        case ORACLE_R1_RMW_4016:   return "r1_rmw_4016";
        case ORACLE_UNOFFICIAL_OP: return "unofficial_op";
        case ORACLE_PAGE1_NONPUSH: return "page1_nonpush";
        case ORACLE_BAD_RET_ADDR:  return "bad_ret_addr";
        case ORACLE_NOVEL_WATCH:   return "novel_watch_write";
        case ORACLE_GOAL:          return "goal";
        case ORACLE_SP_WRAP:       return "sp_wrap";
        case ORACLE_STEP_LIMIT:    return "step_limit";
        default:                   return "unknown";
    }
}

const char *novel_event_name(NovelEventKind k) {
    switch (k) {
        case NOVEL_NONE:          return "none";
        case NOVEL_NEW_PAIR:      return "new_writer_byte";
        case NOVEL_RANGE_EXT:     return "range_ext";
        case NOVEL_DISP_TARGET:   return "disp_target";
        case NOVEL_DISP_INDEX:    return "disp_index";
        case NOVEL_MEAS_MAX:      return "measure_max";
        case NOVEL_MEAS_VAL:      return "measure_val";
        case NOVEL_MEAS_WRITE_HI: return "measure_write_hi";
        default:                  return "unknown";
    }
}
