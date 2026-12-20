/*
 * Standalone sound certificate checker for VSA invariants of NROM images
 * under machine L (docs/optimality.md).
 *
 * Shares NO fixpoint, worklist, call-string, or partitioning code with vsa.c.
 * Re-validates every node and transition in one linear pass of abstract
 * transfer functions and inclusion checks (abs_subset), and can also test
 * concrete RAM snapshots / traces against the certified idle-loop invariant I.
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

typedef struct {
    uint16_t pc;
    uint8_t  is_idle;
    uint8_t  flags;
    AbsState state;
} CertNode;

static inline bool diag_has_error(const StepDiag *d) {
    return d->illegal_op || d->out_of_rom || d->side_cond_fail ||
           d->stack_corrupt || d->unbounded_write || d->unbounded_rts ||
           d->indirect_jmp;
}

/* Callback context for straight-line replay */
typedef struct {
    bool     got_one;
    bool     got_multi;
    uint16_t next_pc;
} SingleCtx;

static void single_cb(uint16_t next_pc, const AbsState *st, void *vctx) {
    SingleCtx *sc = (SingleCtx *)vctx;
    (void)st;
    if (sc->got_one) sc->got_multi = true;
    sc->got_one = true;
    sc->next_pc = next_pc;
}

/* Callback context for terminal transition inclusion check */
typedef struct {
    const CertNode *nodes;
    uint32_t        n_nodes;
    uint16_t        idle_pc;
    uint16_t        from_pc;
    OpKind          op;
    bool            is_je;
    bool            is_yield;
    uint8_t         n_splits;
    uint16_t        split_addrs[CERT_MAX_SPLITS];
    uint16_t        n_targets;
    uint32_t        target_ids[CERT_MAX_TARGETS];
    bool            ok;
    char            err[256];
    uint64_t        inclusions_checked;
} VerifyCtx;

static bool check_covered_by_targets(VerifyCtx *vc, uint16_t next_pc,
                                     const AbsState *st, bool expect_idle) {
    vc->inclusions_checked++;
    for (uint16_t i = 0; i < vc->n_targets; i++) {
        uint32_t tid = vc->target_ids[i];
        if (tid >= vc->n_nodes) continue;
        const CertNode *tn = &vc->nodes[tid];
        if (tn->pc == next_pc && tn->is_idle == (expect_idle ? 1u : 0u)) {
            if (abs_subset(st, &tn->state)) return true;
        }
    }
    return false;
}

static void split_and_verify_rec(VerifyCtx *vc, uint16_t next_pc,
                                 AbsState *st, int idx, bool expect_idle) {
    if (!vc->ok) return;
    if (idx == (int)vc->n_splits) {
        if (!check_covered_by_targets(vc, next_pc, st, expect_idle)) {
            vc->ok = false;
            snprintf(vc->err, sizeof(vc->err),
                     "post-state at pc=$%04X (idle=%d) not covered by any declared target",
                     next_pc, expect_idle ? 1 : 0);
        }
        return;
    }
    uint16_t addr = vc->split_addrs[idx] & 0x07FFu;
    Val saved = st->ram[addr];
    int cnt = val_count(saved);
    if (cnt == 0) return;
    if (cnt > 32) {
        /* Unsplit (sound: larger set must still be covered) */
        split_and_verify_rec(vc, next_pc, st, idx + 1, expect_idle);
        return;
    }
    for (int w = 0; w < 4 && vc->ok; w++) {
        uint64_t m = saved.w[w];
        while (m && vc->ok) {
            int b = __builtin_ctzll(m); m &= m - 1;
            uint8_t val = (uint8_t)((w << 6) | b);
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
                split_and_verify_rec(vc, next_pc, st, idx + 1, expect_idle);
            }
            for (int r = 0; r < 3; r++) {
                if (ref_r[r]) *abs_reg_ptr(st, r) = saved_r[r];
            }
        }
    }
    st->ram[addr] = saved;
}

