/*
 * Standalone certificate checker for docs/optimality.md section 3.
 *
 * Shares NO code with the certificate generator's search loop; shares only the
 * ROM loader (rom.c), abstract step (step.c), and binary format (cert.h).
 * Re-validates conditions 1..4, mid-step goal checking, and R1 safety directly
 * from the certificate file and ROM alone.
 */

#include "cert.h"
#include "rom.h"
#include "step.h"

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
        /* Exact partition of {0..255} x {0..255} on Start bit (bit 3 = 0x08):
         *   1. Neither Start held -> cost 0, stays phase 0
         *   2. P1 Start held      -> cost 1, moves to phase 1
         *   3. P2 Start held      -> cost 1, moves to phase 1 */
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

static bool find_covering_member(
    const AbsCertRecord *recs,
    uint32_t n_members,
    const AbsState *target,
    uint8_t want_phase,
    uint32_t min_h
) {
    for (uint32_t j = 0; j < n_members; j++) {
        if (!recs[j].state.is_top && recs[j].phase != want_phase) continue;
        if (recs[j].h < min_h) continue;
        if (state_subset(target, &recs[j].state)) {
            return true;
        }
    }
    return false;
}

int main(int argc, char **argv) {
    const char *rom_path = NULL;
    const char *cert_path = NULL;
    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--rom") == 0 && i + 1 < argc) rom_path = argv[++i];
        else if (strcmp(argv[i], "--cert") == 0 && i + 1 < argc) cert_path = argv[++i];
    }
    if (!rom_path || !cert_path) {
        fprintf(stderr, "usage: lift_abs_check --rom ROM --cert CERT\n");
        return 2;
    }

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

    /* Canonical check + Condition 4 (Top with h = 0) + Condition 3a (goal states have h = 0). */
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
        if (recs[i].state.is_top && recs[i].h == 0u) {
            has_top_zero = true;
        }
        if (goal_may_hold(&recs[i].state, &hdr.goal) && recs[i].h != 0u) {
            fprintf(stderr, "CERT_REJECT: condition 3 violated at member %u (may satisfy goal, h=%u != 0)\n",
                    i, recs[i].h);
            free(recs);
            return 1;
        }
    }
    if (!has_top_zero) {
        fprintf(stderr, "CERT_REJECT: condition 4 violated (no Top member with h = 0)\n");
        free(recs);
        return 1;
    }

    StepConfig cfg = cert_header_step_config(&hdr);
    StepResult sres;
    step_result_init(&sres);
    StepDiag diag;
    step_diag_init(&diag);

    /* Condition 1: power-on reset states covered by a phase-0 member with h >= T. */
    uint32_t prem_nmi = 0;
    if (!abs_run_reset(&rom, hdr.ram_fill, &cfg, &sres, &diag, &prem_nmi)) {
        fprintf(stderr, "CERT_REJECT: condition 1 reset failed (gave_up=%d:%s unsafe=%d:%s @ $%04X)\n",
                sres.gave_up, giveup_reason_name(sres.giveup_reason),
                sres.has_unsafe, unsafe_reason_name(sres.unsafe_reason),
                sres.has_unsafe ? sres.unsafe_pc : sres.giveup_pc);
        step_result_free(&sres);
        free(recs);
        return 1;
    }
    if (sres.may_hit_goal_mid_step && hdr.bound_T > 0u) {
        fprintf(stderr, "CERT_REJECT: condition 1/3 violated (goal may hold during reset, T=%u > 0)\n",
                hdr.bound_T);
        step_result_free(&sres);
        free(recs);
        return 1;
    }
    for (uint32_t e = 0; e < sres.n_exits; e++) {
        /* Check declared init_index first, then any member with phase 0 and h >= T. */
        bool ok = (recs[hdr.init_index].phase == 0u &&
                   recs[hdr.init_index].h >= hdr.bound_T &&
                   state_subset(&sres.exits[e], &recs[hdr.init_index].state));
        if (!ok) {
            ok = find_covering_member(recs, hdr.n_members, &sres.exits[e], 0u, hdr.bound_T);
        }
        if (!ok) {
            fprintf(stderr, "CERT_REJECT: condition 1 violated (post-reset exit %u not covered with h >= %u)\n",
                    e, hdr.bound_T);
            step_result_free(&sres);
            free(recs);
            return 1;
        }
    }

    /* Condition 2, Condition 3b, and R1 safety for every member with h > 0. */
    uint64_t checked_steps = 0;
    uint64_t checked_exits = 0;
    for (uint32_t i = 0; i < hdr.n_members; i++) {
        if (recs[i].h == 0u) continue;
        if (recs[i].state.is_top) {
            fprintf(stderr, "CERT_REJECT: Top member %u has h=%u > 0\n", i, recs[i].h);
            step_result_free(&sres);
            free(recs);
            return 1;
        }
        InputCube cubes[3];
        int n_cubes = get_input_cubes(hdr.clock_mode, recs[i].phase, cubes);
        for (int ci = 0; ci < n_cubes; ci++) {
            /*
             * Independently step with keep = NULL (do not trust generator's forget set):
             * every raw successor must still be covered by a certificate member!
             */
            abs_step_nmi(&rom, &recs[i].state, cubes[ci].pad0, cubes[ci].pad1,
                         NULL, &cfg, &sres, &diag);
            checked_steps++;
            if (sres.has_unsafe) {
                fprintf(stderr, "CERT_REJECT: R1 unsafe state from member %u (h=%u): %s (%s) @ $%04X op=$%02X\n",
                        i, recs[i].h, unsafe_reason_name(sres.unsafe_reason),
                        side_cond_name(sres.side_cond_err), sres.unsafe_pc, sres.unsafe_opcode);
                step_result_free(&sres);
                free(recs);
                return 1;
            }
            if (sres.gave_up) {
                fprintf(stderr, "CERT_REJECT: give-up from member %u (h=%u): %s @ $%04X op=$%02X\n",
                        i, recs[i].h, giveup_reason_name(sres.giveup_reason),
                        sres.giveup_pc, sres.giveup_opcode);
                step_result_free(&sres);
                free(recs);
                return 1;
            }
            if (sres.may_hit_goal_mid_step && recs[i].h > cubes[ci].cost) {
                fprintf(stderr, "CERT_REJECT: condition 3 violated at member %u (goal reachable mid-step, h=%u > c=%u)\n",
                        i, recs[i].h, cubes[ci].cost);
                step_result_free(&sres);
                free(recs);
                return 1;
            }
            uint32_t need_h = (recs[i].h > cubes[ci].cost) ? (recs[i].h - cubes[ci].cost) : 0u;
            for (uint32_t e = 0; e < sres.n_exits; e++) {
                checked_exits++;
                if (!find_covering_member(recs, hdr.n_members, &sres.exits[e],
                                          cubes[ci].next_phase, need_h)) {
                    fprintf(stderr, "CERT_REJECT: condition 2 violated at member %u (h=%u, phase=%u, cube=%d, exit=%u/%u): no member covers successor with h >= %u\n",
                            i, recs[i].h, recs[i].phase, ci, e, sres.n_exits, need_h);
                    step_result_free(&sres);
                    free(recs);
                    return 1;
                }
            }
        }
    }

    double secs = wall_s() - t0;
    printf("CERT_OK bound=%u members=%u checked_steps=%llu checked_exits=%llu unsafes=%llu giveups=%llu time=%.3fs\n",
           hdr.bound_T, hdr.n_members,
           (unsigned long long)checked_steps, (unsigned long long)checked_exits,
           (unsigned long long)diag.total_unsafes, (unsigned long long)diag.total_giveups,
           secs);

    step_result_free(&sres);
    free(recs);
    return 0;
}
