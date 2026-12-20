/*
 * Standalone certificate checker for docs/optimality.md section 3.
 *
 * Shares NO code with the certificate generator's search loop; shares the ROM
 * loader (rom.c), abstract step (step.c), domain/state/decode headers, and
 * binary format (cert.h). Re-validates all five checker conditions directly
 * from the certificate file, ROM, and CLI expectations (--clock, --goal,
 * --ram-fill):
 *   1. Every power-on reset exit (idle loop and every non-inhibited premature
 *      NMI boundary after enabling NMI) is covered by a phase-0 member with
 *      h >= bound_T, and the goal does not hold at power-on or during reset
 *      when bound_T > 0.
 *   2. For a phase 0 member (in CERT_CLOCK_AFTER_START):
 *        - Cube 0 (no Start on either controller on any cycle): cost 0, every
 *          successor covered by a phase 0 member with h' >= h.
 *        - Cube 1 (Top, Top — covers Start held on any cycle/strobe of the
 *          step, including toggling Start between multiple strobes): cost 1,
 *          every successor covered by a phase 0 or phase 1 member with
 *          h' >= max(0, h - 1).
 *   3. For a started member (phase 1 in AFTER_START, or phase 0 in ALL_STEPS):
 *        - every successor under (Top, Top) is covered by a member (phase 0 or
 *          phase 1 in AFTER_START; phase 0 in ALL_STEPS) with h' >= max(0, h - 1).
 *   4. No member with h > 0 contains a state satisfying the end condition, and
 *      no step from a member with h > cost may make the end condition hold at
 *      any instruction boundary during that step.
 *   5. No step from any non-Top member (or reset) is unsafe (R1 safety check +
 *      no write to $4015 with bit 4 set + sec 2 side conditions) or a give-up.
 *      Top (is_top == 1) is allowed only as a started member with h == 0.
 */

#include "cert.h"
#include "rom.h"
#include "step.h"

#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/time.h>

static double wall_s(void) {
    struct timeval tv;
    gettimeofday(&tv, NULL);
    return (double)tv.tv_sec + (double)tv.tv_usec * 1e-6;
}

/* Input cube for checking all per-instruction two-controller input sequences. */
typedef struct {
    Ab       pad0;
    Ab       pad1;
    uint32_t cost;
    uint8_t  next_phase;
    bool     allow_any_phase; /* true: phase 0 or phase 1 member with h' >= need_h may cover */
} InputCube;

static int get_input_cubes(uint32_t clock_mode, uint8_t phase, InputCube cubes[2]) {
    if (clock_mode == CERT_CLOCK_ALL_STEPS || clock_mode == CERT_CLOCK_REGION) {
        cubes[0].pad0 = ab_top();
        cubes[0].pad1 = ab_top();
        cubes[0].cost = 1u;
        cubes[0].next_phase = 0u;
        cubes[0].allow_any_phase = false;
        return 1;
    }
    if (phase == 0u) {
        /* Sound 2-cube cover for per-instruction Pads in Machine.antt (Finding 3):
         *   0. Neither controller holds Start on ANY cycle -> cost 0, stays phase 0
         *   1. Start held on AT LEAST ONE cycle/strobe     -> cost 1, (Top, Top),
         *      may land in phase 0 or phase 1 (since Cube 1 is checked on both!). */
        cubes[0].pad0 = ab_from_kb(0x00u, 0x08u);
        cubes[0].pad1 = ab_from_kb(0x00u, 0x08u);
        cubes[0].cost = 0u;
        cubes[0].next_phase = 0u;
        cubes[0].allow_any_phase = false;

        cubes[1].pad0 = ab_top();
        cubes[1].pad1 = ab_top();
        cubes[1].cost = 1u;
        cubes[1].next_phase = 1u;
        cubes[1].allow_any_phase = true;
        return 2;
    }
    cubes[0].pad0 = ab_top();
    cubes[0].pad1 = ab_top();
    cubes[0].cost = 1u;
    cubes[0].next_phase = 1u;
    cubes[0].allow_any_phase = true;
    return 1;
}

/*
 * Exact, game-agnostic subset index built solely from the loaded certificate.
 * For each phase p in {0, 1}, selects up to IDX_MAX_KEYS RAM addresses whose
 * mask is 0xFF in EVERY non-Top member of phase p, greedily picking the address
 * that best splits the largest remaining bucket on a sampled subset of members.
 * Any exit e covered by a non-Top member m of phase p MUST have mask 0xFF and
 * identical values at those addresses and identical PC, so checking the single
 * matching hash bucket is 100% equivalent to scanning all non-Top members.
 */
#define IDX_MAX_KEYS 16u

typedef struct {
    uint16_t keys[2][IDX_MAX_KEYS];
    uint32_t n_keys[2];
    int32_t *head[2];
    int32_t *next;
    uint32_t nbuckets[2];
    int32_t  top_idx;
    uint8_t  top_phase;
} CoverIndex;

static uint64_t idx_hash_state(const AbsState *st, uint8_t phase,
                               const uint16_t *keys, uint32_t n_keys) {
    uint64_t h = 14695981039346656037ull ^ ((uint64_t)phase << 32) ^ (uint64_t)st->pc;
    h *= 1099511628211ull;
    for (uint32_t k = 0; k < n_keys; k++) {
        h ^= st->ram_val.b[keys[k]];
        h *= 1099511628211ull;
    }
    return h;
}

