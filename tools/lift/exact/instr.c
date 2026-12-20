/*
 * instr.c — Instrumented lifted interpreter for Section 4 (live-in, dynamic taint, closure R).
 *
 * Dynamic taint propagation rules (conservative, game-agnostic):
 * - At step start, RAM[i] has taint {i}; CPU registers, flags, and controller inputs have empty taint.
 * - Data ops propagate the union of input operand taints + address-index/pointer taint + ctrl_t.
 * - Indexed/indirect addressing (zp,X / zp,Y / abs,X / abs,Y / (zp,X) / (zp),Y) taints both
 *   loads and stores with the index register and indirect pointer byte taints.
 * - Conditional branches on a tainted flag push a control-dependence frame onto a stack:
 *     * If static intra-procedural IPDOM `r` exists (computed via post-dominators over the
 *       reachable subgraph from the branch, treating RTS/RTI/BRK/JMP(ind)/non-normal JSR as EXIT),
 *       the frame stays active until execution reaches `r` at the same stack pointer `S`.
 *     * Otherwise (or when `conservative_no_ipdom` is set), the frame stays active until `RTS`
 *       returns above the branch's stack pointer (`S > saved_sp`), or until `RTI`.
 * - Indirect jumps `JMP (ind)` and stack-computed `RTS` targets push a return-scoped control frame
 *   tainted by the target address bytes.
 * - Every write to any register, flag, or RAM byte unions the active `ctrl_t` into its taint.
 */

#include "instr.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* ---------- Static 6502 official instruction lengths (0 = unofficial) ---------- */

static const uint8_t OP_LEN[256] = {
    /* 00 */ 2, 2, 0, 0, 0, 2, 2, 0, 1, 2, 1, 0, 0, 3, 3, 0,
    /* 10 */ 2, 2, 0, 0, 0, 2, 2, 0, 1, 3, 0, 0, 0, 3, 3, 0,
    /* 20 */ 3, 2, 0, 0, 2, 2, 2, 0, 1, 2, 1, 0, 3, 3, 3, 0,
    /* 30 */ 2, 2, 0, 0, 0, 2, 2, 0, 1, 3, 0, 0, 0, 3, 3, 0,
    /* 40 */ 1, 2, 0, 0, 0, 2, 2, 0, 1, 2, 1, 0, 3, 3, 3, 0,
    /* 50 */ 2, 2, 0, 0, 0, 2, 2, 0, 1, 3, 0, 0, 0, 3, 3, 0,
    /* 60 */ 1, 2, 0, 0, 0, 2, 2, 0, 1, 2, 1, 0, 3, 3, 3, 0,
    /* 70 */ 2, 2, 0, 0, 0, 2, 2, 0, 1, 3, 0, 0, 0, 3, 3, 0,
    /* 80 */ 0, 2, 0, 0, 2, 2, 2, 0, 1, 0, 1, 0, 3, 3, 3, 0,
    /* 90 */ 2, 2, 0, 0, 2, 2, 2, 0, 1, 3, 1, 0, 0, 3, 0, 0,
    /* A0 */ 2, 2, 2, 0, 2, 2, 2, 0, 1, 2, 1, 0, 3, 3, 3, 0,
    /* B0 */ 2, 2, 0, 0, 2, 2, 2, 0, 1, 3, 1, 0, 3, 3, 3, 0,
    /* C0 */ 2, 2, 0, 0, 2, 2, 2, 0, 1, 2, 1, 0, 3, 3, 3, 0,
    /* D0 */ 2, 2, 0, 0, 0, 2, 2, 0, 1, 3, 0, 0, 0, 3, 3, 0,
    /* E0 */ 2, 2, 0, 0, 2, 2, 2, 0, 1, 2, 1, 0, 3, 3, 3, 0,
    /* F0 */ 2, 2, 0, 0, 0, 2, 2, 0, 1, 3, 0, 0, 0, 3, 3, 0,
};

static inline int is_cond_branch(uint8_t op) {
    return (op & 0x1Fu) == 0x10u;
}

/* Check conservatively whether a JSR target is a normal returning subroutine
 * (does not contain JMP(ind), RTI, BRK, TXS, or stack-trampoline manipulation). */
static uint8_t check_normal_sub(const LiftRom *rom, uint16_t entry) {
    if (entry < 0x8000u) return 0;
    uint16_t queue[512];
    uint8_t visited[LIFT_PRG_SIZE];
    memset(visited, 0, sizeof(visited));
    int qh = 0, qt = 0;
    queue[qt++] = entry;
    visited[entry - 0x8000u] = 1;
    int saw_rts = 0;

    while (qh < qt) {
        uint16_t pc = queue[qh++];
        if (pc < 0x8000u) return 0;
        uint8_t op = rom->prg[pc - 0x8000u];
        uint8_t len = OP_LEN[op];
        if (len == 0) return 0;
        if (op == 0x6Cu || op == 0x40u || op == 0x00u || op == 0x9Au) {
            /* JMP(ind), RTI, BRK, TXS: not a normal returning subroutine */
            return 0;
        }
        if (op == 0x60u) {
            saw_rts = 1;
            continue;
        }
        if (op == 0x4Cu) {
            uint16_t t = (uint16_t)(rom->prg[(pc + 1u) & 0x7FFFu] |
                                    ((uint16_t)rom->prg[(pc + 2u) & 0x7FFFu] << 8));
            if (t < 0x8000u) return 0;
            if (!visited[t - 0x8000u]) {
                if (qt >= 512) return 0;
                visited[t - 0x8000u] = 1;
                queue[qt++] = t;
            }
            continue;
        }
        uint16_t next = (uint16_t)(pc + len);
        if (next >= 0x8000u && !visited[next - 0x8000u]) {
            if (qt >= 512) return 0;
            visited[next - 0x8000u] = 1;
            queue[qt++] = next;
        }
        if (is_cond_branch(op)) {
            int8_t rel = (int8_t)rom->prg[(pc + 1u) & 0x7FFFu];
            uint16_t targ = (uint16_t)(next + (int16_t)rel);
            if (targ < 0x8000u) return 0;
            if (!visited[targ - 0x8000u]) {
                if (qt >= 512) return 0;
                visited[targ - 0x8000u] = 1;
                queue[qt++] = targ;
            }
        }
    }
    return saw_rts ? 1u : 0u;
}

#define IPDOM_MAX_NODES 512
#define IPDOM_WORDS 9 /* 9 * 64 = 576 >= 513 */

static uint16_t compute_branch_ipdom(const LiftRom *rom, const RomCfg *rcfg, uint16_t b_pc) {
    /* Collect intra-procedural reachable nodes from b_pc. Node 0 = b_pc, node N = EXIT. */
    uint16_t nodes[IPDOM_MAX_NODES];
    int16_t addr_to_node[LIFT_PRG_SIZE];
    memset(addr_to_node, -1, sizeof(addr_to_node));

    int succ0[IPDOM_MAX_NODES];
    int succ1[IPDOM_MAX_NODES];

    int n = 0;
    nodes[n] = b_pc;
    addr_to_node[b_pc - 0x8000u] = 0;
    n++;

    int qh = 0;
    while (qh < n) {
        uint16_t pc = nodes[qh];
        uint8_t op = rom->prg[pc - 0x8000u];
        uint8_t len = OP_LEN[op];
        int s0 = -1, s1 = -1; /* -2 means EXIT */

        if (len == 0 || op == 0x60u || op == 0x40u || op == 0x00u || op == 0x6Cu) {
            s0 = -2;
        } else if (op == 0x4Cu) {
            uint16_t t = (uint16_t)(rom->prg[(pc + 1u) & 0x7FFFu] |
                                    ((uint16_t)rom->prg[(pc + 2u) & 0x7FFFu] << 8));
            if (t < 0x8000u) {
                s0 = -2;
            } else {
                int id = addr_to_node[t - 0x8000u];
                if (id < 0) {
                    if (n >= IPDOM_MAX_NODES) return 0; /* conservative fallback */
                    id = n;
                    nodes[n++] = t;
                    addr_to_node[t - 0x8000u] = (int16_t)id;
                }
                s0 = id;
            }
        } else if (op == 0x20u) {
            uint16_t t = (uint16_t)(rom->prg[(pc + 1u) & 0x7FFFu] |
                                    ((uint16_t)rom->prg[(pc + 2u) & 0x7FFFu] << 8));
            uint16_t next = (uint16_t)(pc + 3u);
            if (t < 0x8000u || !rcfg->is_normal_sub[t - 0x8000u] || next < 0x8000u) {
                s0 = -2;
            } else {
                int id = addr_to_node[next - 0x8000u];
                if (id < 0) {
                    if (n >= IPDOM_MAX_NODES) return 0;
                    id = n;
                    nodes[n++] = next;
                    addr_to_node[next - 0x8000u] = (int16_t)id;
                }
                s0 = id;
            }
        } else if (is_cond_branch(op)) {
            uint16_t fall = (uint16_t)(pc + 2u);
            int8_t rel = (int8_t)rom->prg[(pc + 1u) & 0x7FFFu];
            uint16_t targ = (uint16_t)(fall + (int16_t)rel);
            uint16_t ts[2] = {fall, targ};
            int ids[2] = {-2, -2};
            for (int k = 0; k < 2; k++) {
                if (ts[k] >= 0x8000u) {
                    int id = addr_to_node[ts[k] - 0x8000u];
                    if (id < 0) {
                        if (n >= IPDOM_MAX_NODES) return 0;
                        id = n;
                        nodes[n++] = ts[k];
                        addr_to_node[ts[k] - 0x8000u] = (int16_t)id;
                    }
                    ids[k] = id;
                }
            }
            s0 = ids[0];
            s1 = ids[1];
        } else {
            uint16_t next = (uint16_t)(pc + len);
            if (next < 0x8000u) {
                s0 = -2;
            } else {
                int id = addr_to_node[next - 0x8000u];
                if (id < 0) {
                    if (n >= IPDOM_MAX_NODES) return 0;
                    id = n;
                    nodes[n++] = next;
                    addr_to_node[next - 0x8000u] = (int16_t)id;
                }
                s0 = id;
            }
        }
        succ0[qh] = (s0 == -2) ? n : s0;
        succ1[qh] = (s1 == -2) ? n : s1;
        qh++;
    }

    /* Fix any -2 indices that were assigned before final n was known (use negative sentinel). */
    /* Re-map: above we used n at the time of expansion! Fix cleanly by marking EXIT as -2 during BFS. */
    /* Let's redo edge mapping cleanly with -2 -> n after BFS finishes. */
    (void)succ0;
    (void)succ1;
    return 0; /* replaced below */
}