static void term_verify_cb(uint16_t next_pc, const AbsState *next_st, void *vctx) {
    VerifyCtx *vc = (VerifyCtx *)vctx;
    if (!vc->ok) return;
    if (abs_is_bot(next_st)) return;
    if (next_pc < 0x8000u) {
        vc->ok = false;
        snprintf(vc->err, sizeof(vc->err), "successor pc=$%04X outside ROM", next_pc);
        return;
    }

    AbsState tmp = *next_st;
    bool expect_idle = false;

    if (!vc->is_yield && !vc->is_je && vc->op == OP_JMP &&
        next_pc == vc->from_pc && next_pc == vc->idle_pc &&
        tmp.in_reset && tmp.nmi_en == 2) {
        tmp.in_reset = 0;
        prov_clear(&tmp.prov);
        expect_idle = true;
    } else if (!vc->is_yield && !vc->is_je && vc->op == OP_RTI &&
               next_pc == vc->idle_pc) {
        tmp.in_reset = 0;
        prov_clear(&tmp.prov);
        expect_idle = true;
    }

    split_and_verify_rec(vc, next_pc, &tmp, 0, expect_idle);
}

static bool ram_in_invariant(const CertNode *nodes, uint32_t n_nodes,
                             const uint8_t ram[2048]) {
    for (uint32_t i = 0; i < n_nodes; i++) {
        if (!nodes[i].is_idle) continue;
        bool match = true;
        for (int a = 0; a < 2048; a++) {
            if (!val_has(nodes[i].state.ram[a], ram[a])) {
                match = false;
                break;
            }
        }
        if (match) return true;
    }
    return false;
}

