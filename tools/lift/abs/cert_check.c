/*
 * Standalone certificate checker for docs/optimality.md section 3.
 *
 * Shares NO code with the certificate generator's search loop; shares only the
 * ROM loader (rom.c), abstract step (step.c), and binary format (cert.h).
 * Re-validates all five checker conditions directly from the certificate file
 * and ROM alone:
 *   1. Power-on state (after reset) is covered by a not-yet-started (phase 0)
 *      member with label h >= bound_T.
 *   2. For a phase 0 member (in CERT_CLOCK_AFTER_START):
 *        - every successor under an input without Start on either controller
 *          is covered by a phase 0 member with h' >= h;
 *        - every successor under an input with Start on P1 or P2 is covered
 *          by a phase 1 (started) member with h' >= max(0, h - 1).
 *   3. For a started member (phase 1 in AFTER_START, or phase 0 in ALL_STEPS):
 *        - every successor under any input is covered by a started member with
 *          h' >= max(0, h - 1).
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

/* Input cube for checking all 65,536 two-controller inputs in a given clock phase. */
typedef struct {
    Ab       pad0;
    Ab       pad1;
    uint32_t cost;
    uint8_t  next_phase;
} InputCube;

static int get_input_cubes(uint32_t clock_mode, uint8_t phase, InputCube cubes[3]) {
    if (clock_mode == CERT_CLOCK_ALL_STEPS) {
        cubes[0].pad0 = ab_top();
        cubes[0].pad1 = ab_top();
        cubes[0].cost = 1u;
        cubes[0].next_phase = 0u;
        return 1;
    }
    if (phase == 0u) {
        /* Exact cover of {0..255} x {0..255} partitioned on Start bit (bit 3 = 0x08):
         *   0. Neither controller holds Start -> cost 0, stays phase 0
         *   1. Controller 1 holds Start       -> cost 1, moves to phase 1
         *   2. Controller 2 holds Start       -> cost 1, moves to phase 1 */
        cubes[0].pad0 = (Ab){ 0x00u, 0x08u };
        cubes[0].pad1 = (Ab){ 0x00u, 0x08u };
        cubes[0].cost = 0u;
        cubes[0].next_phase = 0u;

        cubes[1].pad0 = (Ab){ 0x08u, 0x08u };
        cubes[1].pad1 = ab_top();
        cubes[1].cost = 1u;
        cubes[1].next_phase = 1u;

        cubes[2].pad0 = ab_top();
        cubes[2].pad1 = (Ab){ 0x08u, 0x08u };
        cubes[2].cost = 1u;
        cubes[2].next_phase = 1u;
        return 3;
    }
    cubes[0].pad0 = ab_top();
    cubes[0].pad1 = ab_top();
    cubes[0].cost = 1u;
    cubes[0].next_phase = 1u;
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
         * greedily split the largest current equivalence class (so distinct modes such
         * as Title vs Demo all get balanced O(1) hash buckets). */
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
    uint32_t min_h
) {
    if (min_h == 0u && ci->top_idx >= 0 && ci->top_phase == want_phase) {
        return true;
    }
    if (target->is_top || !ci->head[want_phase]) {
        return false;
    }
    const uint16_t *keys = ci->keys[want_phase];
    uint32_t nk = ci->n_keys[want_phase];
    for (uint32_t k = 0; k < nk; k++) {
        if (target->ram_mask.b[keys[k]] != 0xFFu) {
            /* Every non-Top member in want_phase has mask 0xFF here, so none can cover target. */
            return false;
        }
    }
    uint64_t h = idx_hash_state(target, want_phase, keys, nk);
    uint32_t slot = (uint32_t)(h & (ci->nbuckets[want_phase] - 1u));
    for (int32_t j = ci->head[want_phase][slot]; j >= 0; j = ci->next[j]) {
        if (recs[j].h < min_h) continue;
        if (state_subset(target, &recs[j].state)) {
            return true;
        }
    }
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
    uint64_t             checked_steps;
    uint64_t             checked_exits;
    uint64_t             unsafes;
    uint64_t             giveups;
    int                  failed;
    char                 err_msg[512];
} CheckWorker;

