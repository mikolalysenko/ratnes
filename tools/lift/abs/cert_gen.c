/*
 * Certificate generator (worklist + subsumption + backward Bellman-Ford h)
 * and abstract-state BFS explorer for per-step frontier growth measurement.
 *
 * Completely separate from cert_check.c: the standalone checker never compiles
 * or links this file.
 */

#include "cert_gen.h"
#include "lift.h"

#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/time.h>

static double cg_wall_s(void) {
    struct timeval tv;
    gettimeofday(&tv, NULL);
    return (double)tv.tv_sec + (double)tv.tv_usec * 1e-6;
}

bool parse_goal_clause(const char *s, GoalClause *out) {
    if (!s || !out) return false;
    uint8_t op = 0;
    if (strncmp(s, "eq:", 3) == 0) op = GOAL_OP_EQ;
    else if (strncmp(s, "ne:", 3) == 0) op = GOAL_OP_NE;
    else if (strncmp(s, "ge:", 3) == 0) op = GOAL_OP_GE;
    else if (strncmp(s, "le:", 3) == 0) op = GOAL_OP_LE;
    else return false;
    const char *p = s + 3;
    char *end = NULL;
    unsigned long addr = strtoul(p, &end, 16);
    if (!end || *end != ':' || addr >= RAM_SIZE) return false;
    unsigned long val = strtoul(end + 1, &end, 16);
    if (!end || *end != '\0' || val > 0xFFul) return false;
    out->addr = (uint16_t)addr;
    out->op = op;
    out->val = (uint8_t)val;
    return true;
}

bool keep_mask_load(const char *path, KeepMask *out) {
    FILE *f = fopen(path, "rb");
    if (!f) return false;
    size_t got = fread(out, sizeof(KeepMask), 1, f);
    fclose(f);
    return got == 1;
}

bool keep_mask_save(const char *path, const KeepMask *km) {
    FILE *f = fopen(path, "wb");
    if (!f) return false;
    size_t put = fwrite(km, sizeof(KeepMask), 1, f);
    fclose(f);
    return put == 1;
}

bool watch_list_load(const char *path, WatchList *out) {
    memset(out, 0, sizeof(*out));
    FILE *f = fopen(path, "r");
    if (!f) return false;
    char line[256];
    while (fgets(line, sizeof(line), f)) {
        char *p = line;
        while (*p == ' ' || *p == '\t') p++;
        if (*p == '\0' || *p == '\n' || *p == '\r' || *p == '#') continue;
        if (*p == '$') p++;
        unsigned v = 0;
        if (sscanf(p, "%x", &v) == 1 && v < RAM_SIZE && out->len < WATCH_MAX_ADDRS) {
            out->addr[out->len++] = (uint16_t)v;
        }
    }
    fclose(f);
    return true;
}

void watch_list_print_abs(const WatchList *w, const AbsState *st) {
    for (uint32_t i = 0; i < w->len; i++) {
        uint16_t a = w->addr[i];
        printf(" $%04X=%02X/%02X", a, st->ram_val.b[a], st->ram_mask.b[a]);
    }
}

void watch_list_print_ram(const WatchList *w, const uint8_t *ram) {
    for (uint32_t i = 0; i < w->len; i++) {
        uint16_t a = w->addr[i];
        printf(" $%04X=%02X", a, ram[a]);
    }
}

/* ---- Local step-pad loader (same RLDUTSBA format) ---- */
typedef struct {
    uint8_t pad0;
    uint8_t pad1;
} CgPadFrame;

static bool cg_parse_pad8(const char *s, uint8_t *out) {
    static const char C[8] = { 'R','L','D','U','T','S','B','A' };
    static const uint8_t B[8] = { 0x80u,0x40u,0x20u,0x10u,0x08u,0x04u,0x02u,0x01u };
    uint8_t v = 0;
    for (int i = 0; i < 8; i++) {
        if (s[i] == C[i]) v |= B[i];
        else if (s[i] != '.') return false;
    }
    *out = v;
    return true;
}

static bool cg_load_pad(const char *path, CgPadFrame **out_frames, size_t *out_len) {
    *out_frames = NULL;
    *out_len = 0;
    FILE *f = fopen(path, "r");
    if (!f) return false;
    size_t cap = 1024, len = 0;
    CgPadFrame *arr = (CgPadFrame *)malloc(cap * sizeof(CgPadFrame));
    if (!arr) { fclose(f); return false; }
    char line[256];
    while (fgets(line, sizeof(line), f)) {
        if (line[0] == '#') continue;
        size_t n = strlen(line);
        while (n > 0 && (line[n - 1] == '\n' || line[n - 1] == '\r')) line[--n] = '\0';
        if (n < 8) continue;
        CgPadFrame fr = { 0, 0 };
        if (!cg_parse_pad8(line, &fr.pad0)) { free(arr); fclose(f); return false; }
        if (n >= 17 && line[8] == '|') {
            if (!cg_parse_pad8(line + 9, &fr.pad1)) { free(arr); fclose(f); return false; }
        }
        if (len >= cap) {
            cap *= 2u;
            CgPadFrame *p = (CgPadFrame *)realloc(arr, cap * sizeof(CgPadFrame));
            if (!p) { free(arr); fclose(f); return false; }
            arr = p;
        }
        arr[len++] = fr;
    }
    fclose(f);
    *out_frames = arr;
    *out_len = len;
    return true;
}