static void cover_index_build(CoverIndex *ci, const AbsCertRecord *recs,
                              uint32_t n_members, uint8_t top_phase) {
    memset(ci, 0, sizeof(*ci));
    ci->top_idx = -1;
    ci->top_phase = top_phase;
    ci->next = (int32_t *)malloc((size_t)n_members * sizeof(int32_t));
    for (uint32_t i = 0; i < n_members; i++) ci->next[i] = -1;

    uint32_t phase_cnt[2] = { 0u, 0u };
    for (uint32_t i = 0; i < n_members; i++) {
        if (recs[i].state.is_top) {
            if (recs[i].h == 0u && recs[i].phase == top_phase) ci->top_idx = (int32_t)i;
        } else {
            phase_cnt[recs[i].phase]++;
        }
    }

    for (uint8_t p = 0; p < 2u; p++) {
        if (phase_cnt[p] == 0u) continue;
        /* Find RAM bytes with mask == 0xFF in every non-Top member of phase p. */
        RamPlane always_known;
        memset(always_known.b, 0xFF, RAM_SIZE);
        for (uint32_t i = 0; i < n_members; i++) {
            if (recs[i].state.is_top || recs[i].phase != p) continue;
            for (uint32_t w = 0; w < RAM_WORDS; w++) {
                always_known.w[w] &= recs[i].state.ram_mask.w[w];
            }
        }
        /* Sample up to 4096 members of phase p to pick up to IDX_MAX_KEYS bytes that
         * greedily split the largest current equivalence class (so distinct program
         * phases all get balanced O(1) hash buckets). */
        uint32_t samp[4096];
        uint32_t n_samp = 0u;
        uint32_t step = (phase_cnt[p] > 4096u) ? (phase_cnt[p] / 4096u) : 1u;
        uint32_t seen_p = 0u;
        for (uint32_t i = 0; i < n_members && n_samp < 4096u; i++) {
            if (recs[i].state.is_top || recs[i].phase != p) continue;
            if ((seen_p++ % step) == 0u) samp[n_samp++] = i;
        }

        uint16_t cand[RAM_SIZE];
        uint32_t n_cand = 0u;
        for (uint32_t a = 0; a < RAM_SIZE; a++) {
            if (always_known.b[a] != 0xFFu) continue;
            uint8_t v0 = recs[samp[0]].state.ram_val.b[a];
            bool varies = false;
            for (uint32_t s = 1; s < n_samp; s++) {
                if (recs[samp[s]].state.ram_val.b[a] != v0) { varies = true; break; }
            }
            if (varies) cand[n_cand++] = (uint16_t)a;
        }

        uint32_t grp[4096];
        for (uint32_t s = 0; s < n_samp; s++) grp[s] = 0u;
        uint32_t n_grp = 1u;
        uint8_t  used_cand[RAM_SIZE];
        memset(used_cand, 0, sizeof(used_cand));

        uint32_t nb = 0u;
        uint16_t best_a[IDX_MAX_KEYS];
        uint32_t grp_cnt[4096];
        uint32_t sub_idx[4096];
        for (uint32_t k = 0; k < IDX_MAX_KEYS && n_cand > 0u; k++) {
            /* Find the currently largest group among sampled members. */
            memset(grp_cnt, 0, n_grp * sizeof(uint32_t));
            for (uint32_t s = 0; s < n_samp; s++) grp_cnt[grp[s]]++;
            uint32_t big_g = 0u, big_sz = grp_cnt[0];
            for (uint32_t g = 1u; g < n_grp; g++) {
                if (grp_cnt[g] > big_sz) { big_sz = grp_cnt[g]; big_g = g; }
            }
            if (big_sz <= 2u) break;
            uint32_t n_sub = 0u;
            for (uint32_t s = 0; s < n_samp; s++) {
                if (grp[s] == big_g) sub_idx[n_sub++] = s;
            }
            /* Pick unused candidate byte that maximizes distinct values inside `big_g`. */
            int best_ci = -1;
            uint32_t best_sc = 1u;
            for (uint32_t ci_k = 0; ci_k < n_cand; ci_k++) {
                if (used_cand[ci_k]) continue;
                uint16_t a = cand[ci_k];
                uint64_t seen[4] = { 0, 0, 0, 0 };
                for (uint32_t si = 0; si < n_sub; si++) {
                    uint8_t v = recs[samp[sub_idx[si]]].state.ram_val.b[a];
                    seen[v >> 6] |= (1ull << (v & 63u));
                }
                uint32_t sc = (uint32_t)(__builtin_popcountll(seen[0]) +
                                         __builtin_popcountll(seen[1]) +
                                         __builtin_popcountll(seen[2]) +
                                         __builtin_popcountll(seen[3]));
                if (sc > best_sc) {
                    best_sc = sc;
                    best_ci = (int)ci_k;
                }
            }
            if (best_ci < 0) break;
            used_cand[best_ci] = 1u;
            uint16_t chosen = cand[best_ci];
            best_a[nb++] = chosen;

            /* Refine group IDs on all sampled members using `chosen`. */
            uint64_t pair_key[4096];
            uint32_t next_g = 0u;
            /* Simple hash-free pair refinement via open-addressed table of size 8192. */
            uint64_t ht_k[8192];
            uint32_t ht_v[8192];
            uint8_t  ht_u[8192];
            memset(ht_u, 0, sizeof(ht_u));
            for (uint32_t s = 0; s < n_samp; s++) {
                uint64_t pk = ((uint64_t)grp[s] << 8) | (uint64_t)recs[samp[s]].state.ram_val.b[chosen];
                pair_key[s] = pk;
                uint32_t slot = (uint32_t)((pk * 11400714819323198485ull) >> 51) & 8191u;
                while (ht_u[slot] && ht_k[slot] != pk) slot = (slot + 1u) & 8191u;
                if (!ht_u[slot]) {
                    ht_u[slot] = 1u;
                    ht_k[slot] = pk;
                    ht_v[slot] = next_g++;
                }
                grp[s] = ht_v[slot];
            }
            (void)pair_key;
            n_grp = next_g;
        }
        ci->n_keys[p] = nb;
        for (uint32_t k = 0; k < nb; k++) ci->keys[p][k] = best_a[k];

        uint32_t bcap = 1024u;
        while (bcap < phase_cnt[p] * 2u && bcap < (1u << 20)) bcap <<= 1;
        ci->nbuckets[p] = bcap;
        ci->head[p] = (int32_t *)malloc((size_t)bcap * sizeof(int32_t));
        for (uint32_t b = 0; b < bcap; b++) ci->head[p][b] = -1;

        uint32_t bmask = bcap - 1u;
        for (uint32_t i = 0; i < n_members; i++) {
            if (recs[i].state.is_top || recs[i].phase != p) continue;
            uint64_t h = idx_hash_state(&recs[i].state, p, ci->keys[p], ci->n_keys[p]);
            uint32_t slot = (uint32_t)(h & bmask);
            ci->next[i] = ci->head[p][slot];
            ci->head[p][slot] = (int32_t)i;
        }
    }
}