int main(int argc, char **argv) {
    if (argc < 3) {
        fprintf(stderr,
            "Usage: %s ROM.nes CERT.bin [--check-ramtrace TRACE.bin [--skip-reset N]]\n",
            argv[0]);
        return 2;
    }
    const char *rom_path = argv[1];
    const char *cert_path = argv[2];
    const char *trace_path = NULL;
    int skip_reset = 3;
    for (int i = 3; i < argc; i++) {
        if (strcmp(argv[i], "--check-ramtrace") == 0 && i + 1 < argc) trace_path = argv[++i];
        else if (strcmp(argv[i], "--skip-reset") == 0 && i + 1 < argc) skip_reset = atoi(argv[++i]);
    }

    NromRom rom;
    char err[256];
    if (!nrom_load(rom_path, &rom, err, sizeof(err))) {
        fprintf(stderr, "CERT_FAIL: ROM load error: %s\n", err);
        return 1;
    }

    struct timespec t0, t1;
    clock_gettime(CLOCK_MONOTONIC, &t0);

    FILE *f = fopen(cert_path, "rb");
    if (!f) {
        fprintf(stderr, "CERT_FAIL: cannot open certificate %s\n", cert_path);
        return 1;
    }

    uint8_t magic[CERT_MAGIC_LEN];
    if (fread(magic, 1, CERT_MAGIC_LEN, f) != CERT_MAGIC_LEN ||
        memcmp(magic, CERT_MAGIC, CERT_MAGIC_LEN) != 0) {
        fprintf(stderr, "CERT_FAIL: bad magic\n");
        fclose(f);
        return 1;
    }

    CertHeader hdr;
    memset(&hdr, 0, sizeof(hdr));
    if (!cert_r_u64(f, &hdr.rom_hash) ||
        !cert_r_u16(f, &hdr.idle_pc) ||
        !cert_r_u8(f, &hdr.init_kind) ||
        !cert_r_u8(f, &hdr.n_scope) || hdr.n_scope > CERT_MAX_SCOPE ||
        !cert_r_u32(f, &hdr.n_nodes) ||
        !cert_r_u32(f, &hdr.init_node_id) ||
        !cert_r_u32(f, &hdr.n_idle_edges) ||
        !cert_r_u32(f, &hdr.n_body_edges)) {
        fprintf(stderr, "CERT_FAIL: truncated header\n");
        fclose(f);
        return 1;
    }
    for (int s = 0; s < hdr.n_scope; s++) {
        if (!cert_r_u16(f, &hdr.scope[s].addr) ||
            !cert_r_u8(f, &hdr.scope[s].val) ||
            !cert_r_u8(f, &hdr.scope[s].is_neq)) {
            fprintf(stderr, "CERT_FAIL: truncated scope clause %d\n", s);
            fclose(f);
            return 1;
        }
    }

    if (hdr.rom_hash != cert_rom_hash(&rom)) {
        fprintf(stderr, "CERT_FAIL: ROM hash mismatch\n");
        fclose(f);
        return 1;
    }
    if (hdr.n_nodes == 0 || hdr.init_node_id >= hdr.n_nodes ||
        hdr.idle_pc < 0x8000u) {
        fprintf(stderr, "CERT_FAIL: invalid header counts/addresses\n");
        fclose(f);
        return 1;
    }

    uint8_t init_ram[2048];
    if (hdr.init_kind == CERT_INIT_IDLE_RAM) {
        if (fread(init_ram, 1, 2048, f) != 2048) {
            fprintf(stderr, "CERT_FAIL: truncated init_ram\n");
            fclose(f);
            return 1;
        }
    } else if (hdr.init_kind != CERT_INIT_POWER_ON) {
        fprintf(stderr, "CERT_FAIL: unknown init_kind %u\n", hdr.init_kind);
        fclose(f);
        return 1;
    }

    CertNode *nodes = (CertNode *)calloc(hdr.n_nodes, sizeof(CertNode));
    bool *checked = (bool *)calloc(hdr.n_nodes, sizeof(bool));
    if (!nodes || !checked) {
        fprintf(stderr, "CERT_FAIL: out of memory\n");
        free(nodes); free(checked); fclose(f);
        return 1;
    }

    uint32_t idle_node_count = 0;
    for (uint32_t i = 0; i < hdr.n_nodes; i++) {
        if (!cert_r_u16(f, &nodes[i].pc) ||
            !cert_r_u8(f, &nodes[i].is_idle) ||
            !cert_r_u8(f, &nodes[i].flags) ||
            !cert_read_state(f, &nodes[i].state)) {
            fprintf(stderr, "CERT_FAIL: truncated/corrupt node %u\n", i);
            free(nodes); free(checked); fclose(f);
            return 1;
        }
        if (nodes[i].pc < 0x8000u) {
            fprintf(stderr, "CERT_FAIL: node %u has pc=$%04X outside ROM\n", i, nodes[i].pc);
            free(nodes); free(checked); fclose(f);
            return 1;
        }
        if (nodes[i].is_idle) idle_node_count++;
    }

    /* 1. Verify initial state inclusion */
    AbsState init_st;
    abs_init_power_on(&init_st);
    if (hdr.init_kind == CERT_INIT_POWER_ON) {
        const CertNode *rn = &nodes[hdr.init_node_id];
        if (rn->pc != rom.reset_vec || rn->is_idle || !abs_subset(&init_st, &rn->state)) {
            fprintf(stderr, "CERT_FAIL: power-on state not covered by init_node %u (pc=$%04X expected $%04X)\n",
                    hdr.init_node_id, rn->pc, rom.reset_vec);
            free(nodes); free(checked); fclose(f);
            return 1;
        }
    } else {
        init_st.in_reset = 0;
        init_st.nmi_en = 2;
        init_st.nmi_disabled = 1;
        init_st.vbl_cleared = 1;
        init_st.a = val_top();
        init_st.x = val_top();
        init_st.y = val_top();
        init_st.s = val_const(0xFFu);
        init_st.p_can0 = (uint8_t)(0xFFu & ~FLAG_U);
        init_st.p_can1 = (uint8_t)(0xFFu & ~FLAG_B);
        for (int a = 0; a < 2048; a++) init_st.ram[a] = val_const(init_ram[a]);
        const CertNode *in = &nodes[hdr.init_node_id];
        if (in->pc != hdr.idle_pc || !in->is_idle || !abs_subset(&init_st, &in->state)) {
            fprintf(stderr, "CERT_FAIL: seed idle RAM not covered by init_node %u\n", hdr.init_node_id);
            free(nodes); free(checked); fclose(f);
            return 1;
        }
    }

    /* 2. Verify all idle-loop NMI entry edges */
    for (uint32_t e = 0; e < hdr.n_idle_edges; e++) {
        uint32_t idle_id, nmi_tgt;
        if (!cert_r_u32(f, &idle_id) || !cert_r_u32(f, &nmi_tgt)) {
            fprintf(stderr, "CERT_FAIL: truncated idle edge %u\n", e);
            free(nodes); free(checked); fclose(f);
            return 1;
        }
        if (idle_id >= hdr.n_nodes || nmi_tgt >= hdr.n_nodes) {
            fprintf(stderr, "CERT_FAIL: idle edge %u out-of-range node id\n", e);
            free(nodes); free(checked); fclose(f);
            return 1;
        }
        const CertNode *src = &nodes[idle_id];
        const CertNode *dst = &nodes[nmi_tgt];
        if (!src->is_idle || src->pc != hdr.idle_pc || src->state.in_reset != 0 || src->state.nmi_en != 2) {
            fprintf(stderr, "CERT_FAIL: invalid idle node %u (pc=$%04X idle=%u rst=%u nmi=%u)\n",
                    idle_id, src->pc, src->is_idle, src->state.in_reset, src->state.nmi_en);
            free(nodes); free(checked); fclose(f);
            return 1;
        }
        AbsState nmi_st;
        StepDiag d;
        memset(&d, 0, sizeof(d));
        abs_nmi_entry(&src->state, hdr.idle_pc, &nmi_st, &d);
        if (diag_has_error(&d)) {
            fprintf(stderr, "CERT_FAIL: NMI entry error at idle node %u\n", idle_id);
            free(nodes); free(checked); fclose(f);
            return 1;
        }
        if (dst->is_idle || dst->pc != rom.nmi_vec || !abs_subset(&nmi_st, &dst->state)) {
            fprintf(stderr, "CERT_FAIL: NMI entry from idle node %u not covered by node %u\n",
                    idle_id, nmi_tgt);
            free(nodes); free(checked); fclose(f);
            return 1;
        }
        checked[idle_id] = true;
    }

    /* 3. Verify all body node transitions in one linear pass */
    uint64_t total_steps = 0;
    uint64_t total_inclusions = 0;
    for (uint32_t e = 0; e < hdr.n_body_edges; e++) {
        uint32_t src_id;
        uint16_t straight_steps;
        uint8_t  term_kind;
        uint8_t  n_splits;
        uint16_t split_addrs[CERT_MAX_SPLITS];
        uint16_t n_targets;
        uint32_t target_ids[CERT_MAX_TARGETS];

        if (!cert_r_u32(f, &src_id) ||
            !cert_r_u16(f, &straight_steps) ||
            !cert_r_u8(f, &term_kind) ||
            !cert_r_u8(f, &n_splits) || n_splits > CERT_MAX_SPLITS) {
            fprintf(stderr, "CERT_FAIL: truncated/invalid body edge %u\n", e);
            free(nodes); free(checked); fclose(f);
            return 1;
        }
        for (uint8_t k = 0; k < n_splits; k++) {
            if (!cert_r_u16(f, &split_addrs[k])) {
                fprintf(stderr, "CERT_FAIL: truncated split_addrs in edge %u\n", e);
                free(nodes); free(checked); fclose(f);
                return 1;
            }
        }
        if (!cert_r_u16(f, &n_targets) || n_targets > CERT_MAX_TARGETS) {
            fprintf(stderr, "CERT_FAIL: invalid n_targets in edge %u\n", e);
            free(nodes); free(checked); fclose(f);
            return 1;
        }
        for (uint16_t k = 0; k < n_targets; k++) {
            if (!cert_r_u32(f, &target_ids[k])) {
                fprintf(stderr, "CERT_FAIL: truncated target_ids in edge %u\n", e);
                free(nodes); free(checked); fclose(f);
                return 1;
            }
        }
        if (src_id >= hdr.n_nodes || nodes[src_id].is_idle) {
            fprintf(stderr, "CERT_FAIL: invalid body src_id %u\n", src_id);
            free(nodes); free(checked); fclose(f);
            return 1;
        }

        AbsState cur = nodes[src_id].state;
        uint16_t pc = nodes[src_id].pc;
        bool early_bot = false;

        for (uint16_t s = 0; s < straight_steps; s++) {
            if (pc < 0x8000u) {
                fprintf(stderr, "CERT_FAIL: node %u step %u pc=$%04X outside ROM\n", src_id, s, pc);
                free(nodes); free(checked); fclose(f);
                return 1;
            }
            uint8_t opcode = nrom_read(&rom, pc);
            InstrInfo inf = CPU6502_TABLE[opcode];
            total_steps++;
            if (inf.op == OP_ILL) {
                fprintf(stderr, "CERT_FAIL: node %u illegal opcode $%02X at $%04X\n", src_id, opcode, pc);
                free(nodes); free(checked); fclose(f);
                return 1;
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
                if (can_take == can_fall) {
                    fprintf(stderr, "CERT_FAIL: node %u step %u non-deterministic branch at $%04X\n", src_id, s, pc);
                    free(nodes); free(checked); fclose(f);
                    return 1;
                }
                uint8_t rel = nrom_read(&rom, (uint16_t)(pc + 1u));
                uint16_t fall_pc = (uint16_t)(pc + 2u);
                uint16_t next_pc = can_take ? (uint16_t)(fall_pc + (int8_t)rel) : fall_pc;
                if (!abs_refine_branch(&cur, &rom, inf.op, can_take)) {
                    early_bot = true;
                    break;
                }
                pc = next_pc;
                continue;
            }
            if (inf.op == OP_JMP || inf.op == OP_JSR || inf.op == OP_RTS ||
                inf.op == OP_RTI || inf.op == OP_BRK) {
                fprintf(stderr, "CERT_FAIL: node %u step %u unexpected control-flow at $%04X\n", src_id, s, pc);
                free(nodes); free(checked); fclose(f);
                return 1;
            }
            SingleCtx sc = { false, false, 0 };
            StepDiag d;
            abs_step_instr(&cur, &rom, pc, single_cb, &sc, &d);
            if (diag_has_error(&d)) {
                fprintf(stderr, "CERT_FAIL: node %u step %u diagnostic error at $%04X (ill=%d rom=%d sc=%d stk=%d wr=%d rts=%d)\n",
                        src_id, s, pc, d.illegal_op, d.out_of_rom, d.side_cond_fail,
                        d.stack_corrupt, d.unbounded_write, d.unbounded_rts);
                free(nodes); free(checked); fclose(f);
                return 1;
            }
            if (!sc.got_one || sc.got_multi) {
                if (!sc.got_one) { early_bot = true; break; }
                fprintf(stderr, "CERT_FAIL: node %u step %u multi-target straight step at $%04X\n", src_id, s, pc);
                free(nodes); free(checked); fclose(f);
                return 1;
            }
            pc = sc.next_pc;
        }

        if (!early_bot) {
            VerifyCtx vc;
            vc.nodes = nodes;
            vc.n_nodes = hdr.n_nodes;
            vc.idle_pc = hdr.idle_pc;
            vc.from_pc = pc;
            vc.op = OP_NOP;
            vc.is_je = (term_kind == CERT_TERM_JUMP_ENGINE);
            vc.is_yield = (term_kind == CERT_TERM_YIELD);
            vc.n_splits = n_splits;
            memcpy(vc.split_addrs, split_addrs, n_splits * sizeof(uint16_t));
            vc.n_targets = n_targets;
            memcpy(vc.target_ids, target_ids, n_targets * sizeof(uint32_t));
            vc.ok = true;
            vc.err[0] = '\0';
            vc.inclusions_checked = 0;

            if (term_kind == CERT_TERM_YIELD) {
                term_verify_cb(pc, &cur, &vc);
            } else if (term_kind == CERT_TERM_JUMP_ENGINE) {
                if (pc < 0x8000u || nrom_read(&rom, pc) != 0x20u) {
                    fprintf(stderr, "CERT_FAIL: node %u claimed JumpEngine at $%04X is not JSR\n", src_id, pc);
                    free(nodes); free(checked); fclose(f);
                    return 1;
                }
                uint16_t tgt = (uint16_t)(nrom_read(&rom, (uint16_t)(pc + 1u)) |
                                          ((uint16_t)nrom_read(&rom, (uint16_t)(pc + 2u)) << 8));
                JumpEngineInfo je;
                if (tgt < 0x8000u || !nrom_is_jump_engine(&rom, tgt, &je)) {
                    fprintf(stderr, "CERT_FAIL: node %u JSR $%04X at $%04X is not a valid JumpEngine\n",
                            src_id, tgt, pc);
                    free(nodes); free(checked); fclose(f);
                    return 1;
                }
                vc.op = OP_JSR;
                StepDiag d;
                total_steps++;
                abs_step_jump_engine(&cur, &rom, pc, &je, term_verify_cb, &vc, &d);
                if (diag_has_error(&d)) {
                    fprintf(stderr, "CERT_FAIL: node %u JumpEngine error at $%04X\n", src_id, pc);
                    free(nodes); free(checked); fclose(f);
                    return 1;
                }
            } else if (term_kind == CERT_TERM_INSTR) {
                if (pc < 0x8000u) {
                    fprintf(stderr, "CERT_FAIL: node %u terminal pc=$%04X outside ROM\n", src_id, pc);
                    free(nodes); free(checked); fclose(f);
                    return 1;
                }
                uint8_t opcode = nrom_read(&rom, pc);
                InstrInfo inf = CPU6502_TABLE[opcode];
                vc.op = inf.op;
                StepDiag d;
                total_steps++;
                abs_step_instr(&cur, &rom, pc, term_verify_cb, &vc, &d);
                if (diag_has_error(&d)) {
                    fprintf(stderr, "CERT_FAIL: node %u terminal diagnostic error at $%04X (ill=%d rom=%d sc=%d stk=%d wr=%d rts=%d)\n",
                            src_id, pc, d.illegal_op, d.out_of_rom, d.side_cond_fail,
                            d.stack_corrupt, d.unbounded_write, d.unbounded_rts);
                    free(nodes); free(checked); fclose(f);
                    return 1;
                }
            } else {
                fprintf(stderr, "CERT_FAIL: node %u unknown term_kind %u\n", src_id, term_kind);
                free(nodes); free(checked); fclose(f);
                return 1;
            }

            if (!vc.ok) {
                fprintf(stderr, "CERT_FAIL: node %u (pc=$%04X -> $%04X): %s\n",
                        src_id, nodes[src_id].pc, pc, vc.err);
                free(nodes); free(checked); fclose(f);
                return 1;
            }
            total_inclusions += vc.inclusions_checked;
        }
        checked[src_id] = true;
    }
    fclose(f);

    /* 4. Completeness: every node must have been verified (or be a certified scope-exit idle node) */
    uint32_t exit_idle_count = 0;
    for (uint32_t i = 0; i < hdr.n_nodes; i++) {
        if (!checked[i]) {
            if (nodes[i].is_idle && hdr.n_scope > 0 &&
                cert_state_exits_scope(&nodes[i].state, hdr.n_scope, hdr.scope)) {
                exit_idle_count++;
                continue;
            }
            fprintf(stderr, "CERT_FAIL: node %u (pc=$%04X is_idle=%u) has no transition record\n",
                    i, nodes[i].pc, nodes[i].is_idle);
            free(nodes); free(checked);
            return 1;
        }
    }

    clock_gettime(CLOCK_MONOTONIC, &t1);
    double elapsed_ms = ((double)(t1.tv_sec - t0.tv_sec) * 1e3) +
                        ((double)(t1.tv_nsec - t0.tv_nsec) * 1e-6);

    /* Compute joined RAM bounds across certified in-scope idle partitions */
    AbsState joined;
    abs_init_bot(&joined);
    for (uint32_t i = 0; i < hdr.n_nodes; i++) {
        if (nodes[i].is_idle && checked[i]) abs_join(&joined, &nodes[i].state);
    }
    int c_const = 0, c_bounded = 0, c_top = 0;
    for (int a = 0; a < 2048; a++) {
        int n = val_count(joined.ram[a]);
        if (n == 1) c_const++;
        else if (n < 256) c_bounded++;
        else c_top++;
    }

    printf("CERT_OK: nodes=%u idle_parts=%u (in_scope=%u exits=%u) steps=%llu inclusions=%llu bounded=%d/2048 (const=%d bounded=%d top=%d) elapsed_ms=%.2f\n",
           hdr.n_nodes, idle_node_count, hdr.n_idle_edges, exit_idle_count,
           (unsigned long long)total_steps, (unsigned long long)total_inclusions,
           c_const + c_bounded, c_const, c_bounded, c_top, elapsed_ms);

    if (trace_path) {
        FILE *tf = fopen(trace_path, "rb");
        if (!tf) {
            fprintf(stderr, "TRACE_FAIL: cannot open %s\n", trace_path);
            free(nodes); free(checked);
            return 1;
        }
        fseek(tf, 0, SEEK_END);
        long sz = ftell(tf);
        fseek(tf, 0, SEEK_SET);
        size_t n_frames = (size_t)sz / 2048u;
        uint8_t buf[2048];
        size_t inside = 0, outside = 0;
        for (size_t fr = 0; fr < n_frames; fr++) {
            if (fread(buf, 1, 2048, tf) != 2048) break;
            if ((int)fr < skip_reset) continue;
            if (hdr.n_scope > 0) {
                bool in_sc = true;
                for (int s = 0; s < hdr.n_scope; s++) {
                    uint8_t b = buf[hdr.scope[s].addr & 0x07FFu];
                    if (hdr.scope[s].is_neq ? (b == hdr.scope[s].val) : (b != hdr.scope[s].val)) {
                        in_sc = false; break;
                    }
                }
                if (!in_sc) continue;
            }
            if (ram_in_invariant(nodes, hdr.n_nodes, buf)) inside++;
            else outside++;
        }
        fclose(tf);
        printf("TRACE_CHECK: checked=%zu inside=%zu outside=%zu\n",
               inside + outside, inside, outside);
        if (outside > 0) {
            free(nodes); free(checked);
            return 1;
        }
    }

    free(nodes);
    free(checked);
    return 0;
}