/* ---- Certificate generator worklist graph ---- */
typedef struct {
    uint32_t to;
    uint8_t  cost;
    uint8_t  _pad[3];
} GenEdge;

typedef struct {
    AbsState st;
    uint8_t  phase;
    uint8_t  expanded;
    uint8_t  goal_at_state;
    uint8_t  hit_goal_mid_c0;
    uint8_t  hit_goal_mid_c1;
    uint8_t  is_terminal_stop;
    uint16_t depth;
    uint32_t h;
    uint32_t edge_off;
    uint32_t edge_cnt;
    uint64_t hash;
} GenNode;

typedef struct {
    GenNode *nodes;
    uint32_t n_nodes;
    uint32_t cap_nodes;

    GenEdge *edges;
    uint32_t n_edges;
    uint32_t cap_edges;

    /* Hash table for fast exact-match lookup (open addressing). */
    int32_t *htab;
    uint32_t hcap;
} GenGraph;

static void gg_init(GenGraph *g) {
    memset(g, 0, sizeof(*g));
    g->hcap = 4096u;
    g->htab = (int32_t *)malloc(g->hcap * sizeof(int32_t));
    for (uint32_t i = 0; i < g->hcap; i++) g->htab[i] = -1;
}

static void gg_free(GenGraph *g) {
    free(g->nodes);
    free(g->edges);
    free(g->htab);
    memset(g, 0, sizeof(*g));
}

static void gg_rehash(GenGraph *g) {
    uint32_t ncap = g->hcap * 2u;
    int32_t *nt = (int32_t *)malloc(ncap * sizeof(int32_t));
    for (uint32_t i = 0; i < ncap; i++) nt[i] = -1;
    uint32_t mask = ncap - 1u;
    for (uint32_t i = 0; i < g->n_nodes; i++) {
        uint64_t h = g->nodes[i].hash ^ ((uint64_t)g->nodes[i].phase * 0x9E3779B97F4A7C15ull);
        uint32_t slot = (uint32_t)(h & mask);
        while (nt[slot] != -1) slot = (slot + 1u) & mask;
        nt[slot] = (int32_t)i;
    }
    free(g->htab);
    g->htab = nt;
    g->hcap = ncap;
}

static int32_t gg_find_covering(const GenGraph *g, const AbsState *st, uint8_t phase, bool exact_only) {
    uint64_t h = state_hash(st) ^ ((uint64_t)phase * 0x9E3779B97F4A7C15ull);
    uint32_t mask = g->hcap - 1u;
    uint32_t slot = (uint32_t)(h & mask);
    while (g->htab[slot] != -1) {
        int32_t idx = g->htab[slot];
        if (g->nodes[idx].phase == phase && state_eq(st, &g->nodes[idx].st)) {
            return idx;
        }
        slot = (slot + 1u) & mask;
    }
    if (exact_only) return -1;
    /* Check subsumption against non-Top nodes of the same phase (capped linear scan for small graphs). */
    if (g->n_nodes <= 4096u) {
        for (uint32_t i = 0; i < g->n_nodes; i++) {
            if (g->nodes[i].st.is_top) continue;
            if (g->nodes[i].phase == phase && state_subset(st, &g->nodes[i].st)) {
                return (int32_t)i;
            }
        }
    }
    return -1;
}

static uint32_t gg_add_node(GenGraph *g, const AbsState *st, uint8_t phase, uint16_t depth, const GoalSpec *goal) {
    if (g->n_nodes >= g->cap_nodes) {
        uint32_t ncap = g->cap_nodes ? g->cap_nodes * 2u : 256u;
        g->nodes = (GenNode *)realloc(g->nodes, (size_t)ncap * sizeof(GenNode));
        g->cap_nodes = ncap;
    }
    if (g->n_nodes * 2u >= g->hcap) gg_rehash(g);
    uint32_t idx = g->n_nodes++;
    GenNode *nd = &g->nodes[idx];
    memset(nd, 0, sizeof(*nd));
    nd->st = *st;
    state_zero_pad(&nd->st);
    nd->phase = phase;
    nd->depth = depth;
    nd->goal_at_state = goal_may_hold(&nd->st, goal) ? 1u : 0u;
    nd->hash = state_hash(&nd->st);

    uint64_t h = nd->hash ^ ((uint64_t)phase * 0x9E3779B97F4A7C15ull);
    uint32_t mask = g->hcap - 1u;
    uint32_t slot = (uint32_t)(h & mask);
    while (g->htab[slot] != -1) slot = (slot + 1u) & mask;
    g->htab[slot] = (int32_t)idx;
    return idx;
}