/* Clean two-pass IPDOM computation */
static uint16_t compute_branch_ipdom_clean(const LiftRom *rom, const RomCfg *rcfg, uint16_t b_pc) {
    uint16_t nodes[IPDOM_MAX_NODES];
    int16_t addr_to_node[LIFT_PRG_SIZE];
    memset(addr_to_node, -1, sizeof(addr_to_node));
    int succ0[IPDOM_MAX_NODES];
    int succ1[IPDOM_MAX_NODES];

    int n = 0;
    nodes[n] = b_pc;
    addr_to_node[b_pc - 0x8000u] = 0;
    n++;

    int qh = 0;
    while (qh < n) {
        uint16_t pc = nodes[qh];
        uint8_t op = rom->prg[pc - 0x8000u];
        uint8_t len = OP_LEN[op];
        int s0 = -2, s1 = -1; /* -2 = EXIT, -1 = none */

        if (len == 0 || op == 0x60u || op == 0x40u || op == 0x00u || op == 0x6Cu) {
            s0 = -2;
        } else if (op == 0x4Cu) {
            uint16_t t = (uint16_t)(rom->prg[(pc + 1u) & 0x7FFFu] |
                                    ((uint16_t)rom->prg[(pc + 2u) & 0x7FFFu] << 8));
            if (t >= 0x8000u) {
                int id = addr_to_node[t - 0x8000u];
                if (id < 0) {
                    if (n >= IPDOM_MAX_NODES) return 0;
                    id = n;
                    nodes[n++] = t;
                    addr_to_node[t - 0x8000u] = (int16_t)id;
                }
                s0 = id;
            }
        } else if (op == 0x20u) {
            uint16_t t = (uint16_t)(rom->prg[(pc + 1u) & 0x7FFFu] |
                                    ((uint16_t)rom->prg[(pc + 2u) & 0x7FFFu] << 8));
            uint16_t next = (uint16_t)(pc + 3u);
            if (t >= 0x8000u && rcfg->is_normal_sub[t - 0x8000u] && next >= 0x8000u) {
                int id = addr_to_node[next - 0x8000u];
                if (id < 0) {
                    if (n >= IPDOM_MAX_NODES) return 0;
                    id = n;
                    nodes[n++] = next;
                    addr_to_node[next - 0x8000u] = (int16_t)id;
                }
                s0 = id;
            }
        } else if (is_cond_branch(op)) {
            uint16_t fall = (uint16_t)(pc + 2u);
            int8_t rel = (int8_t)rom->prg[(pc + 1u) & 0x7FFFu];
            uint16_t targ = (uint16_t)(fall + (int16_t)rel);
            uint16_t ts[2] = {fall, targ};
            int ids[2] = {-2, -2};
            for (int k = 0; k < 2; k++) {
                if (ts[k] >= 0x8000u) {
                    int id = addr_to_node[ts[k] - 0x8000u];
                    if (id < 0) {
                        if (n >= IPDOM_MAX_NODES) return 0;
                        id = n;
                        nodes[n++] = ts[k];
                        addr_to_node[ts[k] - 0x8000u] = (int16_t)id;
                    }
                    ids[k] = id;
                }
            }
            s0 = ids[0];
            s1 = ids[1];
        } else {
            uint16_t next = (uint16_t)(pc + len);
            if (next >= 0x8000u) {
                int id = addr_to_node[next - 0x8000u];
                if (id < 0) {
                    if (n >= IPDOM_MAX_NODES) return 0;
                    id = n;
                    nodes[n++] = next;
                    addr_to_node[next - 0x8000u] = (int16_t)id;
                }
                s0 = id;
            }
        }
        succ0[qh] = s0;
        succ1[qh] = s1;
        qh++;
    }

    int exit_id = n;
    for (int i = 0; i < n; i++) {
        if (succ0[i] == -2) succ0[i] = exit_id;
        if (succ1[i] == -2) succ1[i] = exit_id;
    }

    /* Iterative post-dominator computation: pdom[i] is set of nodes post-dominating i. */
    uint64_t pdom[IPDOM_MAX_NODES + 1][IPDOM_WORDS];
    int total = n + 1;
    uint64_t all_mask[IPDOM_WORDS];
    memset(all_mask, 0, sizeof(all_mask));
    for (int i = 0; i < total; i++) {
        all_mask[i >> 6] |= (1ULL << (i & 63));
    }

    for (int i = 0; i < n; i++) {
        memcpy(pdom[i], all_mask, sizeof(all_mask));
    }
    memset(pdom[exit_id], 0, sizeof(pdom[exit_id]));
    pdom[exit_id][exit_id >> 6] |= (1ULL << (exit_id & 63));

    int changed = 1;
    while (changed) {
        changed = 0;
        for (int i = n - 1; i >= 0; i--) {
            uint64_t nw[IPDOM_WORDS];
            memcpy(nw, pdom[succ0[i]], sizeof(nw));
            if (succ1[i] >= 0) {
                for (int w = 0; w < IPDOM_WORDS; w++) {
                    nw[w] &= pdom[succ1[i]][w];
                }
            }
            nw[i >> 6] |= (1ULL << (i & 63));
            if (memcmp(nw, pdom[i], sizeof(nw)) != 0) {
                memcpy(pdom[i], nw, sizeof(nw));
                changed = 1;
            }
        }
    }

    /* Strict post-dominators of node 0 (b_pc): bits in pdom[0] excluding 0. */
    /* The immediate post-dominator d is the strict post-dominator of 0 that is post-dominated by all others
     * (equivalently, |pdom[d]| == |pdom[0]| - 1). */
    int sz0 = 0;
    for (int w = 0; w < IPDOM_WORDS; w++) sz0 += __builtin_popcountll(pdom[0][w]);

    for (int d = 1; d < total; d++) {
        if (!((pdom[0][d >> 6] >> (d & 63)) & 1ULL)) continue;
        int szd = 0;
        for (int w = 0; w < IPDOM_WORDS; w++) szd += __builtin_popcountll(pdom[d][w]);
        if (szd == sz0 - 1) {
            if (d == exit_id) return 0; /* REJOIN_ON_RETURN */
            return nodes[d];
        }
    }
    return 0;
}

void instr_build_cfg(const LiftRom *rom, RomCfg *rcfg) {
    (void)compute_branch_ipdom;
    memset(rcfg, 0, sizeof(*rcfg));
    /* First scan all JSR instructions in ROM and classify their targets. */
    for (uint32_t i = 0; i + 2 < LIFT_PRG_SIZE; i++) {
        if (rom->prg[i] == 0x20u) {
            uint16_t t = (uint16_t)(rom->prg[i + 1u] | ((uint16_t)rom->prg[i + 2u] << 8));
            if (t >= 0x8000u && !rcfg->is_normal_sub[t - 0x8000u]) {
                rcfg->is_normal_sub[t - 0x8000u] = check_normal_sub(rom, t);
            }
        }
    }
    /* Compute IPDOM for every conditional branch byte in ROM lazily?
     * Actually computing it only for conditional branches in executed code is even faster,
     * so we use a sentinel 1 = not-yet-computed, 0 = REJOIN_ON_RETURN, >=0x8000 = PC. */
    for (uint32_t i = 0; i < LIFT_PRG_SIZE; i++) {
        rcfg->ipdom[i] = 1u;
    }
}