static void cover_index_free(CoverIndex *ci) {
    free(ci->head[0]);
    free(ci->head[1]);
    free(ci->next);
    memset(ci, 0, sizeof(*ci));
}

static bool find_covering_member(
    const CoverIndex *ci,
    const AbsCertRecord *recs,
    const AbsState *target,
    uint8_t want_phase,
    uint32_t min_h,
    int32_t *out_best_idx
) {
    if (out_best_idx) *out_best_idx = -1;
    if (min_h == 0u && ci->top_idx >= 0 && ci->top_phase == want_phase) {
        if (out_best_idx) *out_best_idx = ci->top_idx;
        return true;
    }
    if (target->is_top || !ci->head[want_phase]) {
        return false;
    }
    const uint16_t *keys = ci->keys[want_phase];
    uint32_t nk = ci->n_keys[want_phase];
    for (uint32_t k = 0; k < nk; k++) {
        if (target->ram_mask.b[keys[k]] != 0xFFu) {
            return false;
        }
    }
    uint64_t h = idx_hash_state(target, want_phase, keys, nk);
    uint32_t slot = (uint32_t)(h & (ci->nbuckets[want_phase] - 1u));
    int32_t best = -1;
    for (int32_t j = ci->head[want_phase][slot]; j >= 0; j = ci->next[j]) {
        if (state_subset(target, &recs[j].state)) {
            if (recs[j].h >= min_h) {
                if (out_best_idx) *out_best_idx = j;
                return true;
            }
            if (best < 0 || recs[j].h > recs[best].h) best = j;
        }
    }
    if (out_best_idx) *out_best_idx = best;
    return false;
}

typedef struct {
    const NromRom       *rom;
    const AbsCertHeader *hdr;
    const AbsCertRecord *recs;
    const CoverIndex    *ci;
    StepConfig           cfg;
    uint32_t             tid;
    uint32_t             n_threads;
    bool                 report_all;
    bool                 audit_mode;
    uint32_t             audit_shard_id;
    uint32_t             audit_shard_n;
    uint64_t             checked_members;
    uint64_t             checked_steps;
    uint64_t             checked_exits;
    uint64_t             region_exits_hit;
    uint64_t             unsafes;
    uint64_t             giveups;
    uint64_t             n_violations;
    uint64_t             fail_members_unsafe;
    uint64_t             fail_members_giveup;
    uint64_t             fail_members_goal;
    uint64_t             fail_members_uncovered;
    uint64_t             pre_start_multi_strobe;
    uint64_t             post_start_multi_strobe;
    StepAuditCounters    audit;
    int                  failed;
    char                 err_msg[512];
} CheckWorker;

static bool find_covering_member_any(
    const CoverIndex *ci, const AbsCertRecord *recs, const AbsState *target,
    uint8_t primary_phase, bool allow_any_phase, uint32_t min_h, int32_t *out_best_idx
) {
    if (find_covering_member(ci, recs, target, primary_phase, min_h, out_best_idx)) {
        return true;
    }
    if (allow_any_phase) {
        uint8_t other = (primary_phase == 0u) ? 1u : 0u;
        int32_t b2 = -1;
        if (find_covering_member(ci, recs, target, other, min_h, &b2)) {
            if (out_best_idx) *out_best_idx = b2;
            return true;
        }
    }
    return false;
}