static void gg_add_edge(GenGraph *g, uint32_t from, uint32_t to, uint8_t cost) {
    if (g->n_edges >= g->cap_edges) {
        uint32_t ncap = g->cap_edges ? g->cap_edges * 2u : 512u;
        g->edges = (GenEdge *)realloc(g->edges, (size_t)ncap * sizeof(GenEdge));
        g->cap_edges = ncap;
    }
    g->edges[g->n_edges].to = to;
    g->edges[g->n_edges].cost = cost;
    g->edges[g->n_edges]._pad[0] = g->edges[g->n_edges]._pad[1] = g->edges[g->n_edges]._pad[2] = 0;
    g->n_edges++;
    g->nodes[from].edge_cnt++;
}

typedef struct {
    Ab       pad0;
    Ab       pad1;
    uint8_t  cost;
    uint8_t  next_phase;
} GenCube;

static int gen_input_cubes(uint32_t clock_mode, uint8_t phase, GenCube cubes[3]) {
    if (clock_mode == CERT_CLOCK_ALL_STEPS) {
        cubes[0].pad0 = ab_top();
        cubes[0].pad1 = ab_top();
        cubes[0].cost = 1u;
        cubes[0].next_phase = 0u;
        return 1;
    }
    if (phase == 0u) {
        cubes[0].pad0 = ab_from_kb(0x00u, 0x08u);
        cubes[0].pad1 = ab_from_kb(0x00u, 0x08u);
        cubes[0].cost = 0u;
        cubes[0].next_phase = 0u;

        cubes[1].pad0 = ab_top();
        cubes[1].pad1 = ab_top();
        cubes[1].cost = 1u;
        cubes[1].next_phase = 1u;
        return 2;
    }
    cubes[0].pad0 = ab_top();
    cubes[0].pad1 = ab_top();
    cubes[0].cost = 1u;
    cubes[0].next_phase = 1u;
    return 1;
}