static inline uint16_t get_ipdom(const LiftRom *rom, RomCfg *rcfg, uint16_t b_pc) {
    uint16_t v = rcfg->ipdom[b_pc - 0x8000u];
    if (v == 1u) {
        v = compute_branch_ipdom_clean(rom, rcfg, b_pc);
        rcfg->ipdom[b_pc - 0x8000u] = v;
    }
    return v;
}

void instr_accum_init(InstrAccum *acc) {
    memset(acc, 0, sizeof(*acc));
}

int instr_accum_merge(InstrAccum *dst, const InstrAccum *src) {
    bs_or(&dst->live_in, &src->live_in);
    bs_or(&dst->ever_read, &src->ever_read);
    bs_or(&dst->ever_written, &src->ever_written);
    for (int i = 0; i < LIFT_RAM_SIZE; i++) {
        bs_or(&dst->dep[i], &src->dep[i]);
    }
    dst->reg_live_in_mask |= src->reg_live_in_mask;
    dst->total_steps += src->total_steps;
    dst->total_branches += src->total_branches;
    dst->tainted_branches += src->tainted_branches;
    dst->ipdom_rejoins += src->ipdom_rejoins;
    dst->return_rejoins += src->return_rejoins;
    dst->indirect_jumps += src->indirect_jumps;
    dst->ipdom_fallbacks += src->ipdom_fallbacks;
    if (src->max_ctop > dst->max_ctop) dst->max_ctop = src->max_ctop;
    return 0;
}

/* ---------- Dynamic Taint Execution Context ---------- */

#define CTRL_STACK_MAX 256

typedef struct {
    uint16_t rejoin_pc; /* $8000-$FFFF or 0 = REJOIN_ON_RETURN */
    uint8_t saved_sp;
    Bitset2048 taint;
} CtrlFrame;

typedef struct {
    const LiftRom *rom;
    RomCfg *rcfg;
    const LiftConfig *cfg;
    LiftState *st;
    InstrAccum *acc;
    uint8_t pads[2];
    int conservative_no_ipdom;

    uint64_t poll_2002_count;
    uint64_t prng;

    uint8_t ram_written[LIFT_RAM_SIZE];
    uint8_t reg_written; /* bits 0=A, 1=X, 2=Y, 3=P */

    Bitset2048 ram_t[LIFT_RAM_SIZE];
    Bitset2048 a_t;
    Bitset2048 x_t;
    Bitset2048 y_t;
    Bitset2048 s_t;
    Bitset2048 fl_t[8]; /* 0=C, 1=Z, 2=I, 3=D, 6=V, 7=N */

    CtrlFrame cstack[CTRL_STACK_MAX];
    int ctop;
    Bitset2048 ctrl_t;
} TaintCtx;

static void recompute_ctrl_t(TaintCtx *t) {
    bs_zero(&t->ctrl_t);
    for (int i = 0; i < t->ctop; i++) {
        bs_or(&t->ctrl_t, &t->cstack[i].taint);
    }
}

static void push_ctrl(TaintCtx *t, uint16_t rejoin_pc, uint8_t saved_sp, const Bitset2048 *taint) {
    if (!bs_nonzero(taint)) return;
    /* Merge with an existing frame having the same (rejoin_pc, saved_sp) */
    for (int i = t->ctop - 1; i >= 0; i--) {
        if (t->cstack[i].rejoin_pc == rejoin_pc && t->cstack[i].saved_sp == saved_sp) {
            bs_or(&t->cstack[i].taint, taint);
            bs_or(&t->ctrl_t, taint);
            return;
        }
    }
    if (t->ctop < CTRL_STACK_MAX) {
        t->cstack[t->ctop].rejoin_pc = rejoin_pc;
        t->cstack[t->ctop].saved_sp = saved_sp;
        t->cstack[t->ctop].taint = *taint;
        t->ctop++;
        if (t->ctop > t->acc->max_ctop) t->acc->max_ctop = t->ctop;
        bs_or(&t->ctrl_t, taint);
    } else {
        /* Overflow fallback: merge into bottom frame (never drops taint!) */
        t->cstack[0].rejoin_pc = 0;
        t->cstack[0].saved_sp = 0xFFu;
        bs_or(&t->cstack[0].taint, taint);
        bs_or(&t->ctrl_t, taint);
    }
}

static void check_ipdom_rejoin(TaintCtx *t, uint16_t pc, uint8_t sp) {
    if (t->ctop == 0) return;
    int popped = 0;
    int dst = 0;
    for (int i = 0; i < t->ctop; i++) {
        if (t->cstack[i].rejoin_pc == pc && t->cstack[i].saved_sp == sp) {
            popped = 1;
            t->acc->ipdom_rejoins++;
        } else {
            if (dst != i) t->cstack[dst] = t->cstack[i];
            dst++;
        }
    }
    if (popped) {
        t->ctop = dst;
        recompute_ctrl_t(t);
    }
}

static void check_return_rejoin(TaintCtx *t, uint8_t new_sp) {
    if (t->ctop == 0) return;
    int popped = 0;
    int dst = 0;
    for (int i = 0; i < t->ctop; i++) {
        if (t->cstack[i].saved_sp < new_sp) {
            popped = 1;
            t->acc->return_rejoins++;
        } else {
            if (dst != i) t->cstack[dst] = t->cstack[i];
            dst++;
        }
    }
    if (popped) {
        t->ctop = dst;
        recompute_ctrl_t(t);
    }
}

static inline void note_reg_read(TaintCtx *t, int bit) {
    if (!((t->reg_written >> bit) & 1u)) {
        t->acc->reg_live_in_mask |= (uint8_t)(1u << bit);
    }
}

static inline void note_reg_write(TaintCtx *t, int bit) {
    t->reg_written |= (uint8_t)(1u << bit);
}

static inline uint8_t t_read_mem(TaintCtx *t, uint16_t addr, Bitset2048 *val_t) {
    if (addr < 0x2000u) {
        uint16_t a = addr & 0x07FFu;
        bs_set(&t->acc->ever_read, a);
        if (!t->ram_written[a]) {
            bs_set(&t->acc->live_in, a);
        }
        *val_t = t->ram_t[a];
        return t->st->ram[a];
    }
    bs_zero(val_t);
    if (addr >= 0x8000u) {
        return t->rom->prg[addr & 0x7FFFu];
    }
    if (addr < 0x4000u) {
        uint8_t reg = (uint8_t)(addr & 7u);
        if (reg == 2u) {
            uint64_t n = t->poll_2002_count++;
            uint8_t vbl = t->st->vblank ? 0x80u : 0x00u;
            t->st->vblank = 0u;
            t->st->ppu_w = 0u;
            return (uint8_t)(vbl | ((n & 1u) ? 0x7Fu : 0x00u));
        }
        if (reg == 7u && t->cfg->chr_2007) {
            uint8_t ret = t->st->ppu_buf;
            uint16_t v = t->st->ppu_v & 0x3FFFu;
            t->st->ppu_buf = (v < LIFT_CHR_SIZE && t->rom->chr_banks >= 1) ? t->rom->chr[v] : 0u;
            t->st->ppu_v = (uint16_t)((t->st->ppu_v + (t->st->vram_inc32 ? 32u : 1u)) & 0x3FFFu);
            return ret;
        }
        return 0u;
    }
    if (addr == 0x4016u || addr == 0x4017u) {
        int port = (int)(addr - 0x4016u);
        if (t->st->strobe) {
            t->st->shift[0] = t->pads[0];
            t->st->shift[1] = t->pads[1];
        }
        uint8_t bit = t->st->shift[port] & 1u;
        if (!t->st->strobe) {
            t->st->shift[port] = (uint8_t)((t->st->shift[port] >> 1) | 0x80u);
        }
        return bit;
    }
    return 0u;
}

