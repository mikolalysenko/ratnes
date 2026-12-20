/*
 * phi.h — Generic executable potential function evaluator for lifted NROM
 *         machines (tools/lift/gap).
 *
 * Reads a game-agnostic parameter file (.phi) defining:
 *   - Machine state bindings (end condition, position, velocity, grid counter,
 *     decimal countdown timer, optional enemy slot table)
 *   - Route graph nodes with byte/16-bit/position match predicates
 *   - Outgoing edges with piecewise-linear kinematic, acceleration-from-rest,
 *     two-phase turnaround, enemy-flight, timer, tally, and grid-snapping costs
 *   - Automatic shortest-path chaining (min over outgoing edges) via Bellman-Ford
 *
 * Total on all 2 KiB RAM states: any state matching end_cond evaluates to 0;
 * any unmatched state falls back to 0 (or an explicit fallback node).
 */

#ifndef LIFT_GAP_PHI_H
#define LIFT_GAP_PHI_H

#include "lifted.h"

#include <stddef.h>
#include <stdint.h>

#define PHI_MAX_NODES 2048
#define PHI_MAX_PREDS 10
#define PHI_MAX_EDGES 8
#define PHI_MAX_END_PREDS 8
#define PHI_MAX_ENTRY_BYTES 12
#define PHI_MAX_NAME 48
#define PHI_MAX_PWL_SEGS 4

typedef enum {
    PHI_PRED_EQ = 0,
    PHI_PRED_NE,
    PHI_PRED_IN,
    PHI_PRED_BIT,
    PHI_PRED_EQ16,
    PHI_PRED_PX_IN,
    PHI_PRED_SCR_IN
} PhiPredKind;

typedef struct {
    PhiPredKind kind;
    uint16_t addr;
    uint16_t addr2;
    int32_t v1;
    int32_t v2;
} PhiPred;

typedef enum {
    PHI_EDGE_CONST = 0,
    PHI_EDGE_TIMER,         /* ram[addr]*mul + add; if grid: (v==0?add:(g+1)+(v-1)*P+add) */
    PHI_EDGE_SUB_TIMER,     /* max(0, ram[addr] - target)*mul + add */
    PHI_EDGE_ADD_TIMER,     /* max(0, target - ram[addr])*mul + add */
    PHI_EDGE_SCREEN_LOAD,   /* task_addr, task_target, col_addr, col_max, add */
    PHI_EDGE_INTERIM,       /* base_steps + ((g - phase_off) mod P) */
    PHI_EDGE_TALLY,         /* game_timer_decimal + add */
    PHI_EDGE_POS_FWD,       /* forward kinematic + optional accel/loop/tally/grid */
    PHI_EDGE_POS_REV,       /* backward kinematic + optional accel/tally/grid */
    PHI_EDGE_TURNAROUND,    /* two-phase forward-to-trigger then backward-to-pipe */
    PHI_EDGE_ENEMY_FLIGHT,  /* max(player_time, enemy_flight_time) + add */
    PHI_EDGE_POS_PWL,       /* piecewise-linear forward position cost */
    PHI_EDGE_ENEMY_Y_TIMER, /* max(0, enemy_y[id] - target) + add (0 if not active) */
    PHI_EDGE_ENEMY_STIMER   /* ram[timer_base + slot(id)] grid/linear timer + add */
} PhiEdgeKind;

#define PHI_FLAG_USE_SCR   0x01u
#define PHI_FLAG_TALLY     0x02u
#define PHI_FLAG_GRID      0x04u
#define PHI_FLAG_LOOP      0x08u
#define PHI_FLAG_USE_SUB   0x10u
#define PHI_FLAG_MAX_SCR   0x20u
#define PHI_FLAG_TALLY_RAW 0x40u
#define PHI_FLAG_BUCKET    0x80u