int cmd_gen_cert(int argc, char **argv) {
    const char *rom_path = NULL;
    const char *out_path = NULL;
    const char *keep_path = NULL;
    uint32_t clock_mode = CERT_CLOCK_ALL_STEPS;
    uint32_t max_members = 20000u;
    uint32_t max_depth = 500u;
    double max_seconds = 300.0;
    bool join_layer = false;
    bool no_start_only = false;
    bool intra_join = false;
    GoalSpec goal;
    memset(&goal, 0, sizeof(goal));

    for (int i = 0; i < argc; i++) {
        if (strcmp(argv[i], "--rom") == 0 && i + 1 < argc) rom_path = argv[++i];
        else if (strcmp(argv[i], "--out") == 0 && i + 1 < argc) out_path = argv[++i];
        else if (strcmp(argv[i], "--keep") == 0 && i + 1 < argc) keep_path = argv[++i];
        else if (strcmp(argv[i], "--clock") == 0 && i + 1 < argc) {
            i++;
            if (strcmp(argv[i], "start") == 0) clock_mode = CERT_CLOCK_AFTER_START;
            else clock_mode = CERT_CLOCK_ALL_STEPS;
        }
        else if (strcmp(argv[i], "--goal") == 0 && i + 1 < argc) {
            if (goal.n_clauses >= GOAL_MAX_CLAUSES ||
                !parse_goal_clause(argv[i + 1], &goal.clauses[goal.n_clauses])) {
                fprintf(stderr, "invalid --goal clause: %s\n", argv[i + 1]);
                return 2;
            }
            goal.n_clauses++;
            i++;
        }
        else if (strcmp(argv[i], "--max-members") == 0 && i + 1 < argc) max_members = (uint32_t)strtoul(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--max-depth") == 0 && i + 1 < argc) max_depth = (uint32_t)strtoul(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--max-seconds") == 0 && i + 1 < argc) max_seconds = atof(argv[++i]);
        else if (strcmp(argv[i], "--join-layer") == 0) join_layer = true;
        else if (strcmp(argv[i], "--no-start-only") == 0) no_start_only = true;
        else if (strcmp(argv[i], "--intra-join") == 0) intra_join = true;
    }
    if (!rom_path || !out_path || goal.n_clauses == 0u) {
        fprintf(stderr, "usage: lift_abs gen-cert --rom ROM --goal OP:ADDR:VAL --out CERT [--clock all|start] [--keep FILE] [--max-members N] [--max-depth D] [--join-layer]\n");
        return 2;
    }

    double t0 = cg_wall_s();
    NromRom rom;
    char err[256];
    if (!rom_load_file(rom_path, &rom, err, sizeof(err))) {
        fprintf(stderr, "rom error: %s\n", err);
        return 1;
    }

    KeepMask keep;
    keep_mask_all(&keep);
    bool use_keep = false;
    if (keep_path) {
        if (!keep_mask_load(keep_path, &keep)) {
            fprintf(stderr, "cannot load keep mask: %s\n", keep_path);
            return 1;
        }
        use_keep = true;
    }

    StepConfig cfg = step_config_default();
    cfg.goal = &goal;
    cfg.intra_join = intra_join;
    StepDiag diag;
    step_diag_init(&diag);
    StepResult sres;
    step_result_init(&sres);

    uint32_t prem_nmi = 0;
    if (!abs_run_reset(&rom, 0x00u, &cfg, &sres, &diag, &prem_nmi)) {
        fprintf(stderr, "reset failed: gave_up=%d:%s unsafe=%d:%s @ $%04X\n",
                sres.gave_up, giveup_reason_name(sres.giveup_reason),
                sres.has_unsafe, unsafe_reason_name(sres.unsafe_reason),
                sres.has_unsafe ? sres.unsafe_pc : sres.giveup_pc);
        step_result_free(&sres);
        return 1;
    }

    bool reset_hit_goal_mid = sres.may_hit_goal_mid_step;

    GenGraph g;
    gg_init(&g);

    /* Member 0: Top (h = 0). */
    AbsState top_st;
    state_set_top(&top_st);
    uint32_t top_id = gg_add_node(&g, &top_st, 0u, 0u, &goal);
    g.nodes[top_id].expanded = 1u;

    /* Add every post-reset exit (idle loop + any premature NMI boundaries) as phase-0 init nodes. */
    uint32_t init_ids[64];
    uint32_t n_init = 0u;
    for (uint32_t e = 0; e < sres.n_exits && n_init < 64u; e++) {
        AbsState ist = sres.exits[e];
        if (use_keep) state_apply_keep(&ist, &keep);
        init_ids[n_init++] = gg_add_node(&g, &ist, 0u, 0u, &goal);
    }
    uint32_t init_id = (n_init > 0u) ? init_ids[0] : top_id;

    /* BFS expansion queue. */
    uint32_t q_head = 1u; /* start from init_id */
    uint32_t expanded_count = 0u;
    uint32_t unsafe_hits = 0u;
    uint32_t giveup_hits = 0u;
    bool hit_limit = false;

    while (q_head < g.n_nodes) {
        if (cg_wall_s() - t0 > max_seconds) {
            hit_limit = true;
            break;
        }
        uint32_t cur_id = q_head++;
        GenNode *cur = &g.nodes[cur_id];
        if (cur->expanded) continue;
        cur->expanded = 1u;
        if (cur->st.is_top || cur->goal_at_state) continue;
        if (cur->depth >= max_depth) {
            cur->edge_off = g.n_edges;
            gg_add_edge(&g, cur_id, top_id, 1u);
            cur->is_terminal_stop = 1u;
            continue;
        }

        /* Save state copy before gg_add_node can realloc g.nodes! */
        AbsState cur_st = cur->st;
        uint8_t cur_phase = cur->phase;
        uint16_t cur_depth = cur->depth;

        GenCube cubes[3];
        int n_cubes = gen_input_cubes(clock_mode, cur_phase, cubes);
        if (no_start_only && clock_mode == CERT_CLOCK_AFTER_START && cur_phase == 0u) {
            n_cubes = 1; /* only explore Start=0 closure */
        }

        /* Collect successors across cubes before adding edges (so edge_off is contiguous). */
        uint32_t succ_ids[1024];
        uint8_t  succ_costs[1024];
        uint32_t n_succ = 0u;
        bool mid_c0 = false, mid_c1 = false;
        bool failed_step = false;

        for (int ci = 0; ci < n_cubes; ci++) {
            abs_step_nmi(&rom, &cur_st, cubes[ci].pad0, cubes[ci].pad1,
                         use_keep ? &keep : NULL, &cfg, &sres, &diag);
            expanded_count++;
            if (sres.has_unsafe) {
                unsafe_hits++;
                failed_step = true;
                break;
            }
            if (sres.gave_up) {
                giveup_hits++;
                failed_step = true;
                break;
            }
            if (sres.may_hit_goal_mid_step) {
                if (cubes[ci].cost == 0u) mid_c0 = true;
                else mid_c1 = true;
            }

            /* Optionally join all non-goal exits from this step into 1 state if requested. */
            if (join_layer && sres.n_exits > 1u) {
                AbsState acc;
                bool has_acc = false;
                for (uint32_t e = 0; e < sres.n_exits; e++) {
                    if (goal_may_hold(&sres.exits[e], &goal)) {
                        if (n_succ < 1024u) {
                            succ_ids[n_succ] = top_id;
                            succ_costs[n_succ] = cubes[ci].cost;
                            n_succ++;
                        }
                    } else if (!has_acc) {
                        acc = sres.exits[e];
                        has_acc = true;
                    } else {
                        AbsState tmp;
                        state_join(&tmp, &acc, &sres.exits[e]);
                        acc = tmp;
                    }
                }
                if (has_acc) {
                    int32_t nid = gg_find_covering(&g, &acc, cubes[ci].next_phase, false);
                    if (nid < 0) {
                        if (g.n_nodes >= max_members) { hit_limit = true; nid = (int32_t)top_id; }
                        else nid = (int32_t)gg_add_node(&g, &acc, cubes[ci].next_phase, (uint16_t)(cur_depth + 1u), &goal);
                    }
                    if (n_succ < 1024u) {
                        succ_ids[n_succ] = (uint32_t)nid;
                        succ_costs[n_succ] = cubes[ci].cost;
                        n_succ++;
                    }
                }
            } else {
                for (uint32_t e = 0; e < sres.n_exits; e++) {
                    uint32_t nid;
                    if (goal_may_hold(&sres.exits[e], &goal)) {
                        nid = top_id;
                    } else {
                        int32_t f = gg_find_covering(&g, &sres.exits[e], cubes[ci].next_phase, false);
                        if (f >= 0) {
                            nid = (uint32_t)f;
                        } else if (g.n_nodes >= max_members) {
                            hit_limit = true;
                            nid = top_id;
                        } else {
                            nid = gg_add_node(&g, &sres.exits[e], cubes[ci].next_phase, (uint16_t)(cur_depth + 1u), &goal);
                        }
                    }
                    if (n_succ < 1024u) {
                        succ_ids[n_succ] = nid;
                        succ_costs[n_succ] = cubes[ci].cost;
                        n_succ++;
                    }
                }
            }
        }

        g.nodes[cur_id].hit_goal_mid_c0 = mid_c0 ? 1u : 0u;
        g.nodes[cur_id].hit_goal_mid_c1 = mid_c1 ? 1u : 0u;
        g.nodes[cur_id].edge_off = g.n_edges;
        if (failed_step) {
            /* Mark as h=0 (cannot certify step past unsafe/give-up). */
            g.nodes[cur_id].goal_at_state = 1u;
        } else {
            for (uint32_t k = 0; k < n_succ; k++) {
                gg_add_edge(&g, cur_id, succ_ids[k], succ_costs[k]);
            }
        }
    }

    /* Backward fixed-point computation of maximum valid h(a) (Bellman-Ford relaxation). */
    const uint32_t INF_H = 1000000u;
    for (uint32_t i = 0; i < g.n_nodes; i++) {
        if (g.nodes[i].st.is_top || g.nodes[i].goal_at_state || !g.nodes[i].expanded || g.nodes[i].is_terminal_stop) {
            g.nodes[i].h = 0u;
        } else {
            g.nodes[i].h = INF_H;
            if (g.nodes[i].hit_goal_mid_c0) g.nodes[i].h = 0u;
            else if (g.nodes[i].hit_goal_mid_c1 && g.nodes[i].h > 1u) g.nodes[i].h = 1u;
        }
    }
    bool changed = true;
    uint32_t relax_iters = 0;
    while (changed && relax_iters < g.n_nodes + 16u) {
        changed = false;
        relax_iters++;
        for (uint32_t i = 0; i < g.n_nodes; i++) {
            if (g.nodes[i].h == 0u) continue;
            uint32_t off = g.nodes[i].edge_off;
            uint32_t cnt = g.nodes[i].edge_cnt;
            uint32_t best = g.nodes[i].h;
            for (uint32_t e = 0; e < cnt; e++) {
                uint32_t to = g.edges[off + e].to;
                uint32_t c  = g.edges[off + e].cost;
                uint32_t cand = (g.nodes[to].h >= INF_H) ? INF_H : (g.nodes[to].h + c);
                if (cand < best) best = cand;
            }
            if (best < g.nodes[i].h) {
                g.nodes[i].h = best;
                changed = true;
            }
        }
    }

    uint32_t bound_T = INF_H;
    for (uint32_t e = 0; e < n_init; e++) {
        if (g.nodes[init_ids[e]].h < bound_T) bound_T = g.nodes[init_ids[e]].h;
    }
    if (reset_hit_goal_mid) bound_T = 0u;
    bool goal_unreachable = (bound_T >= INF_H);
    if (goal_unreachable) {
        /* Cap at a large finite number so condition 2 holds trivially (h <= h + 0 or h + 1). */
        for (uint32_t i = 0; i < g.n_nodes; i++) {
            if (g.nodes[i].h >= INF_H) g.nodes[i].h = 100000u;
        }
        bound_T = 100000u;
    }

    /* Compact certificate: emit Top (h=0) plus all nodes with h > 0 (since Top covers h=0!). */
    uint32_t n_out = 1u; /* Top at index 0 */
    uint32_t out_init_idx = 0u;
    for (uint32_t i = 1; i < g.n_nodes; i++) {
        if (g.nodes[i].h > 0u) n_out++;
    }
    AbsCertRecord *recs = (AbsCertRecord *)calloc(n_out, sizeof(AbsCertRecord));
    recs[0].state = top_st;
    recs[0].h = 0u;
    recs[0].phase = (clock_mode == CERT_CLOCK_AFTER_START) ? 1u : 0u;
    uint32_t wi = 1u;
    for (uint32_t i = 1; i < g.n_nodes; i++) {
        if (g.nodes[i].h > 0u) {
            recs[wi].state = g.nodes[i].st;
            state_zero_pad(&recs[wi].state);
            recs[wi].h = g.nodes[i].h;
            recs[wi].phase = g.nodes[i].phase;
            if (i == init_id) out_init_idx = wi;
            wi++;
        }
    }

    AbsCertHeader hdr;
    memset(&hdr, 0, sizeof(hdr));
    memcpy(hdr.magic, ABS_CERT_MAGIC, ABS_CERT_MAGIC_LEN);
    hdr.version = ABS_CERT_VERSION;
    hdr.bound_T = bound_T;
    hdr.n_members = n_out;
    hdr.init_index = out_init_idx;
    hdr.clock_mode = clock_mode;
    hdr.ram_fill = 0x00u;
    memcpy(hdr.rom_sha1, rom.sha1, 20);
    memcpy(hdr.prg_sha1, rom.prg_sha1, 20);
    hdr.read_limit = cfg.read_limit;
    hdr.write_limit = cfg.write_limit;
    hdr.jump_limit = cfg.jump_limit;
    hdr.max_paths = cfg.max_paths;
    hdr.max_instrs = cfg.max_instrs;
    hdr.max_exits = cfg.max_exits;
    hdr.max_total_instrs = cfg.max_total_instrs;
    hdr.goal = goal;
    hdr.intra_join = cfg.intra_join ? 1u : 0u;
    hdr.join_key = cfg.join_key;
    hdr.keep = keep;

    if (!cert_write_file(out_path, &hdr, recs, err, sizeof(err))) {
        fprintf(stderr, "write error: %s\n", err);
        free(recs);
        gg_free(&g);
        step_result_free(&sres);
        return 1;
    }

    double secs = cg_wall_s() - t0;
    printf("GEN_CERT_DONE bound=%u unreachable=%d members=%u (total_explored=%u) steps=%u unsafes=%u giveups=%u hit_limit=%d time=%.3fs out=%s\n",
           bound_T, goal_unreachable ? 1 : 0, n_out, g.n_nodes,
           expanded_count, unsafe_hits, giveup_hits, hit_limit ? 1 : 0, secs, out_path);

    free(recs);
    gg_free(&g);
    step_result_free(&sres);
    return 0;
}