static inline void t_write_mem(TaintCtx *t, uint16_t addr, uint8_t val,
                               const Bitset2048 *val_t, const Bitset2048 *addr_t) {
    if (addr < 0x2000u) {
        uint16_t a = addr & 0x07FFu;
        t->st->ram[a] = val;
        t->ram_written[a] = 1u;
        bs_set(&t->acc->ever_written, a);
        t->ram_t[a] = *val_t;
        if (addr_t) bs_or(&t->ram_t[a], addr_t);
        bs_or(&t->ram_t[a], &t->ctrl_t);
        return;
    }
    if (addr < 0x4000u) {
        uint8_t reg = (uint8_t)(addr & 7u);
        if (reg == 0u) {
            t->st->nmi_enabled = (val & 0x80u) ? 1u : 0u;
            t->st->vram_inc32 = (val & 0x04u) ? 1u : 0u;
        } else if (t->cfg->chr_2007) {
            if (reg == 5u) {
                t->st->ppu_w ^= 1u;
            } else if (reg == 6u) {
                if (!t->st->ppu_w) {
                    t->st->ppu_t = (uint16_t)((t->st->ppu_t & 0x00FFu) | (((uint16_t)val & 0x3Fu) << 8));
                    t->st->ppu_w = 1u;
                } else {
                    t->st->ppu_t = (uint16_t)((t->st->ppu_t & 0xFF00u) | val);
                    t->st->ppu_v = t->st->ppu_t;
                    t->st->ppu_w = 0u;
                }
            } else if (reg == 7u) {
                t->st->ppu_v = (uint16_t)((t->st->ppu_v + (t->st->vram_inc32 ? 32u : 1u)) & 0x3FFFu);
            }
        }
        return;
    }
    if (addr == 0x4016u) {
        uint8_t s = val & 1u;
        if (s || t->st->strobe) {
            t->st->shift[0] = t->pads[0];
            t->st->shift[1] = t->pads[1];
        }
        t->st->strobe = s;
    }
}

static inline void t_push_const(TaintCtx *t, uint8_t val) {
    uint16_t a = (uint16_t)(0x0100u | t->st->s);
    t->st->ram[a] = val;
    t->ram_written[a] = 1u;
    bs_set(&t->acc->ever_written, a);
    bs_zero(&t->ram_t[a]);
    t->st->s = (uint8_t)(t->st->s - 1u);
}

static inline uint8_t t_pop_raw(TaintCtx *t, Bitset2048 *val_t) {
    t->st->s = (uint8_t)(t->st->s + 1u);
    uint16_t a = (uint16_t)(0x0100u | t->st->s);
    uint8_t v = t_read_mem(t, a, val_t);
    bs_or(val_t, &t->s_t);
    return v;
}

static inline void t_push(TaintCtx *t, uint8_t val, const Bitset2048 *val_t) {
    uint16_t a = (uint16_t)(0x0100u | t->st->s);
    t_write_mem(t, a, val, val_t, &t->s_t);
    t->st->s = (uint8_t)(t->st->s - 1u);
}

static inline uint8_t t_pop(TaintCtx *t, Bitset2048 *val_t) {
    t->st->s = (uint8_t)(t->st->s + 1u);
    uint16_t a = (uint16_t)(0x0100u | t->st->s);
    uint8_t v = t_read_mem(t, a, val_t);
    bs_or(val_t, &t->s_t);
    bs_or(val_t, &t->ctrl_t);
    return v;
}

static inline void t_set_nz(TaintCtx *t, uint8_t v, const Bitset2048 *vt) {
    t->st->p = (uint8_t)((t->st->p & ~(LIFT_FLAG_N | LIFT_FLAG_Z)) |
                         (v & 0x80u) | (v == 0 ? LIFT_FLAG_Z : 0u));
    t->fl_t[7] = *vt; bs_or(&t->fl_t[7], &t->ctrl_t);
    t->fl_t[1] = *vt; bs_or(&t->fl_t[1], &t->ctrl_t);
}

static inline uint8_t t_fetch8(TaintCtx *t, uint16_t *pc) {
    uint8_t v = t->rom->prg[(*pc) & 0x7FFFu];
    (*pc)++;
    return v;
}

static inline uint16_t t_fetch16(TaintCtx *t, uint16_t *pc) {
    uint8_t lo = t->rom->prg[(*pc) & 0x7FFFu]; (*pc)++;
    uint8_t hi = t->rom->prg[(*pc) & 0x7FFFu]; (*pc)++;
    return (uint16_t)(lo | ((uint16_t)hi << 8));
}

/* Address mode resolution returning effective address and address-taint */
static inline uint16_t t_addr_zp(TaintCtx *t, uint16_t *pc, Bitset2048 *at) {
    bs_zero(at);
    return (uint16_t)t_fetch8(t, pc);
}
static inline uint16_t t_addr_zpx(TaintCtx *t, uint16_t *pc, Bitset2048 *at) {
    note_reg_read(t, 1);
    *at = t->x_t;
    return (uint16_t)((uint8_t)(t_fetch8(t, pc) + t->st->x));
}
static inline uint16_t t_addr_zpy(TaintCtx *t, uint16_t *pc, Bitset2048 *at) {
    note_reg_read(t, 2);
    *at = t->y_t;
    return (uint16_t)((uint8_t)(t_fetch8(t, pc) + t->st->y));
}
static inline uint16_t t_addr_abs(TaintCtx *t, uint16_t *pc, Bitset2048 *at) {
    bs_zero(at);
    return t_fetch16(t, pc);
}
static inline uint16_t t_addr_abx(TaintCtx *t, uint16_t *pc, Bitset2048 *at) {
    note_reg_read(t, 1);
    *at = t->x_t;
    return (uint16_t)(t_fetch16(t, pc) + t->st->x);
}
static inline uint16_t t_addr_aby(TaintCtx *t, uint16_t *pc, Bitset2048 *at) {
    note_reg_read(t, 2);
    *at = t->y_t;
    return (uint16_t)(t_fetch16(t, pc) + t->st->y);
}
static inline uint16_t t_addr_izx(TaintCtx *t, uint16_t *pc, Bitset2048 *at) {
    note_reg_read(t, 1);
    uint8_t ptr = (uint8_t)(t_fetch8(t, pc) + t->st->x);
    Bitset2048 t0, t1;
    uint8_t lo = t_read_mem(t, ptr, &t0);
    uint8_t hi = t_read_mem(t, (uint8_t)(ptr + 1u), &t1);
    *at = t->x_t;
    bs_or(at, &t0);
    bs_or(at, &t1);
    return (uint16_t)(lo | ((uint16_t)hi << 8));
}
static inline uint16_t t_addr_izy(TaintCtx *t, uint16_t *pc, Bitset2048 *at) {
    note_reg_read(t, 2);
    uint8_t ptr = t_fetch8(t, pc);
    Bitset2048 t0, t1;
    uint8_t lo = t_read_mem(t, ptr, &t0);
    uint8_t hi = t_read_mem(t, (uint8_t)(ptr + 1u), &t1);
    *at = t->y_t;
    bs_or(at, &t0);
    bs_or(at, &t1);
    return (uint16_t)((uint16_t)(lo | ((uint16_t)hi << 8)) + t->st->y);
}

static inline void t_do_adc(TaintCtx *t, uint8_t val, const Bitset2048 *vt) {
    note_reg_read(t, 0);
    uint16_t carry = (t->st->p & LIFT_FLAG_C) ? 1u : 0u;
    uint16_t sum = (uint16_t)t->st->a + (uint16_t)val + carry;
    uint8_t res = (uint8_t)(sum & 0xFFu);
    uint8_t ov = (~(t->st->a ^ val) & (t->st->a ^ res) & 0x80u) ? LIFT_FLAG_V : 0u;
    t->st->a = res;
    t->st->p = (uint8_t)((t->st->p & ~(LIFT_FLAG_C | LIFT_FLAG_V | LIFT_FLAG_N | LIFT_FLAG_Z)) |
                         (sum > 0xFFu ? LIFT_FLAG_C : 0u) | ov |
                         (res & 0x80u) | (res == 0 ? LIFT_FLAG_Z : 0u));
    Bitset2048 out = t->a_t;
    bs_or(&out, vt);
    bs_or(&out, &t->fl_t[0]);
    bs_or(&out, &t->ctrl_t);
    t->a_t = out;
    t->fl_t[0] = out;
    t->fl_t[1] = out;
    t->fl_t[6] = out;
    t->fl_t[7] = out;
    note_reg_write(t, 0);
}

static inline void t_do_cmp(TaintCtx *t, uint8_t reg, const Bitset2048 *rt,
                            uint8_t val, const Bitset2048 *vt) {
    uint8_t res = (uint8_t)(reg - val);
    t->st->p = (uint8_t)((t->st->p & ~(LIFT_FLAG_C | LIFT_FLAG_N | LIFT_FLAG_Z)) |
                         (reg >= val ? LIFT_FLAG_C : 0u) |
                         (res & 0x80u) | (res == 0 ? LIFT_FLAG_Z : 0u));
    Bitset2048 out = *rt;
    bs_or(&out, vt);
    bs_or(&out, &t->ctrl_t);
    t->fl_t[0] = out;
    t->fl_t[1] = out;
    t->fl_t[7] = out;
}