static void *check_worker_fn(void *arg) {
    CheckWorker *w = (CheckWorker *)arg;
    StepResult sres;
    step_result_init(&sres);
    StepDiag diag;
    step_diag_init(&diag);
    StepConfig lcfg = w->cfg;
    if (w->audit_mode) lcfg.audit = &w->audit;

    bool is_region = (w->hdr->clock_mode == CERT_CLOCK_REGION);

    for (uint32_t i = w->tid; i < w->hdr->n_members; i += w->n_threads) {
        if (w->recs[i].state.is_top) continue;
        if (w->audit_shard_n > 1u && ((i / w->n_threads) % w->audit_shard_n) != w->audit_shard_id) continue;
        w->checked_members++;
        InputCube cubes[2];
        int n_cubes = get_input_cubes(w->hdr->clock_mode, w->recs[i].phase, cubes);
        bool mem_unsafe = false, mem_giveup = false, mem_goal = false, mem_uncov = false;
        for (int ci_i = 0; ci_i < n_cubes; ci_i++) {
            uint64_t ms_before = w->audit.steps_multi_strobe;
            /*
             * Step with keep = NULL (do not trust generator's forget set):
             * every raw successor must still be covered by a certificate member!
             */
            abs_step_nmi(w->rom, &w->recs[i].state, cubes[ci_i].pad0, cubes[ci_i].pad1,
                         NULL, &lcfg, &sres, &diag);
            w->checked_steps++;
            if (w->audit_mode && w->audit.steps_multi_strobe > ms_before) {
                if (w->recs[i].phase == 0u && cubes[ci_i].cost == 0u) w->pre_start_multi_strobe++;
                else w->post_start_multi_strobe++;
            }
            if (sres.has_unsafe) {
                mem_unsafe = true;
                if (!w->failed) {
                    w->failed = 1;
                    snprintf(w->err_msg, sizeof(w->err_msg),
                             "CERT_REJECT: condition 5 (safety) violated from member %u (h=%u, phase=%u): %s (%s) @ $%04X op=$%02X",
                             i, w->recs[i].h, w->recs[i].phase,
                             unsafe_reason_name(sres.unsafe_reason),
                             side_cond_name(sres.side_cond_err), sres.unsafe_pc, sres.unsafe_opcode);
                }
                if (!w->audit_mode) goto done;
                continue;
            }
            if (sres.gave_up) {
                mem_giveup = true;
                if (!w->failed) {
                    w->failed = 1;
                    snprintf(w->err_msg, sizeof(w->err_msg),
                             "CERT_REJECT: condition 5 (give-up) from member %u (h=%u, phase=%u): %s @ $%04X op=$%02X",
                             i, w->recs[i].h, w->recs[i].phase,
                             giveup_reason_name(sres.giveup_reason),
                             sres.giveup_pc, sres.giveup_opcode);
                }
                if (!w->audit_mode) goto done;
                continue;
            }
            if (!is_region && sres.may_hit_goal_mid_step && w->recs[i].h > cubes[ci_i].cost) {
                mem_goal = true;
                if (!w->failed) {
                    w->failed = 1;
                    snprintf(w->err_msg, sizeof(w->err_msg),
                             "CERT_REJECT: condition 4 (end condition) violated at member %u (goal reachable mid-step, h=%u > c=%u)",
                             i, w->recs[i].h, cubes[ci_i].cost);
                }
                if (!w->audit_mode) goto done;
            }
            uint32_t need_h = (w->recs[i].h > cubes[ci_i].cost) ? (w->recs[i].h - cubes[ci_i].cost) : 0u;
            for (uint32_t e = 0; e < sres.n_exits; e++) {
                w->checked_exits++;
                if (is_region) {
                    uint32_t ex_h = 0u, ex_idx = 0u;
                    if (cert_is_definite_region_exit(w->hdr, &sres.exits[e], &ex_h, &ex_idx)) {
                        w->region_exits_hit++;
                        if (ex_h >= need_h) continue;
                        w->n_violations++;
                        if (w->report_all) {
                            printf("VIOL_EXIT member=%u exit=%u/%u region_exit=%u h=%u exit_h=%u shortfall=%u\n",
                                   i, e, sres.n_exits, ex_idx, w->recs[i].h, ex_h, need_h - ex_h);
                            continue;
                        }
                        w->failed = 1;
                        snprintf(w->err_msg, sizeof(w->err_msg),
                                 "CERT_REJECT: region exit %u from member %u (h=%u) has exit_h=%u < need_h=%u (shortfall=%u)",
                                 ex_idx, i, w->recs[i].h, ex_h, need_h, need_h - ex_h);
                        goto done;
                    }
                    int32_t best_j = -1;
                    if (!find_covering_member(w->ci, w->recs, &sres.exits[e], 0u, need_h, &best_j)) {
                        w->n_violations++;
                        if (w->report_all) {
                            if (best_j >= 0) {
                                printf("VIOL_EDGE member=%u exit=%u/%u cover=%d h=%u cover_h=%u shortfall=%u\n",
                                       i, e, sres.n_exits, best_j, w->recs[i].h, w->recs[best_j].h,
                                       need_h - w->recs[best_j].h);
                            } else {
                                printf("VIOL_UNCOVERED member=%u exit=%u/%u h=%u\n",
                                       i, e, sres.n_exits, w->recs[i].h);
                            }
                            continue;
                        }
                        w->failed = 1;
                        if (best_j >= 0) {
                            snprintf(w->err_msg, sizeof(w->err_msg),
                                     "CERT_REJECT: region edge member %u (h=%u) exit %u/%u covered by %d (h=%u < %u, shortfall=%u)",
                                     i, w->recs[i].h, e, sres.n_exits, best_j,
                                     w->recs[best_j].h, need_h, need_h - w->recs[best_j].h);
                        } else {
                            snprintf(w->err_msg, sizeof(w->err_msg),
                                     "CERT_REJECT: region member %u exit %u/%u neither matches a named exit nor is covered",
                                     i, e, sres.n_exits);
                        }
                        goto done;
                    }
                    continue;
                }
                if (!find_covering_member_any(w->ci, w->recs, &sres.exits[e],
                                              cubes[ci_i].next_phase, cubes[ci_i].allow_any_phase,
                                              need_h, NULL)) {
                    mem_uncov = true;
                    if (!w->failed) {
                        w->failed = 1;
                        snprintf(w->err_msg, sizeof(w->err_msg),
                                 "CERT_REJECT: condition %s violated at member %u (h=%u, phase=%u, cube=%d, exit=%u/%u): no member covers successor with h >= %u",
                                 (w->recs[i].phase == 0u) ? "2" : "3",
                                 i, w->recs[i].h, w->recs[i].phase, ci_i, e, sres.n_exits, need_h);
                    }
                    if (!w->audit_mode) goto done;
                }
            }
        }
        if (mem_unsafe) w->fail_members_unsafe++;
        if (mem_giveup) w->fail_members_giveup++;
        if (mem_goal)   w->fail_members_goal++;
        if (mem_uncov)  w->fail_members_uncovered++;
    }
done:
    w->unsafes = diag.total_unsafes;
    w->giveups = diag.total_giveups;
    step_result_free(&sres);
    return NULL;
}