/* ---- Abstract BFS from a concrete step boundary of a run (per-step frontier growth) ---- */
typedef struct {
    AbsState *arr;
    uint32_t  len;
    uint32_t  cap;
    int32_t  *htab;
    uint32_t  hcap;
} LayerSet;

static void ls_init(LayerSet *ls) {
    memset(ls, 0, sizeof(*ls));
    ls->hcap = 4096u;
    ls->htab = (int32_t *)malloc(ls->hcap * sizeof(int32_t));
    for (uint32_t i = 0; i < ls->hcap; i++) ls->htab[i] = -1;
}

static void ls_free(LayerSet *ls) {
    free(ls->arr);
    free(ls->htab);
    memset(ls, 0, sizeof(*ls));
}

static void ls_rehash(LayerSet *ls) {
    uint32_t ncap = ls->hcap * 2u;
    int32_t *nt = (int32_t *)malloc(ncap * sizeof(int32_t));
    for (uint32_t i = 0; i < ncap; i++) nt[i] = -1;
    uint32_t mask = ncap - 1u;
    for (uint32_t i = 0; i < ls->len; i++) {
        uint32_t slot = (uint32_t)(state_hash(&ls->arr[i]) & mask);
        while (nt[slot] != -1) slot = (slot + 1u) & mask;
        nt[slot] = (int32_t)i;
    }
    free(ls->htab);
    ls->htab = nt;
    ls->hcap = ncap;
}