static inline uint8_t t_do_asl(TaintCtx *t, uint8_t v, const Bitset2048 *vt, Bitset2048 *out_t) {
    uint8_t c = (v & 0x80u) ? LIFT_FLAG_C : 0u;
    uint8_t r = (uint8_t)(v << 1);
    t->st->p = (uint8_t)((t->st->p & ~(LIFT_FLAG_C | LIFT_FLAG_N | LIFT_FLAG_Z)) |
                         c | (r & 0x80u) | (r == 0 ? LIFT_FLAG_Z : 0u));
    *out_t = *vt;
    bs_or(out_t, &t->ctrl_t);
    t->fl_t[0] = *out_t;
    t->fl_t[1] = *out_t;
    t->fl_t[7] = *out_t;
    return r;
}

static inline uint8_t t_do_lsr(TaintCtx *t, uint8_t v, const Bitset2048 *vt, Bitset2048 *out_t) {
    uint8_t c = (v & 0x01u) ? LIFT_FLAG_C : 0u;
    uint8_t r = (uint8_t)(v >> 1);
    t->st->p = (uint8_t)((t->st->p & ~(LIFT_FLAG_C | LIFT_FLAG_N | LIFT_FLAG_Z)) |
                         c | (r == 0 ? LIFT_FLAG_Z : 0u));
    *out_t = *vt;
    bs_or(out_t, &t->ctrl_t);
    t->fl_t[0] = *out_t;
    t->fl_t[1] = *out_t;
    t->fl_t[7] = *out_t;
    return r;
}

static inline uint8_t t_do_rol(TaintCtx *t, uint8_t v, const Bitset2048 *vt, Bitset2048 *out_t) {
    uint8_t old_c = (t->st->p & LIFT_FLAG_C) ? 1u : 0u;
    uint8_t new_c = (v & 0x80u) ? LIFT_FLAG_C : 0u;
    uint8_t r = (uint8_t)((v << 1) | old_c);
    t->st->p = (uint8_t)((t->st->p & ~(LIFT_FLAG_C | LIFT_FLAG_N | LIFT_FLAG_Z)) |
                         new_c | (r & 0x80u) | (r == 0 ? LIFT_FLAG_Z : 0u));
    *out_t = *vt;
    bs_or(out_t, &t->fl_t[0]);
    bs_or(out_t, &t->ctrl_t);
    t->fl_t[0] = *out_t;
    t->fl_t[1] = *out_t;
    t->fl_t[7] = *out_t;
    return r;
}

static inline uint8_t t_do_ror(TaintCtx *t, uint8_t v, const Bitset2048 *vt, Bitset2048 *out_t) {
    uint8_t old_c = (t->st->p & LIFT_FLAG_C) ? 0x80u : 0u;
    uint8_t new_c = (v & 0x01u) ? LIFT_FLAG_C : 0u;
    uint8_t r = (uint8_t)((v >> 1) | old_c);
    t->st->p = (uint8_t)((t->st->p & ~(LIFT_FLAG_C | LIFT_FLAG_N | LIFT_FLAG_Z)) |
                         new_c | (r & 0x80u) | (r == 0 ? LIFT_FLAG_Z : 0u));
    *out_t = *vt;
    bs_or(out_t, &t->fl_t[0]);
    bs_or(out_t, &t->ctrl_t);
    t->fl_t[0] = *out_t;
    t->fl_t[1] = *out_t;
    t->fl_t[7] = *out_t;
    return r;
}

static inline void t_do_branch(TaintCtx *t, uint16_t cur_pc, uint16_t *pc, int cond, int flag_idx) {
    int8_t rel = (int8_t)t_fetch8(t, pc);
    t->acc->total_branches++;
    if (bs_nonzero(&t->fl_t[flag_idx])) {
        t->acc->tainted_branches++;
        uint16_t rejoin = t->conservative_no_ipdom ? 0u : get_ipdom(t->rom, t->rcfg, cur_pc);
        if (rejoin == 0u) t->acc->ipdom_fallbacks++;
        push_ctrl(t, rejoin, t->st->s, &t->fl_t[flag_idx]);
    }
    if (cond) {
        *pc = (uint16_t)(*pc + (int16_t)rel);
    }
}