typedef struct {
    PhiEdgeKind kind;
    int to_node;            /* -1 = END (cost 0) */
    char to_name[PHI_MAX_NAME];
    uint32_t flags;

    /* General numeric fields */
    uint16_t addr;
    uint16_t addr2;
    int32_t p1, p2, p3, p4, p5;
    int32_t vmax;           /* 1/16 px/step (e.g. 40 = 2.5 px/step) */
    int32_t amax;           /* 1/4096 px/step^2 (0 = no accel term) */
    int32_t add;            /* pre-grid fixed steps added */
    int32_t post_grid;      /* post-grid fixed steps added after H(r, g) */

    /* Optional loop unwrap (for periodic loopback areas) */
    uint16_t loop_flag_addr;
    int32_t loop_flag_val;
    int32_t loop_thresh;
    int32_t loop_shift;

    /* Optional scr coupling offset for PHI_FLAG_MAX_SCR */
    int32_t scr_target;
    int32_t scr_vmax;

    /* Optional piecewise-linear segments (PHI_EDGE_POS_PWL) */
    int n_pwl;
    int32_t pwl_x[PHI_MAX_PWL_SEGS + 1];
    int32_t pwl_v[PHI_MAX_PWL_SEGS];

    /* Optional bit-masked position bucket shift (PHI_FLAG_BUCKET, 1..8) */
    uint8_t bucket_shift;
} PhiEdge;

typedef struct {
    uint16_t addr;
    uint8_t val;
} PhiByteSet;

typedef struct {
    char name[PHI_MAX_NAME];
    PhiPred preds[PHI_MAX_PREDS];
    int n_preds;
    PhiEdge edges[PHI_MAX_EDGES];
    int n_edges;

    /* Canonical entry state for Bellman-Ford graph chaining */
    int has_entry_const;
    int32_t entry_const;
    int32_t entry_px;
    int32_t entry_scr;
    int32_t entry_v;
    int32_t entry_timer;
    int32_t entry_g;
    PhiByteSet entry_bytes[PHI_MAX_ENTRY_BYTES];
    int n_entry_bytes;

    /* Computed by phi_finalize() */
    int32_t entry_phi;

    /* Fast dispatch hint (-1 = wildcard) */
    int disp_v0;
    int disp_v1;
} PhiNode;

typedef struct {
    /* End condition (all must match -> phi == 0) */
    PhiPred end_preds[PHI_MAX_END_PREDS];
    int n_end_preds;

    /* Position / velocity / grid / timer bindings (-1 = unused) */
    int px_page_addr;
    int px_x_addr;
    int px_sub_addr;
    int scr_page_addr;
    int scr_x_addr;
    int scr_carry_addr;
    int vel_spd_addr;
    int vel_frac_addr;

    int grid_addr;
    int grid_period;
    int pause_addr;
    int freeze_addr;
    int freeze_base;

    int gt_ctrl_addr;
    int gt_period;
    int gt_digits;
    int gt_addr[3];

    /* Optional enemy table for PHI_EDGE_ENEMY_FLIGHT / PHI_EDGE_ENEMY_Y_TIMER */
    int enemy_slots;
    int enemy_flag_base;
    int enemy_id_base;
    int enemy_xpage_base;
    int enemy_xpos_base;
    int enemy_ypos_base;
    int enemy_sub_base;
    int enemy_vx_base;
    int enemy_state_base;

    /* Optional 1- or 2-byte fast dispatch addresses */
    int disp_addr0;
    int disp_addr1;

    PhiNode nodes[PHI_MAX_NODES];
    int n_nodes;

    /* Watch bitmap of every RAM byte read by phi */
    uint64_t watch_mask[32];

    /* Fast dispatch index: bucket by ram[disp_addr0] (if >= 0) */
    int *bucket_nodes[256];
    int bucket_count[256];
    int *bucket_storage;
} PhiSpec;

/* Load and finalize a .phi parameter file. Returns 0 on success, -1 on error. */
int phi_load(const char *path, PhiSpec *spec, char *err, size_t errlen);
void phi_free(PhiSpec *spec);

/* Returns 1 if ram satisfies the end condition. */
int phi_is_end(const PhiSpec *spec, const uint8_t ram[GAP_RAM_SIZE]);

/* Evaluate phi(ram) in integer steps (>= 0). Optionally returns matched node index (-1=end, -2=default). */
int32_t phi_eval(const PhiSpec *spec, const uint8_t ram[GAP_RAM_SIZE], int *node_out);

/* Lookup node index by name (-1 if not found). */
int phi_find_node(const PhiSpec *spec, const char *name);

/* Compute the exact per-byte bitmask of RAM bits read by phi_eval for node_idx
 * (node_idx == -1 for END, -2 for DEFAULT, or 0..n_nodes-1). */
void phi_node_read_mask(const PhiSpec *spec, int node_idx, uint8_t out_mask[GAP_RAM_SIZE]);

/* Compute the union of bitmasks read across all nodes (plus end predicates). */
void phi_global_read_mask(const PhiSpec *spec, uint8_t out_mask[GAP_RAM_SIZE]);

#endif /* LIFT_GAP_PHI_H */