static bool ls_insert(LayerSet *ls, const AbsState *st) {
    uint64_t h = state_hash(st);
    uint32_t mask = ls->hcap - 1u;
    uint32_t slot = (uint32_t)(h & mask);
    while (ls->htab[slot] != -1) {
        if (state_eq(st, &ls->arr[ls->htab[slot]])) return false;
        slot = (slot + 1u) & mask;
    }
    /* Subsumption check when layer is small. */
    if (ls->len <= 512u) {
        for (uint32_t i = 0; i < ls->len; i++) {
            if (state_subset(st, &ls->arr[i])) return false;
        }
    }
    if (ls->len >= ls->cap) {
        uint32_t ncap = ls->cap ? ls->cap * 2u : 256u;
        ls->arr = (AbsState *)realloc(ls->arr, (size_t)ncap * sizeof(AbsState));
        ls->cap = ncap;
    }
    if (ls->len * 2u >= ls->hcap) {
        ls_rehash(ls);
        mask = ls->hcap - 1u;
        slot = (uint32_t)(h & mask);
        while (ls->htab[slot] != -1) slot = (slot + 1u) & mask;
    }
    uint32_t idx = ls->len++;
    ls->arr[idx] = *st;
    state_zero_pad(&ls->arr[idx]);
    ls->htab[slot] = (int32_t)idx;
    return true;
}