LiftError instr_step(const LiftRom *rom, const RomCfg *rcfg_in, const LiftConfig *cfg,
                     LiftState *state, uint8_t pad1, uint8_t pad2,
                     int conservative_no_ipdom, InstrAccum *acc) {
    LiftConfig def = lift_default_config();
    if (!cfg) cfg = &def;
    if (!state->nmi_enabled) return LIFT_ERR_NMI_NOT_ENABLED;

    TaintCtx *t = (TaintCtx *)calloc(1, sizeof(TaintCtx));
    if (!t) return LIFT_ERR_STEP_LIMIT;

    t->rom = rom;
    t->rcfg = (RomCfg *)rcfg_in;
    t->cfg = cfg;
    t->st = state;
    t->acc = acc;
    t->pads[0] = pad1;
    t->pads[1] = pad2;
    t->conservative_no_ipdom = conservative_no_ipdom;
    t->prng = cfg->seed;

    for (uint16_t i = 0; i < LIFT_RAM_SIZE; i++) {
        bs_set(&t->ram_t[i], i);
    }

    uint16_t expected_ret_pc = state->idle_pc;
    uint8_t expected_ret_s = state->s;

    /* Tick + NMI entry */
    state->vblank = 1u;
    Bitset2048 empty_t;
    bs_zero(&empty_t);
    t_push(t, (uint8_t)(state->pc >> 8), &empty_t);
    t_push(t, (uint8_t)(state->pc & 0xFFu), &empty_t);
    t_push(t, (uint8_t)((state->p & ~LIFT_FLAG_B) | LIFT_FLAG_U), &empty_t);
    state->p |= LIFT_FLAG_I;
    state->pc = (uint16_t)(rom->prg[0x7FFAu] | ((uint16_t)rom->prg[0x7FFBu] << 8));

    uint32_t limit = cfg->max_instrs ? cfg->max_instrs : 500000u;
    uint32_t count = 0;
    LiftError err = LIFT_OK;

    while (count < limit) {
        uint16_t pc = state->pc;
        if (pc < 0x8000u) { err = LIFT_ERR_PC_OUT_OF_ROM; break; }

        check_ipdom_rejoin(t, pc, state->s);

        uint16_t cur_pc = pc;
        uint8_t op = rom->prg[pc & 0x7FFFu];
        pc++;
        count++;

        uint16_t a;
        uint8_t v;
        Bitset2048 at, vt, out_t;

        #define READ_OP(addr_fn) do { a = addr_fn(t, &pc, &at); v = t_read_mem(t, a, &vt); bs_or(&vt, &at); } while (0)
        #define READ_IMM() do { v = t_fetch8(t, &pc); bs_zero(&vt); } while (0)

        switch (op) {
            /* ---- ORA ---- */
            case 0x09: READ_IMM(); goto do_ora;
            case 0x05: READ_OP(t_addr_zp); goto do_ora;
            case 0x15: READ_OP(t_addr_zpx); goto do_ora;
            case 0x0D: READ_OP(t_addr_abs); goto do_ora;
            case 0x1D: READ_OP(t_addr_abx); goto do_ora;
            case 0x19: READ_OP(t_addr_aby); goto do_ora;
            case 0x01: READ_OP(t_addr_izx); goto do_ora;
            case 0x11: READ_OP(t_addr_izy); goto do_ora;
            do_ora:
                note_reg_read(t, 0);
                state->a |= v;
                bs_or(&t->a_t, &vt);
                bs_or(&t->a_t, &t->ctrl_t);
                t_set_nz(t, state->a, &t->a_t);
                note_reg_write(t, 0);
                break;

            /* ---- AND ---- */
            case 0x29: READ_IMM(); goto do_and;
            case 0x25: READ_OP(t_addr_zp); goto do_and;
            case 0x35: READ_OP(t_addr_zpx); goto do_and;
            case 0x2D: READ_OP(t_addr_abs); goto do_and;
            case 0x3D: READ_OP(t_addr_abx); goto do_and;
            case 0x39: READ_OP(t_addr_aby); goto do_and;
            case 0x21: READ_OP(t_addr_izx); goto do_and;
            case 0x31: READ_OP(t_addr_izy); goto do_and;
            do_and:
                note_reg_read(t, 0);
                state->a &= v;
                bs_or(&t->a_t, &vt);
                bs_or(&t->a_t, &t->ctrl_t);
                t_set_nz(t, state->a, &t->a_t);
                note_reg_write(t, 0);
                break;

            /* ---- EOR ---- */
            case 0x49: READ_IMM(); goto do_eor;
            case 0x45: READ_OP(t_addr_zp); goto do_eor;
            case 0x55: READ_OP(t_addr_zpx); goto do_eor;
            case 0x4D: READ_OP(t_addr_abs); goto do_eor;
            case 0x5D: READ_OP(t_addr_abx); goto do_eor;
            case 0x59: READ_OP(t_addr_aby); goto do_eor;
            case 0x41: READ_OP(t_addr_izx); goto do_eor;
            case 0x51: READ_OP(t_addr_izy); goto do_eor;
            do_eor:
                note_reg_read(t, 0);
                state->a ^= v;
                bs_or(&t->a_t, &vt);
                bs_or(&t->a_t, &t->ctrl_t);
                t_set_nz(t, state->a, &t->a_t);
                note_reg_write(t, 0);
                break;

            /* ---- ADC ---- */
            case 0x69: READ_IMM(); t_do_adc(t, v, &vt); break;
            case 0x65: READ_OP(t_addr_zp); t_do_adc(t, v, &vt); break;
            case 0x75: READ_OP(t_addr_zpx); t_do_adc(t, v, &vt); break;
            case 0x6D: READ_OP(t_addr_abs); t_do_adc(t, v, &vt); break;
            case 0x7D: READ_OP(t_addr_abx); t_do_adc(t, v, &vt); break;
            case 0x79: READ_OP(t_addr_aby); t_do_adc(t, v, &vt); break;
            case 0x61: READ_OP(t_addr_izx); t_do_adc(t, v, &vt); break;
            case 0x71: READ_OP(t_addr_izy); t_do_adc(t, v, &vt); break;

            /* ---- SBC ---- */
            case 0xE9: READ_IMM(); t_do_adc(t, (uint8_t)(v ^ 0xFFu), &vt); break;
            case 0xE5: READ_OP(t_addr_zp); t_do_adc(t, (uint8_t)(v ^ 0xFFu), &vt); break;
            case 0xF5: READ_OP(t_addr_zpx); t_do_adc(t, (uint8_t)(v ^ 0xFFu), &vt); break;
            case 0xED: READ_OP(t_addr_abs); t_do_adc(t, (uint8_t)(v ^ 0xFFu), &vt); break;
            case 0xFD: READ_OP(t_addr_abx); t_do_adc(t, (uint8_t)(v ^ 0xFFu), &vt); break;
            case 0xF9: READ_OP(t_addr_aby); t_do_adc(t, (uint8_t)(v ^ 0xFFu), &vt); break;
            case 0xE1: READ_OP(t_addr_izx); t_do_adc(t, (uint8_t)(v ^ 0xFFu), &vt); break;
            case 0xF1: READ_OP(t_addr_izy); t_do_adc(t, (uint8_t)(v ^ 0xFFu), &vt); break;

            /* ---- CMP / CPX / CPY ---- */
            case 0xC9: READ_IMM(); note_reg_read(t, 0); t_do_cmp(t, state->a, &t->a_t, v, &vt); break;
            case 0xC5: READ_OP(t_addr_zp); note_reg_read(t, 0); t_do_cmp(t, state->a, &t->a_t, v, &vt); break;
            case 0xD5: READ_OP(t_addr_zpx); note_reg_read(t, 0); t_do_cmp(t, state->a, &t->a_t, v, &vt); break;
            case 0xCD: READ_OP(t_addr_abs); note_reg_read(t, 0); t_do_cmp(t, state->a, &t->a_t, v, &vt); break;
            case 0xDD: READ_OP(t_addr_abx); note_reg_read(t, 0); t_do_cmp(t, state->a, &t->a_t, v, &vt); break;
            case 0xD9: READ_OP(t_addr_aby); note_reg_read(t, 0); t_do_cmp(t, state->a, &t->a_t, v, &vt); break;
            case 0xC1: READ_OP(t_addr_izx); note_reg_read(t, 0); t_do_cmp(t, state->a, &t->a_t, v, &vt); break;
            case 0xD1: READ_OP(t_addr_izy); note_reg_read(t, 0); t_do_cmp(t, state->a, &t->a_t, v, &vt); break;

            case 0xE0: READ_IMM(); note_reg_read(t, 1); t_do_cmp(t, state->x, &t->x_t, v, &vt); break;
            case 0xE4: READ_OP(t_addr_zp); note_reg_read(t, 1); t_do_cmp(t, state->x, &t->x_t, v, &vt); break;
            case 0xEC: READ_OP(t_addr_abs); note_reg_read(t, 1); t_do_cmp(t, state->x, &t->x_t, v, &vt); break;

            case 0xC0: READ_IMM(); note_reg_read(t, 2); t_do_cmp(t, state->y, &t->y_t, v, &vt); break;
            case 0xC4: READ_OP(t_addr_zp); note_reg_read(t, 2); t_do_cmp(t, state->y, &t->y_t, v, &vt); break;
            case 0xCC: READ_OP(t_addr_abs); note_reg_read(t, 2); t_do_cmp(t, state->y, &t->y_t, v, &vt); break;

            /* ---- BIT ---- */
            case 0x24: READ_OP(t_addr_zp); goto do_bit;
            case 0x2C: READ_OP(t_addr_abs); goto do_bit;
            do_bit:
                note_reg_read(t, 0);
                state->p = (uint8_t)((state->p & ~(LIFT_FLAG_N | LIFT_FLAG_V | LIFT_FLAG_Z)) |
                                     (v & (LIFT_FLAG_N | LIFT_FLAG_V)) |
                                     ((state->a & v) == 0 ? LIFT_FLAG_Z : 0u));
                t->fl_t[7] = vt; bs_or(&t->fl_t[7], &t->ctrl_t);
                t->fl_t[6] = vt; bs_or(&t->fl_t[6], &t->ctrl_t);
                t->fl_t[1] = vt; bs_or(&t->fl_t[1], &t->a_t); bs_or(&t->fl_t[1], &t->ctrl_t);
                break;

            /* ---- LDA / LDX / LDY ---- */
            case 0xA9: READ_IMM(); goto do_lda;
            case 0xA5: READ_OP(t_addr_zp); goto do_lda;
            case 0xB5: READ_OP(t_addr_zpx); goto do_lda;
            case 0xAD: READ_OP(t_addr_abs); goto do_lda;
            case 0xBD: READ_OP(t_addr_abx); goto do_lda;
            case 0xB9: READ_OP(t_addr_aby); goto do_lda;
            case 0xA1: READ_OP(t_addr_izx); goto do_lda;
            case 0xB1: READ_OP(t_addr_izy); goto do_lda;
            do_lda:
                state->a = v;
                t->a_t = vt; bs_or(&t->a_t, &t->ctrl_t);
                t_set_nz(t, state->a, &t->a_t);
                note_reg_write(t, 0);
                break;

            case 0xA2: READ_IMM(); goto do_ldx;
            case 0xA6: READ_OP(t_addr_zp); goto do_ldx;
            case 0xB6: READ_OP(t_addr_zpy); goto do_ldx;
            case 0xAE: READ_OP(t_addr_abs); goto do_ldx;
            case 0xBE: READ_OP(t_addr_aby); goto do_ldx;
            do_ldx:
                state->x = v;
                t->x_t = vt; bs_or(&t->x_t, &t->ctrl_t);
                t_set_nz(t, state->x, &t->x_t);
                note_reg_write(t, 1);
                break;

            case 0xA0: READ_IMM(); goto do_ldy;
            case 0xA4: READ_OP(t_addr_zp); goto do_ldy;
            case 0xB4: READ_OP(t_addr_zpx); goto do_ldy;
            case 0xAC: READ_OP(t_addr_abs); goto do_ldy;
            case 0xBC: READ_OP(t_addr_abx); goto do_ldy;
            do_ldy:
                state->y = v;
                t->y_t = vt; bs_or(&t->y_t, &t->ctrl_t);
                t_set_nz(t, state->y, &t->y_t);
                note_reg_write(t, 2);
                break;

            /* ---- STA / STX / STY ---- */
            case 0x85: a = t_addr_zp(t, &pc, &at); note_reg_read(t, 0); t_write_mem(t, a, state->a, &t->a_t, &at); break;
            case 0x95: a = t_addr_zpx(t, &pc, &at); note_reg_read(t, 0); t_write_mem(t, a, state->a, &t->a_t, &at); break;
            case 0x8D: a = t_addr_abs(t, &pc, &at); note_reg_read(t, 0); t_write_mem(t, a, state->a, &t->a_t, &at); break;
            case 0x9D: a = t_addr_abx(t, &pc, &at); note_reg_read(t, 0); t_write_mem(t, a, state->a, &t->a_t, &at); break;
            case 0x99: a = t_addr_aby(t, &pc, &at); note_reg_read(t, 0); t_write_mem(t, a, state->a, &t->a_t, &at); break;
            case 0x81: a = t_addr_izx(t, &pc, &at); note_reg_read(t, 0); t_write_mem(t, a, state->a, &t->a_t, &at); break;
            case 0x91: a = t_addr_izy(t, &pc, &at); note_reg_read(t, 0); t_write_mem(t, a, state->a, &t->a_t, &at); break;

            case 0x86: a = t_addr_zp(t, &pc, &at); note_reg_read(t, 1); t_write_mem(t, a, state->x, &t->x_t, &at); break;
            case 0x96: a = t_addr_zpy(t, &pc, &at); note_reg_read(t, 1); t_write_mem(t, a, state->x, &t->x_t, &at); break;
            case 0x8E: a = t_addr_abs(t, &pc, &at); note_reg_read(t, 1); t_write_mem(t, a, state->x, &t->x_t, &at); break;

            case 0x84: a = t_addr_zp(t, &pc, &at); note_reg_read(t, 2); t_write_mem(t, a, state->y, &t->y_t, &at); break;
            case 0x94: a = t_addr_zpx(t, &pc, &at); note_reg_read(t, 2); t_write_mem(t, a, state->y, &t->y_t, &at); break;
            case 0x8C: a = t_addr_abs(t, &pc, &at); note_reg_read(t, 2); t_write_mem(t, a, state->y, &t->y_t, &at); break;

            /* ---- RMW ---- */
            case 0x0A: note_reg_read(t, 0); state->a = t_do_asl(t, state->a, &t->a_t, &out_t); t->a_t = out_t; note_reg_write(t, 0); break;
            case 0x06: READ_OP(t_addr_zp); v = t_do_asl(t, v, &vt, &out_t); t_write_mem(t, a, v, &out_t, &at); break;
            case 0x16: READ_OP(t_addr_zpx); v = t_do_asl(t, v, &vt, &out_t); t_write_mem(t, a, v, &out_t, &at); break;
            case 0x0E: READ_OP(t_addr_abs); v = t_do_asl(t, v, &vt, &out_t); t_write_mem(t, a, v, &out_t, &at); break;
            case 0x1E: READ_OP(t_addr_abx); v = t_do_asl(t, v, &vt, &out_t); t_write_mem(t, a, v, &out_t, &at); break;

            case 0x4A: note_reg_read(t, 0); state->a = t_do_lsr(t, state->a, &t->a_t, &out_t); t->a_t = out_t; note_reg_write(t, 0); break;
            case 0x46: READ_OP(t_addr_zp); v = t_do_lsr(t, v, &vt, &out_t); t_write_mem(t, a, v, &out_t, &at); break;
            case 0x56: READ_OP(t_addr_zpx); v = t_do_lsr(t, v, &vt, &out_t); t_write_mem(t, a, v, &out_t, &at); break;
            case 0x4E: READ_OP(t_addr_abs); v = t_do_lsr(t, v, &vt, &out_t); t_write_mem(t, a, v, &out_t, &at); break;
            case 0x5E: READ_OP(t_addr_abx); v = t_do_lsr(t, v, &vt, &out_t); t_write_mem(t, a, v, &out_t, &at); break;

            case 0x2A: note_reg_read(t, 0); state->a = t_do_rol(t, state->a, &t->a_t, &out_t); t->a_t = out_t; note_reg_write(t, 0); break;
            case 0x26: READ_OP(t_addr_zp); v = t_do_rol(t, v, &vt, &out_t); t_write_mem(t, a, v, &out_t, &at); break;
            case 0x36: READ_OP(t_addr_zpx); v = t_do_rol(t, v, &vt, &out_t); t_write_mem(t, a, v, &out_t, &at); break;
            case 0x2E: READ_OP(t_addr_abs); v = t_do_rol(t, v, &vt, &out_t); t_write_mem(t, a, v, &out_t, &at); break;
            case 0x3E: READ_OP(t_addr_abx); v = t_do_rol(t, v, &vt, &out_t); t_write_mem(t, a, v, &out_t, &at); break;

            case 0x6A: note_reg_read(t, 0); state->a = t_do_ror(t, state->a, &t->a_t, &out_t); t->a_t = out_t; note_reg_write(t, 0); break;
            case 0x66: READ_OP(t_addr_zp); v = t_do_ror(t, v, &vt, &out_t); t_write_mem(t, a, v, &out_t, &at); break;
            case 0x76: READ_OP(t_addr_zpx); v = t_do_ror(t, v, &vt, &out_t); t_write_mem(t, a, v, &out_t, &at); break;
            case 0x6E: READ_OP(t_addr_abs); v = t_do_ror(t, v, &vt, &out_t); t_write_mem(t, a, v, &out_t, &at); break;
            case 0x7E: READ_OP(t_addr_abx); v = t_do_ror(t, v, &vt, &out_t); t_write_mem(t, a, v, &out_t, &at); break;

            case 0xE6: READ_OP(t_addr_zp); v = (uint8_t)(v + 1u); bs_or(&vt, &t->ctrl_t); t_set_nz(t, v, &vt); t_write_mem(t, a, v, &vt, &at); break;
            case 0xF6: READ_OP(t_addr_zpx); v = (uint8_t)(v + 1u); bs_or(&vt, &t->ctrl_t); t_set_nz(t, v, &vt); t_write_mem(t, a, v, &vt, &at); break;
            case 0xEE: READ_OP(t_addr_abs); v = (uint8_t)(v + 1u); bs_or(&vt, &t->ctrl_t); t_set_nz(t, v, &vt); t_write_mem(t, a, v, &vt, &at); break;
            case 0xFE: READ_OP(t_addr_abx); v = (uint8_t)(v + 1u); bs_or(&vt, &t->ctrl_t); t_set_nz(t, v, &vt); t_write_mem(t, a, v, &vt, &at); break;

            case 0xC6: READ_OP(t_addr_zp); v = (uint8_t)(v - 1u); bs_or(&vt, &t->ctrl_t); t_set_nz(t, v, &vt); t_write_mem(t, a, v, &vt, &at); break;
            case 0xD6: READ_OP(t_addr_zpx); v = (uint8_t)(v - 1u); bs_or(&vt, &t->ctrl_t); t_set_nz(t, v, &vt); t_write_mem(t, a, v, &vt, &at); break;
            case 0xCE: READ_OP(t_addr_abs); v = (uint8_t)(v - 1u); bs_or(&vt, &t->ctrl_t); t_set_nz(t, v, &vt); t_write_mem(t, a, v, &vt, &at); break;
            case 0xDE: READ_OP(t_addr_abx); v = (uint8_t)(v - 1u); bs_or(&vt, &t->ctrl_t); t_set_nz(t, v, &vt); t_write_mem(t, a, v, &vt, &at); break;

            /* ---- Reg inc/dec/transfer ---- */
            case 0xE8: note_reg_read(t, 1); state->x = (uint8_t)(state->x + 1u); bs_or(&t->x_t, &t->ctrl_t); t_set_nz(t, state->x, &t->x_t); note_reg_write(t, 1); break;
            case 0xC8: note_reg_read(t, 2); state->y = (uint8_t)(state->y + 1u); bs_or(&t->y_t, &t->ctrl_t); t_set_nz(t, state->y, &t->y_t); note_reg_write(t, 2); break;
            case 0xCA: note_reg_read(t, 1); state->x = (uint8_t)(state->x - 1u); bs_or(&t->x_t, &t->ctrl_t); t_set_nz(t, state->x, &t->x_t); note_reg_write(t, 1); break;
            case 0x88: note_reg_read(t, 2); state->y = (uint8_t)(state->y - 1u); bs_or(&t->y_t, &t->ctrl_t); t_set_nz(t, state->y, &t->y_t); note_reg_write(t, 2); break;

            case 0xAA: note_reg_read(t, 0); state->x = state->a; t->x_t = t->a_t; bs_or(&t->x_t, &t->ctrl_t); t_set_nz(t, state->x, &t->x_t); note_reg_write(t, 1); break;
            case 0xA8: note_reg_read(t, 0); state->y = state->a; t->y_t = t->a_t; bs_or(&t->y_t, &t->ctrl_t); t_set_nz(t, state->y, &t->y_t); note_reg_write(t, 2); break;
            case 0x8A: note_reg_read(t, 1); state->a = state->x; t->a_t = t->x_t; bs_or(&t->a_t, &t->ctrl_t); t_set_nz(t, state->a, &t->a_t); note_reg_write(t, 0); break;
            case 0x98: note_reg_read(t, 2); state->a = state->y; t->a_t = t->y_t; bs_or(&t->a_t, &t->ctrl_t); t_set_nz(t, state->a, &t->a_t); note_reg_write(t, 0); break;
            case 0xBA: state->x = state->s; t->x_t = t->s_t; bs_or(&t->x_t, &t->ctrl_t); t_set_nz(t, state->x, &t->x_t); note_reg_write(t, 1); break;
            case 0x9A: note_reg_read(t, 1); state->s = state->x; t->s_t = t->x_t; bs_or(&t->s_t, &t->ctrl_t); break;

            /* ---- Flags ---- */
            case 0x18: state->p &= (uint8_t)~LIFT_FLAG_C; t->fl_t[0] = t->ctrl_t; break;
            case 0x38: state->p |= LIFT_FLAG_C; t->fl_t[0] = t->ctrl_t; break;
            case 0x58: state->p &= (uint8_t)~LIFT_FLAG_I; t->fl_t[2] = t->ctrl_t; break;
            case 0x78: state->p |= LIFT_FLAG_I; t->fl_t[2] = t->ctrl_t; break;
            case 0xB8: state->p &= (uint8_t)~LIFT_FLAG_V; t->fl_t[6] = t->ctrl_t; break;
            case 0xD8: state->p &= (uint8_t)~LIFT_FLAG_D; t->fl_t[3] = t->ctrl_t; break;
            case 0xF8: state->p |= LIFT_FLAG_D; t->fl_t[3] = t->ctrl_t; break;

            /* ---- Stack ---- */
            case 0x48: note_reg_read(t, 0); t_push(t, state->a, &t->a_t); break;
            case 0x08:
                bs_zero(&out_t);
                for (int k = 0; k < 8; k++) bs_or(&out_t, &t->fl_t[k]);
                t_push(t, (uint8_t)(state->p | LIFT_FLAG_U | LIFT_FLAG_B), &out_t);
                break;
            case 0x68:
                state->a = t_pop(t, &t->a_t);
                t_set_nz(t, state->a, &t->a_t);
                note_reg_write(t, 0);
                break;
            case 0x28:
                v = t_pop(t, &vt);
                state->p = (uint8_t)((v | LIFT_FLAG_U) & ~LIFT_FLAG_B);
                for (int k = 0; k < 8; k++) t->fl_t[k] = vt;
                note_reg_write(t, 3);
                break;

            /* ---- Branches ---- */
            case 0x10: t_do_branch(t, cur_pc, &pc, !(state->p & LIFT_FLAG_N), 7); break;
            case 0x30: t_do_branch(t, cur_pc, &pc,  (state->p & LIFT_FLAG_N) != 0, 7); break;
            case 0x50: t_do_branch(t, cur_pc, &pc, !(state->p & LIFT_FLAG_V), 6); break;
            case 0x70: t_do_branch(t, cur_pc, &pc,  (state->p & LIFT_FLAG_V) != 0, 6); break;
            case 0x90: t_do_branch(t, cur_pc, &pc, !(state->p & LIFT_FLAG_C), 0); break;
            case 0xB0: t_do_branch(t, cur_pc, &pc,  (state->p & LIFT_FLAG_C) != 0, 0); break;
            case 0xD0: t_do_branch(t, cur_pc, &pc, !(state->p & LIFT_FLAG_Z), 1); break;
            case 0xF0: t_do_branch(t, cur_pc, &pc,  (state->p & LIFT_FLAG_Z) != 0, 1); break;

            /* ---- Control flow ---- */
            case 0x4C:
                pc = t_fetch16(t, &pc);
                break;
            case 0x6C: {
                uint16_t ptr = t_fetch16(t, &pc);
                Bitset2048 tlo, thi;
                uint8_t lo = t_read_mem(t, ptr, &tlo);
                uint16_t ptr_hi = (uint16_t)((ptr & 0xFF00u) | ((ptr + 1u) & 0x00FFu));
                uint8_t hi = t_read_mem(t, ptr_hi, &thi);
                bs_or(&tlo, &thi);
                t->acc->indirect_jumps++;
                push_ctrl(t, 0u, state->s, &tlo);
                pc = (uint16_t)(lo | ((uint16_t)hi << 8));
                break;
            }
            case 0x20: {
                uint16_t target = t_fetch16(t, &pc);
                uint16_t ret = (uint16_t)(pc - 1u);
                t_push_const(t, (uint8_t)(ret >> 8));
                t_push_const(t, (uint8_t)(ret & 0xFFu));
                pc = target;
                break;
            }
            case 0x60: {
                Bitset2048 tlo, thi;
                uint8_t lo = t_pop_raw(t, &tlo);
                uint8_t hi = t_pop_raw(t, &thi);
                pc = (uint16_t)((uint16_t)(lo | ((uint16_t)hi << 8)) + 1u);
                check_return_rejoin(t, state->s);
                /* If the popped return address carried non-empty taint (stack trampoline),
                 * propagate it as return-scoped control taint. */
                bs_or(&tlo, &thi);
                if (bs_nonzero(&tlo)) {
                    push_ctrl(t, 0u, state->s, &tlo);
                }
                break;
            }
            case 0x40: {
                Bitset2048 tp, tlo, thi;
                v = t_pop(t, &tp);
                state->p = (uint8_t)((v | LIFT_FLAG_U) & ~LIFT_FLAG_B);
                uint8_t lo = t_pop(t, &tlo);
                uint8_t hi = t_pop(t, &thi);
                state->pc = (uint16_t)(lo | ((uint16_t)hi << 8));
                if (state->pc != expected_ret_pc || state->s != expected_ret_s) {
                    err = LIFT_ERR_RTI_BAD_RETURN;
                }
                goto done;
            }
            case 0x00: {
                pc++;
                t_push(t, (uint8_t)(pc >> 8), &empty_t);
                t_push(t, (uint8_t)(pc & 0xFFu), &empty_t);
                bs_zero(&out_t);
                for (int k = 0; k < 8; k++) bs_or(&out_t, &t->fl_t[k]);
                t_push(t, (uint8_t)(state->p | LIFT_FLAG_U | LIFT_FLAG_B), &out_t);
                state->p |= LIFT_FLAG_I;
                pc = (uint16_t)(rom->prg[0x7FFEu] | ((uint16_t)rom->prg[0x7FFFu] << 8));
                break;
            }
            case 0xEA:
                break;
            default:
                err = LIFT_ERR_UNOFFICIAL_OPCODE;
                goto done;
        }
        state->pc = pc;
        #undef READ_OP
        #undef READ_IMM
    }

    if (err == LIFT_OK && count >= limit) {
        err = LIFT_ERR_STEP_LIMIT;
    }

done:
    if (err == LIFT_OK) {
        for (int i = 0; i < LIFT_RAM_SIZE; i++) {
            bs_or(&acc->dep[i], &t->ram_t[i]);
        }
        acc->total_steps++;
    }
    free(t);
    return err;
}