static void *check_worker_fn(void *arg) {
    CheckWorker *w = (CheckWorker *)arg;
    StepResult sres;
    step_result_init(&sres);
    StepDiag diag;
    step_diag_init(&diag);

    for (uint32_t i = w->tid; i < w->hdr->n_members; i += w->n_threads) {
        if (w->recs[i].state.is_top) continue;
        InputCube cubes[3];
        int n_cubes = get_input_cubes(w->hdr->clock_mode, w->recs[i].phase, cubes);
        for (int ci_i = 0; ci_i < n_cubes; ci_i++) {
            /*
             * Independently step with keep = NULL (do not trust generator's forget set):
             * every raw successor must still be covered by a certificate member!
             */
            abs_step_nmi(w->rom, &w->recs[i].state, cubes[ci_i].pad0, cubes[ci_i].pad1,
                         NULL, &w->cfg, &sres, &diag);
            w->checked_steps++;
            if (sres.has_unsafe) {
                w->failed = 1;
                snprintf(w->err_msg, sizeof(w->err_msg),
                         "CERT_REJECT: condition 5 (safety) violated from member %u (h=%u, phase=%u): %s (%s) @ $%04X op=$%02X",
                         i, w->recs[i].h, w->recs[i].phase,
                         unsafe_reason_name(sres.unsafe_reason),
                         side_cond_name(sres.side_cond_err), sres.unsafe_pc, sres.unsafe_opcode);
                goto done;
            }
            if (sres.gave_up) {
                w->failed = 1;
                snprintf(w->err_msg, sizeof(w->err_msg),
                         "CERT_REJECT: condition 5 (give-up) from member %u (h=%u, phase=%u): %s @ $%04X op=$%02X",
                         i, w->recs[i].h, w->recs[i].phase,
                         giveup_reason_name(sres.giveup_reason),
                         sres.giveup_pc, sres.giveup_opcode);
                goto done;
            }
            if (sres.may_hit_goal_mid_step && w->recs[i].h > cubes[ci_i].cost) {
                w->failed = 1;
                snprintf(w->err_msg, sizeof(w->err_msg),
                         "CERT_REJECT: condition 4 (end condition) violated at member %u (goal reachable mid-step, h=%u > c=%u)",
                         i, w->recs[i].h, cubes[ci_i].cost);
                goto done;
            }
            uint32_t need_h = (w->recs[i].h > cubes[ci_i].cost) ? (w->recs[i].h - cubes[ci_i].cost) : 0u;
            for (uint32_t e = 0; e < sres.n_exits; e++) {
                w->checked_exits++;
                if (!find_covering_member(w->ci, w->recs, &sres.exits[e],
                                          cubes[ci_i].next_phase, need_h)) {
                    w->failed = 1;
                    snprintf(w->err_msg, sizeof(w->err_msg),
                             "CERT_REJECT: condition %s violated at member %u (h=%u, phase=%u, cube=%d, exit=%u/%u): no phase-%u member covers successor with h >= %u",
                             (w->recs[i].phase == 0u) ? "2" : "3",
                             i, w->recs[i].h, w->recs[i].phase, ci_i, e, sres.n_exits,
                             cubes[ci_i].next_phase, need_h);
                    goto done;
                }
            }
        }
    }
done:
    w->unsafes = diag.total_unsafes;
    w->giveups = diag.total_giveups;
    step_result_free(&sres);
    return NULL;
}