static int cmp_diag_desc(const void *a, const void *b) {
    const DiagEntry *da = (const DiagEntry *)a;
    const DiagEntry *db = (const DiagEntry *)b;
    if (db->spawned != da->spawned) return (db->spawned > da->spawned) ? 1 : -1;
    if (db->count != da->count) return (db->count > da->count) ? 1 : -1;
    return 0;
}

int cmd_bfs_abs(int argc, char **argv) {
    const char *rom_path = NULL;
    const char *step_pad_path = NULL;
    const char *keep_path = NULL;
    const char *watch_path = NULL;
    uint32_t start_step = 0u;
    uint32_t max_depth = 12u;
    uint32_t max_states = 50000u;
    double max_seconds = 120.0;
    bool pad1_only = false;

    for (int i = 0; i < argc; i++) {
        if (strcmp(argv[i], "--rom") == 0 && i + 1 < argc) rom_path = argv[++i];
        else if (strcmp(argv[i], "--step-pad") == 0 && i + 1 < argc) step_pad_path = argv[++i];
        else if (strcmp(argv[i], "--keep") == 0 && i + 1 < argc) keep_path = argv[++i];
        else if (strcmp(argv[i], "--watch") == 0 && i + 1 < argc) watch_path = argv[++i];
        else if (strcmp(argv[i], "--start-step") == 0 && i + 1 < argc) start_step = (uint32_t)strtoul(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--max-depth") == 0 && i + 1 < argc) max_depth = (uint32_t)strtoul(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--max-states") == 0 && i + 1 < argc) max_states = (uint32_t)strtoul(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--max-seconds") == 0 && i + 1 < argc) max_seconds = atof(argv[++i]);
        else if (strcmp(argv[i], "--pad1-only") == 0) pad1_only = true;
    }
    if (!rom_path || !step_pad_path) {
        fprintf(stderr, "usage: lift_abs bfs-abs --rom ROM --step-pad STEP_PAD --start-step S [--keep FILE] [--max-depth D] [--max-states M] [--max-seconds T]\n");
        return 2;
    }

    NromRom rom;
    char err[256];
    if (!rom_load_file(rom_path, &rom, err, sizeof(err))) {
        fprintf(stderr, "rom error: %s\n", err);
        return 1;
    }
    LiftRom lrom;
    if (lift_load_rom(rom_path, &lrom, err, sizeof(err)) != 0) {
        fprintf(stderr, "exact rom error: %s\n", err);
        return 1;
    }
    CgPadFrame *pads = NULL;
    size_t n_pads = 0;
    if (!cg_load_pad(step_pad_path, &pads, &n_pads) || start_step > n_pads) {
        fprintf(stderr, "cannot load step-pad or start_step %u > %zu\n", start_step, n_pads);
        free(pads);
        return 1;
    }

    KeepMask keep;
    keep_mask_all(&keep);
    bool use_keep = false;
    if (keep_path) {
        if (!keep_mask_load(keep_path, &keep)) {
            fprintf(stderr, "cannot load keep mask: %s\n", keep_path);
            free(pads);
            return 1;
        }
        use_keep = true;
    }

    /* Advance exact machine to `start_step`. */
    LiftConfig lcfg = lift_default_config();
    LiftState lst;
    if (lift_init(&lrom, &lcfg, &lst, NULL) != LIFT_OK) {
        fprintf(stderr, "exact init failed\n");
        free(pads);
        return 1;
    }
    for (uint32_t s = 0; s < start_step; s++) {
        if (lift_step(&lrom, &lcfg, &lst, pads[s].pad0, pads[s].pad1, NULL) != LIFT_OK) {
            fprintf(stderr, "exact step %u failed\n", s);
            free(pads);
            return 1;
        }
    }
    free(pads);

    /* Convert exact LiftState to AbsState and apply KeepMask. */
    AbsState root;
    memset(&root, 0, sizeof(root));
    state_set_concrete_ram(&root, lst.ram);
    root.pc = lst.pc;
    root.a = ab_const(lst.a);
    root.x = ab_const(lst.x);
    root.y = ab_const(lst.y);
    root.s = ab_const(lst.s);
    root.p = ab_const(lst.p);
    root.shift[0] = ab_const(lst.shift[0]);
    root.shift[1] = ab_const(lst.shift[1]);
    root.strobe = lst.strobe ? AF_1 : AF_0;
    if (use_keep) state_apply_keep(&root, &keep);

    WatchList watch;
    memset(&watch, 0, sizeof(watch));
    if (watch_path && !watch_list_load(watch_path, &watch)) {
        fprintf(stderr, "cannot load watch list: %s\n", watch_path);
        free(pads);
        return 1;
    }

    printf("BFS-ABS start_step=%u keep=%s", start_step, use_keep ? keep_path : "ALL");
    if (watch.len > 0u) {
        printf(" [");
        watch_list_print_ram(&watch, lst.ram);
        printf(" ]");
    }
    printf("\n");
    printf("| Depth | States | Growth | Raw exits | Giveups | Unsafes | Elapsed (s) |\n");
    printf("|---:|---:|---:|---:|---:|---:|---:|\n");

    StepConfig cfg = step_config_default();
    cfg.track_forks = true;
    StepDiag diag;
    step_diag_init(&diag);
    StepResult sres;
    step_result_init(&sres);

    LayerSet cur, nxt;
    ls_init(&cur);
    ls_insert(&cur, &root);

    double t0 = cg_wall_s();
    printf("| 0 | 1 | — | 1 | 0 | 0 | 0.000 |\n");

    Ab in_p0 = ab_top();
    Ab in_p1 = pad1_only ? ab_const(0u) : ab_top();

    bool stopped = false;
    for (uint32_t d = 1; d <= max_depth && !stopped; d++) {
        ls_init(&nxt);
        uint64_t raw_exits = 0, giveups = 0, unsafes = 0;
        for (uint32_t i = 0; i < cur.len; i++) {
            if (cg_wall_s() - t0 > max_seconds) {
                stopped = true;
                break;
            }
            abs_step_nmi(&rom, &cur.arr[i], in_p0, in_p1,
                         use_keep ? &keep : NULL, &cfg, &sres, &diag);
            if (sres.has_unsafe) {
                unsafes++;
                continue;
            }
            if (sres.gave_up) {
                giveups++;
                continue;
            }
            raw_exits += sres.n_exits;
            for (uint32_t e = 0; e < sres.n_exits; e++) {
                ls_insert(&nxt, &sres.exits[e]);
                if (nxt.len >= max_states) {
                    stopped = true;
                    break;
                }
            }
            if (stopped) break;
        }
        double el = cg_wall_s() - t0;
        double ratio = cur.len ? (double)nxt.len / (double)cur.len : 0.0;
        printf("| %u | %u%s | %.2fx | %llu | %llu | %llu | %.3f |\n",
               d, nxt.len, stopped ? "+" : "", ratio,
               (unsigned long long)raw_exits, (unsigned long long)giveups,
               (unsigned long long)unsafes, el);
        ls_free(&cur);
        cur = nxt;
        if (cur.len == 0u) break;
    }
    ls_free(&cur);

    /* Print top multiplying forks, giveups, and unsafes! */
    if (diag.n_forks > 0) {
        qsort(diag.forks, diag.n_forks, sizeof(DiagEntry), cmp_diag_desc);
        printf("\nTop forks (total=%llu):\n", (unsigned long long)diag.total_forks);
        uint32_t topn = diag.n_forks < 15u ? diag.n_forks : 15u;
        for (uint32_t i = 0; i < topn; i++) {
            const DiagEntry *e = &diag.forks[i];
            printf("  PC=$%04X op=$%02X kind=%u src_ram=$%04X val=%02X/%02X count=%llu spawned=%llu\n",
                   e->pc, e->opcode, e->reason, e->sample_addr, e->sample_val, e->sample_mask,
                   (unsigned long long)e->count, (unsigned long long)e->spawned);
        }
    }
    if (diag.n_giveups > 0) {
        qsort(diag.giveups, diag.n_giveups, sizeof(DiagEntry), cmp_diag_desc);
        printf("\nGive-ups (total=%llu):\n", (unsigned long long)diag.total_giveups);
        for (uint32_t i = 0; i < diag.n_giveups && i < 15u; i++) {
            const DiagEntry *e = &diag.giveups[i];
            printf("  PC=$%04X op=$%02X reason=%s src_ram=$%04X val=%02X/%02X count=%llu\n",
                   e->pc, e->opcode, giveup_reason_name((GiveUpReason)e->reason),
                   e->sample_addr, e->sample_val, e->sample_mask, (unsigned long long)e->count);
        }
    }
    if (diag.n_unsafes > 0) {
        qsort(diag.unsafes, diag.n_unsafes, sizeof(DiagEntry), cmp_diag_desc);
        printf("\nUnsafe states (total=%llu):\n", (unsigned long long)diag.total_unsafes);
        for (uint32_t i = 0; i < diag.n_unsafes && i < 15u; i++) {
            const DiagEntry *e = &diag.unsafes[i];
            printf("  PC=$%04X op=$%02X reason=%s (%s) val=%02X/%02X count=%llu\n",
                   e->pc, e->opcode, unsafe_reason_name((UnsafeReason)e->reason),
                   side_cond_name((SideCondError)e->sub_reason),
                   e->sample_val, e->sample_mask, (unsigned long long)e->count);
        }
    }

    step_result_free(&sres);
    return 0;
}