static bool load_goal_file(const char *path, GoalSpec *g) {
    FILE *f = fopen(path, "r");
    if (!f) return false;
    char line[256];
    while (fgets(line, sizeof(line), f)) {
        char *p = line;
        while (*p == ' ' || *p == '\t') p++;
        if (*p == '\0' || *p == '\n' || *p == '\r' || *p == '#') continue;
        char *tok = strtok(p, " \t\r\n");
        while (tok) {
            if (g->n_clauses >= GOAL_MAX_CLAUSES ||
                !cert_parse_goal_clause(tok, &g->clauses[g->n_clauses])) {
                fclose(f);
                return false;
            }
            g->n_clauses++;
            tok = strtok(NULL, " \t\r\n");
        }
    }
    fclose(f);
    return true;
}

int main(int argc, char **argv) {
    setvbuf(stdout, NULL, _IOLBF, 0);
    const char *rom_path = NULL;
    const char *cert_path = NULL;
    const char *goal_file = NULL;
    bool has_clock = false;
    uint32_t want_clock = 0u;
    bool has_ram_fill = false;
    uint8_t want_ram_fill = 0u;
    GoalSpec want_goal;
    memset(&want_goal, 0, sizeof(want_goal));
    int threads = 4;
    bool report_all = false;
    bool audit_mode = false;
    uint32_t audit_shard_id = 0u, audit_shard_n = 1u;
    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--rom") == 0 && i + 1 < argc) rom_path = argv[++i];
        else if (strcmp(argv[i], "--cert") == 0 && i + 1 < argc) cert_path = argv[++i];
        else if (strcmp(argv[i], "--clock") == 0 && i + 1 < argc) {
            const char *cm = argv[++i];
            if (strcmp(cm, "all") == 0)         { want_clock = CERT_CLOCK_ALL_STEPS; has_clock = true; }
            else if (strcmp(cm, "start") == 0)  { want_clock = CERT_CLOCK_AFTER_START; has_clock = true; }
            else if (strcmp(cm, "region") == 0) { want_clock = CERT_CLOCK_REGION; has_clock = true; }
            else { fprintf(stderr, "CERT_REJECT: unknown --clock '%s'\n", cm); return 2; }
        }
        else if (strcmp(argv[i], "--ram-fill") == 0 && i + 1 < argc) {
            char *end = NULL;
            unsigned long v = strtoul(argv[++i], &end, 16);
            if (!end || *end != '\0' || v > 0xFFul) {
                fprintf(stderr, "CERT_REJECT: invalid --ram-fill\n");
                return 2;
            }
            want_ram_fill = (uint8_t)v;
            has_ram_fill = true;
        }
        else if (strcmp(argv[i], "--goal") == 0 && i + 1 < argc) {
            if (want_goal.n_clauses >= GOAL_MAX_CLAUSES ||
                !cert_parse_goal_clause(argv[++i], &want_goal.clauses[want_goal.n_clauses])) {
                fprintf(stderr, "CERT_REJECT: invalid --goal clause\n");
                return 2;
            }
            want_goal.n_clauses++;
        }
        else if (strcmp(argv[i], "--goal-file") == 0 && i + 1 < argc) goal_file = argv[++i];
        else if (strcmp(argv[i], "--threads") == 0 && i + 1 < argc) threads = atoi(argv[++i]);
        else if (strcmp(argv[i], "--report-violations") == 0) report_all = true;
        else if (strcmp(argv[i], "--audit") == 0) audit_mode = true;
        else if (strcmp(argv[i], "--audit-shard") == 0 && i + 1 < argc) {
            unsigned a = 0, b = 1;
            if (sscanf(argv[++i], "%u/%u", &a, &b) != 2 || b == 0u || a >= b) {
                fprintf(stderr, "CERT_REJECT: invalid --audit-shard (expected k/n)\n");
                return 2;
            }
            audit_shard_id = a;
            audit_shard_n = b;
            audit_mode = true;
        }
    }
    if (goal_file && !load_goal_file(goal_file, &want_goal)) {
        fprintf(stderr, "CERT_REJECT: cannot load --goal-file %s\n", goal_file);
        return 2;
    }
    if (!rom_path || !cert_path || !has_clock) {
        fprintf(stderr, "usage: lift_abs_check --rom ROM --cert CERT --clock all|start|region [--goal CLAUSE... | --goal-file FILE] [--ram-fill HEX] [--threads T] [--report-violations] [--audit]\n");
        return 2;
    }
    if (want_clock != CERT_CLOCK_REGION && (want_goal.n_clauses == 0u || !has_ram_fill)) {
        fprintf(stderr, "CERT_REJECT: --goal (or --goal-file) and --ram-fill are required for --clock %s\n",
                cert_clock_name(want_clock));
        return 2;
    }
    if (threads < 1) threads = 1;
    if (threads > 4) threads = 4;

    double t0 = wall_s();
    NromRom rom;
    char err[256];
    if (!rom_load_file(rom_path, &rom, err, sizeof(err))) {
        fprintf(stderr, "CERT_REJECT: rom error: %s\n", err);
        return 1;
    }

    AbsCertHeader hdr;
    AbsCertRecord *recs = NULL;
    if (!cert_read_file(cert_path, &hdr, &recs, err, sizeof(err))) {
        fprintf(stderr, "CERT_REJECT: %s\n", err);
        return 1;
    }

    /* Verify ROM hash matches header. */
    if (memcmp(hdr.rom_sha1, rom.sha1, 20) != 0 || memcmp(hdr.prg_sha1, rom.prg_sha1, 20) != 0) {
        fprintf(stderr, "CERT_REJECT: ROM SHA-1 mismatch\n");
        free(recs);
        return 1;
    }
    /* Finding 8: verify expected clock, ram_fill, and goal match header verbatim. */
    if (hdr.clock_mode != want_clock) {
        fprintf(stderr, "CERT_REJECT: header clock_mode=%s differs from expected --clock %s\n",
                cert_clock_name(hdr.clock_mode), cert_clock_name(want_clock));
        free(recs);
        return 1;
    }
    bool is_region = (hdr.clock_mode == CERT_CLOCK_REGION);
    if (!is_region) {
        if (hdr.ram_fill != want_ram_fill) {
            fprintf(stderr, "CERT_REJECT: header ram_fill=%02X differs from expected %02X\n",
                    hdr.ram_fill, want_ram_fill);
            free(recs);
            return 1;
        }
        if (!cert_goals_equal(&hdr.goal, &want_goal)) {
            char hbuf[256], wbuf[256];
            cert_format_goal(&hdr.goal, hbuf, sizeof(hbuf));
            cert_format_goal(&want_goal, wbuf, sizeof(wbuf));
            fprintf(stderr, "CERT_REJECT: header goal=%s differs from expected %s\n", hbuf, wbuf);
            free(recs);
            return 1;
        }
    }
    if (!is_region && (hdr.goal.n_clauses == 0u || hdr.goal.n_clauses > GOAL_MAX_CLAUSES)) {
        fprintf(stderr, "CERT_REJECT: invalid goal clause count %u\n", hdr.goal.n_clauses);
        free(recs);
        return 1;
    }
    if (hdr.init_index >= hdr.n_members) {
        fprintf(stderr, "CERT_REJECT: init_index %u out of bounds (%u)\n",
                hdr.init_index, hdr.n_members);
        free(recs);
        return 1;
    }

    uint8_t top_phase = (hdr.clock_mode == CERT_CLOCK_AFTER_START) ? 1u : 0u;

    /* Canonical check + Top check + Condition 4 (goal states have h == 0). */
    bool has_top_zero = false;
    for (uint32_t i = 0; i < hdr.n_members; i++) {
        if (!abs_state_is_canonical(&recs[i].state)) {
            fprintf(stderr, "CERT_REJECT: member %u has non-canonical AbsState\n", i);
            free(recs);
            return 1;
        }
        if (recs[i].phase > 1u || recs[i]._pad[0] || recs[i]._pad[1] || recs[i]._pad[2]) {
            fprintf(stderr, "CERT_REJECT: member %u has invalid phase/padding\n", i);
            free(recs);
            return 1;
        }
        if ((hdr.clock_mode == CERT_CLOCK_ALL_STEPS || is_region) && recs[i].phase != 0u) {
            fprintf(stderr, "CERT_REJECT: member %u has non-zero phase\n", i);
            free(recs);
            return 1;
        }
        if (recs[i].state.is_top) {
            if (is_region) {
                fprintf(stderr, "CERT_REJECT: Top member %u is forbidden in REGION mode\n", i);
                free(recs);
                return 1;
            }
            if (recs[i].h != 0u) {
                fprintf(stderr, "CERT_REJECT: condition 4 violated at Top member %u (h=%u != 0)\n",
                        i, recs[i].h);
                free(recs);
                return 1;
            }
            if (recs[i].phase != top_phase) {
                fprintf(stderr, "CERT_REJECT: condition 5 violated at Top member %u (phase=%u != %u)\n",
                        i, recs[i].phase, top_phase);
                free(recs);
                return 1;
            }
            has_top_zero = true;
        }
        if (!is_region && goal_may_hold(&recs[i].state, &hdr.goal) && recs[i].h != 0u) {
            fprintf(stderr, "CERT_REJECT: condition 4 violated at member %u (may satisfy goal, h=%u != 0)\n",
                    i, recs[i].h);
            free(recs);
            return 1;
        }
    }
    if (!is_region && !has_top_zero) {
        fprintf(stderr, "CERT_REJECT: condition 5 violated (no Top member with h = 0 and phase = %u)\n",
                top_phase);
        free(recs);
        return 1;
    }

    CoverIndex ci;
    cover_index_build(&ci, recs, hdr.n_members, top_phase);

    StepConfig cfg = cert_header_step_config(&hdr);
    StepDiag diag;
    step_diag_init(&diag);
    StepAuditCounters total_audit;
    memset(&total_audit, 0, sizeof(total_audit));
    bool cond1_failed = false;
    char cond1_err[512] = "";
    uint32_t reset_exits_total = 0u, reset_exits_uncov = 0u;
    uint32_t prem_nmi = 0u;

    if (is_region) {
        if (recs[hdr.init_index].state.is_top || recs[hdr.init_index].h < hdr.bound_T) {
            fprintf(stderr, "CERT_REJECT: region init_index %u has h=%u < bound_T=%u\n",
                    hdr.init_index, recs[hdr.init_index].h, hdr.bound_T);
            cover_index_free(&ci);
            free(recs);
            return 1;
        }
    } else {
        /* Condition 1: every power-on reset exit (idle + premature NMI boundaries)
         * is covered by a phase-0 member with h >= bound_T. */
        StepResult sres;
        step_result_init(&sres);
        StepConfig rcfg = cfg;
        if (audit_mode) rcfg.audit = &total_audit;
        if (!abs_run_reset(&rom, hdr.ram_fill, &rcfg, &sres, &diag, &prem_nmi)) {
            snprintf(cond1_err, sizeof(cond1_err),
                     "CERT_REJECT: condition 1/5 reset failed (gave_up=%d:%s unsafe=%d:%s @ $%04X)",
                     sres.gave_up, giveup_reason_name(sres.giveup_reason),
                     sres.has_unsafe, unsafe_reason_name(sres.unsafe_reason),
                     sres.has_unsafe ? sres.unsafe_pc : sres.giveup_pc);
            cond1_failed = true;
        } else if (sres.may_hit_goal_mid_step && hdr.bound_T > 0u) {
            snprintf(cond1_err, sizeof(cond1_err),
                     "CERT_REJECT: condition 1/4 violated (goal may hold at power-on or during reset, T=%u > 0)",
                     hdr.bound_T);
            cond1_failed = true;
        } else {
            reset_exits_total = sres.n_exits;
            for (uint32_t e = 0; e < sres.n_exits; e++) {
                bool ok = (!recs[hdr.init_index].state.is_top &&
                           recs[hdr.init_index].phase == 0u &&
                           recs[hdr.init_index].h >= hdr.bound_T &&
                           state_subset(&sres.exits[e], &recs[hdr.init_index].state));
                if (!ok) {
                    ok = find_covering_member(&ci, recs, &sres.exits[e], 0u, hdr.bound_T, NULL);
                }
                if (!ok) {
                    reset_exits_uncov++;
                    if (!cond1_failed) {
                        cond1_failed = true;
                        snprintf(cond1_err, sizeof(cond1_err),
                                 "CERT_REJECT: condition 1 violated (post-reset exit %u/%u at pc=$%04X not covered by phase-0 member with h >= %u)",
                                 e, sres.n_exits, sres.exits[e].pc, hdr.bound_T);
                    }
                }
            }
        }
        step_result_free(&sres);
        if (cond1_failed && !audit_mode) {
            fprintf(stderr, "%s\n", cond1_err);
            cover_index_free(&ci);
            free(recs);
            return 1;
        }
    }

    /* Conditions 2, 3, 4b, 5 for every non-Top member (parallelized up to 4 threads). */
    if (hdr.n_members < 64u) threads = 1;
    CheckWorker workers[4];
    pthread_t tids[4];
    for (int t = 0; t < threads; t++) {
        memset(&workers[t], 0, sizeof(CheckWorker));
        workers[t].rom = &rom;
        workers[t].hdr = &hdr;
        workers[t].recs = recs;
        workers[t].ci = &ci;
        workers[t].cfg = cfg;
        workers[t].tid = (uint32_t)t;
        workers[t].n_threads = (uint32_t)threads;
        workers[t].report_all = report_all;
        workers[t].audit_mode = audit_mode;
        workers[t].audit_shard_id = audit_shard_id;
        workers[t].audit_shard_n = audit_shard_n;
        if (threads == 1) check_worker_fn(&workers[0]);
        else pthread_create(&tids[t], NULL, check_worker_fn, &workers[t]);
    }
    if (threads > 1) {
        for (int t = 0; t < threads; t++) pthread_join(tids[t], NULL);
    }

    uint64_t checked_members = 0, checked_steps = 0, checked_exits = 0, region_exits_hit = 0;
    uint64_t unsafes = diag.total_unsafes, giveups = diag.total_giveups, n_viol = 0;
    uint64_t fm_unsafe = 0, fm_giveup = 0, fm_goal = 0, fm_uncov = 0;
    uint64_t pre_ms = 0, post_ms = 0;
    const char *first_worker_err = NULL;
    for (int t = 0; t < threads; t++) {
        if (workers[t].failed && !first_worker_err) first_worker_err = workers[t].err_msg;
        checked_members += workers[t].checked_members;
        checked_steps += workers[t].checked_steps;
        checked_exits += workers[t].checked_exits;
        region_exits_hit += workers[t].region_exits_hit;
        unsafes += workers[t].unsafes;
        giveups += workers[t].giveups;
        n_viol += workers[t].n_violations;
        fm_unsafe += workers[t].fail_members_unsafe;
        fm_giveup += workers[t].fail_members_giveup;
        fm_goal   += workers[t].fail_members_goal;
        fm_uncov  += workers[t].fail_members_uncovered;
        pre_ms    += workers[t].pre_start_multi_strobe;
        post_ms   += workers[t].post_start_multi_strobe;
        if (audit_mode) step_audit_merge(&total_audit, &workers[t].audit);
    }

    double secs = wall_s() - t0;
    if (audit_mode) {
        printf("AUDIT_SHARD id=%u/%u checked_members=%llu checked_steps=%llu time=%.3fs\n",
               audit_shard_id, audit_shard_n,
               (unsigned long long)checked_members, (unsigned long long)checked_steps, secs);
        printf("AUDIT_RESET exits=%u uncovered=%u prem_nmi_windows=%u\n",
               reset_exits_total, reset_exits_uncov, prem_nmi);
        printf("AUDIT_FAILS unsafe_members=%llu giveup_members=%llu goal_members=%llu uncovered_members=%llu\n",
               (unsigned long long)fm_unsafe, (unsigned long long)fm_giveup,
               (unsigned long long)fm_goal, (unsigned long long)fm_uncov);
        printf("AUDIT_COUNTERS pruned_with_rel=%llu inserted_with_rel=%llu pull_unk_sp=%llu "
               "pre_start_multi_strobe=%llu post_start_multi_strobe=%llu rmw_reg=%llu "
               "dummy_read_reg=%llu weak_write_2000=%llu ppu2007_reads=%llu ppu2007_from_image=%llu "
               "max_pre_disable_instrs=%llu max_pre_disable_cycles=%llu\n",
               (unsigned long long)total_audit.pruned_with_relation,
               (unsigned long long)total_audit.inserted_with_relation,
               (unsigned long long)total_audit.pull_unknown_sp,
               (unsigned long long)pre_ms,
               (unsigned long long)post_ms,
               (unsigned long long)total_audit.rmw_on_register,
               (unsigned long long)total_audit.dummy_read_on_register,
               (unsigned long long)total_audit.weak_write_2000,
               (unsigned long long)total_audit.ppudata_2007_reads,
               (unsigned long long)total_audit.ppudata_2007_from_image,
               (unsigned long long)total_audit.max_pre_disable_instrs,
               (unsigned long long)total_audit.max_pre_disable_cycles);
    }
    if (audit_shard_n > 1u) {
        fprintf(stderr, "AUDIT_SHARD_PARTIAL: partial shard %u/%u is not a full verification\n",
                audit_shard_id, audit_shard_n);
        cover_index_free(&ci);
        free(recs);
        return 1;
    }
    if (cond1_failed) {
        fprintf(stderr, "%s\n", cond1_err);
        if (first_worker_err) fprintf(stderr, "%s\n", first_worker_err);
        cover_index_free(&ci);
        free(recs);
        return 1;
    }
    if (first_worker_err) {
        fprintf(stderr, "%s\n", first_worker_err);
        cover_index_free(&ci);
        free(recs);
        return 1;
    }
    if (n_viol > 0u) {
        fprintf(stderr, "CERT_REJECT: %llu edge violations reported (members=%u checked_steps=%llu time=%.3fs)\n",
                (unsigned long long)n_viol, hdr.n_members, (unsigned long long)checked_steps, secs);
        cover_index_free(&ci);
        free(recs);
        return 1;
    }

    char prg_hex[41];
    sha1_hex(rom.prg_sha1, prg_hex);
    char goal_str[256];
    cert_format_goal(&hdr.goal, goal_str, sizeof(goal_str));

    if (is_region) {
        printf("CERT_OK region=1 bound=%u prg=%s clock=region members=%u checked_steps=%llu checked_exits=%llu region_exits=%llu unsafes=%llu giveups=%llu time=%.3fs\n",
               hdr.bound_T, prg_hex, hdr.n_members,
               (unsigned long long)checked_steps, (unsigned long long)checked_exits,
               (unsigned long long)region_exits_hit,
               (unsigned long long)unsafes, (unsigned long long)giveups, secs);
    } else {
        printf("CERT_OK bound=%u prg=%s clock=%s ram_fill=%02X goal=%s members=%u checked_steps=%llu checked_exits=%llu unsafes=%llu giveups=%llu time=%.3fs\n",
               hdr.bound_T, prg_hex, cert_clock_name(hdr.clock_mode), hdr.ram_fill, goal_str,
               hdr.n_members,
               (unsigned long long)checked_steps, (unsigned long long)checked_exits,
               (unsigned long long)unsafes, (unsigned long long)giveups,
               secs);
    }

    cover_index_free(&ci);
    free(recs);
    return 0;
}