void instr_compute_closure(const InstrAccum *acc, const Bitset2048 *seeds, Bitset2048 *R_out) {
    *R_out = *seeds;
    int changed = 1;
    while (changed) {
        changed = 0;
        for (int w = 0; w < 32; w++) {
            uint64_t bits = R_out->w[w];
            while (bits) {
                int b = __builtin_ctzll(bits);
                bits &= bits - 1;
                int dst = (w << 6) | b;
                for (int k = 0; k < 32; k++) {
                    uint64_t nw = R_out->w[k] | acc->dep[dst].w[k];
                    if (nw != R_out->w[k]) {
                        R_out->w[k] = nw;
                        changed = 1;
                    }
                }
            }
        }
    }
}

void bs_print_ranges(FILE *out, const Bitset2048 *b) {
    int first = 1;
    int i = 0;
    while (i < LIFT_RAM_SIZE) {
        if (!bs_test(b, (uint16_t)i)) { i++; continue; }
        int j = i;
        while (j + 1 < LIFT_RAM_SIZE && bs_test(b, (uint16_t)(j + 1))) j++;
        if (!first) fprintf(out, ", ");
        first = 0;
        if (i == j) fprintf(out, "$%04X", i);
        else fprintf(out, "$%04X-$%04X", i, j);
        i = j + 1;
    }
}

int bs_parse_list(const char *spec, Bitset2048 *out) {
    bs_zero(out);
    if (!spec || !*spec) return 0;
    const char *p = spec;
    while (*p) {
        while (*p == ' ' || *p == ',' || *p == '$' || *p == '\n' || *p == '\r' || *p == '\t') p++;
        if (!*p) break;
        char *end = NULL;
        unsigned long a = strtoul(p, &end, 16);
        if (!end || end == p || a >= LIFT_RAM_SIZE) return -1;
        p = end;
        if (*p == '-') {
            p++;
            if (*p == '$') p++;
            unsigned long b = strtoul(p, &end, 16);
            if (!end || end == p || b >= LIFT_RAM_SIZE || b < a) return -1;
            for (unsigned long k = a; k <= b; k++) bs_set(out, (uint16_t)k);
            p = end;
        } else {
            bs_set(out, (uint16_t)a);
        }
        while (*p == ' ' || *p == ',' || *p == '\n' || *p == '\r' || *p == '\t') p++;
    }
    return 0;
}