int main(int argc, char **argv) {
    const char *rom_path = NULL;
    const char *cert_path = NULL;
    int threads = 4;
    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--rom") == 0 && i + 1 < argc) rom_path = argv[++i];
        else if (strcmp(argv[i], "--cert") == 0 && i + 1 < argc) cert_path = argv[++i];
        else if (strcmp(argv[i], "--threads") == 0 && i + 1 < argc) threads = atoi(argv[++i]);
    }
    if (!rom_path || !cert_path) {
        fprintf(stderr, "usage: lift_abs_check --rom ROM --cert CERT [--threads T]\n");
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
    if (hdr.clock_mode != CERT_CLOCK_ALL_STEPS && hdr.clock_mode != CERT_CLOCK_AFTER_START) {
        fprintf(stderr, "CERT_REJECT: invalid clock_mode %u\n", hdr.clock_mode);
        free(recs);
        return 1;
    }
    if (hdr.goal.n_clauses == 0u || hdr.goal.n_clauses > GOAL_MAX_CLAUSES) {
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
        if (hdr.clock_mode == CERT_CLOCK_ALL_STEPS && recs[i].phase != 0u) {
            fprintf(stderr, "CERT_REJECT: member %u has non-zero phase in ALL_STEPS mode\n", i);
            free(recs);
            return 1;
        }
        if (recs[i].state.is_top) {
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
        if (goal_may_hold(&recs[i].state, &hdr.goal) && recs[i].h != 0u) {
            fprintf(stderr, "CERT_REJECT: condition 4 violated at member %u (may satisfy goal, h=%u != 0)\n",
                    i, recs[i].h);
            free(recs);
            return 1;
        }
    }
    if (!has_top_zero) {
        fprintf(stderr, "CERT_REJECT: condition 5 violated (no Top member with h = 0 and phase = %u)\n",
                top_phase);
        free(recs);
        return 1;
    }

    CoverIndex ci;
    cover_index_build(&ci, recs, hdr.n_members, top_phase);

    StepConfig cfg = cert_header_step_config(&hdr);
    StepResult sres;
    step_result_init(&sres);
    StepDiag diag;
    step_diag_init(&diag);

    /* Condition 1: power-on reset states covered by a phase-0 member with h >= bound_T. */
    uint32_t prem_nmi = 0;
    if (!abs_run_reset(&rom, hdr.ram_fill, &cfg, &sres, &diag, &prem_nmi)) {
        fprintf(stderr, "CERT_REJECT: condition 1/5 reset failed (gave_up=%d:%s unsafe=%d:%s @ $%04X)\n",
                sres.gave_up, giveup_reason_name(sres.giveup_reason),
                sres.has_unsafe, unsafe_reason_name(sres.unsafe_reason),
                sres.has_unsafe ? sres.unsafe_pc : sres.giveup_pc);
        step_result_free(&sres);
        cover_index_free(&ci);
        free(recs);
        return 1;
    }
    if (sres.may_hit_goal_mid_step && hdr.bound_T > 0u) {
        fprintf(stderr, "CERT_REJECT: condition 1/4 violated (goal may hold during reset, T=%u > 0)\n",
                hdr.bound_T);
        step_result_free(&sres);
        cover_index_free(&ci);
        free(recs);
        return 1;
    }
    for (uint32_t e = 0; e < sres.n_exits; e++) {
        bool ok = (!recs[hdr.init_index].state.is_top &&
                   recs[hdr.init_index].phase == 0u &&
                   recs[hdr.init_index].h >= hdr.bound_T &&
                   state_subset(&sres.exits[e], &recs[hdr.init_index].state));
        if (!ok) {
            ok = find_covering_member(&ci, recs, &sres.exits[e], 0u, hdr.bound_T);
        }
        if (!ok) {
            fprintf(stderr, "CERT_REJECT: condition 1 violated (post-reset exit %u not covered by phase-0 member with h >= %u)\n",
                    e, hdr.bound_T);
            step_result_free(&sres);
            cover_index_free(&ci);
            free(recs);
            return 1;
        }
    }
    step_result_free(&sres);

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
        if (threads == 1) check_worker_fn(&workers[0]);
        else pthread_create(&tids[t], NULL, check_worker_fn, &workers[t]);
    }
    if (threads > 1) {
        for (int t = 0; t < threads; t++) pthread_join(tids[t], NULL);
    }

    uint64_t checked_steps = 0, checked_exits = 0, unsafes = diag.total_unsafes, giveups = diag.total_giveups;
    for (int t = 0; t < threads; t++) {
        if (workers[t].failed) {
            fprintf(stderr, "%s\n", workers[t].err_msg);
            cover_index_free(&ci);
            free(recs);
            return 1;
        }
        checked_steps += workers[t].checked_steps;
        checked_exits += workers[t].checked_exits;
        unsafes += workers[t].unsafes;
        giveups += workers[t].giveups;
    }

    double secs = wall_s() - t0;
    printf("CERT_OK bound=%u members=%u checked_steps=%llu checked_exits=%llu unsafes=%llu giveups=%llu time=%.3fs\n",
           hdr.bound_T, hdr.n_members,
           (unsigned long long)checked_steps, (unsigned long long)checked_exits,
           (unsigned long long)unsafes, (unsigned long long)giveups,
           secs);

    cover_index_free(&ci);
    free(recs);
    return 0;
}
