/*
 * phi.c — Generic executable potential function evaluator (tools/lift/gap).
 *
 * Pure ISO C11, game-agnostic: all RAM bindings, route nodes, edges, and
 * kinematic/timer parameters are loaded from a .phi configuration file.
 */

#include "phi.h"

#include <ctype.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void watch_add(PhiSpec *s, int addr) {
    if (addr < 0 || addr >= GAP_RAM_SIZE) return;
    s->watch_mask[addr >> 6] |= (1ULL << (addr & 63));
}

static int parse_hex_or_dec(const char *tok, int32_t *out) {
    if (!tok || !*tok) return -1;
    char *end = NULL;
    long v;
    if (tok[0] == '$' || (tok[0] == '0' && (tok[1] == 'x' || tok[1] == 'X'))) {
        v = strtol(tok[0] == '$' ? tok + 1 : tok + 2, &end, 16);
    } else {
        v = strtol(tok, &end, 10);
    }
    if (!end || *end != '\0') return -1;
    *out = (int32_t)v;
    return 0;
}

static int parse_addr(const char *tok, int *out) {
    if (!tok || strcmp(tok, "-") == 0 || strcmp(tok, "-1") == 0) {
        *out = -1;
        return 0;
    }
    char *end = NULL;
    const char *p = (tok[0] == '$') ? tok + 1 :
                    (tok[0] == '0' && (tok[1] == 'x' || tok[1] == 'X')) ? tok + 2 : tok;
    unsigned long v = strtoul(p, &end, 16);
    if (!end || *end != '\0' || v >= GAP_RAM_SIZE) return -1;
    *out = (int)v;
    return 0;
}

static int tokenize(char *line, char *toks[], int max_toks) {
    int n = 0;
    char *p = line;
    while (*p && n < max_toks) {
        while (*p && isspace((unsigned char)*p)) p++;
        if (!*p || *p == '#') break;
        toks[n++] = p;
        while (*p && !isspace((unsigned char)*p) && *p != '#') p++;
        if (*p == '#') { *p = '\0'; break; }
        if (*p) *p++ = '\0';
    }
    return n;
}

static inline int32_t read_px(const PhiSpec *s, const uint8_t ram[GAP_RAM_SIZE]) {
    if (s->px_x_addr < 0) return 0;
    if (s->px_page_addr < 0) return (int32_t)ram[s->px_x_addr];
    return ((int32_t)ram[s->px_page_addr] << 8) | (int32_t)ram[s->px_x_addr];
}

static inline int32_t read_scr(const PhiSpec *s, const uint8_t ram[GAP_RAM_SIZE]) {
    if (s->scr_x_addr < 0) return 0;
    if (s->scr_page_addr < 0) return (int32_t)ram[s->scr_x_addr];
    return ((int32_t)ram[s->scr_page_addr] << 8) | (int32_t)ram[s->scr_x_addr];
}

static inline int32_t read_vel_f(const PhiSpec *s, const uint8_t ram[GAP_RAM_SIZE], int dir) {
    if (s->vel_spd_addr < 0) return 0;
    int32_t v = (int8_t)ram[s->vel_spd_addr];
    int32_t fr = (s->vel_frac_addr >= 0) ? (int32_t)ram[s->vel_frac_addr] : 0;
    if (dir >= 0) {
        if (v < 0) return 0;
        return (v << 8) | fr;
    } else {
        if (v >= 0) return 255;
        /* Negative velocity stored as two's complement; MoveHorizontally uses floor(v) (away from 0),
         * so adding +255 keeps dpx_left <= mag'/16 while preserving exact +amax increments. */
        int32_t mag = ((-v) << 8) - fr + 255;
        return mag < 255 ? 255 : mag;
    }
}

static inline int32_t read_game_timer(const PhiSpec *s, const uint8_t ram[GAP_RAM_SIZE]) {
    int32_t val = 0;
    for (int i = 0; i < s->gt_digits; i++) {
        val = val * 10 + (int32_t)ram[s->gt_addr[i]];
    }
    return val;
}

static inline int eval_pred(const PhiSpec *s, const PhiPred *pr, const uint8_t ram[GAP_RAM_SIZE],
                            int32_t px, int32_t scr) {
    switch (pr->kind) {
        case PHI_PRED_EQ:     return ram[pr->addr] == (uint8_t)pr->v1;
        case PHI_PRED_NE:     return ram[pr->addr] != (uint8_t)pr->v1;
        case PHI_PRED_IN:     return ram[pr->addr] >= (uint8_t)pr->v1 && ram[pr->addr] <= (uint8_t)pr->v2;
        case PHI_PRED_BIT:    return (ram[pr->addr] & (uint8_t)pr->v1) == (uint8_t)pr->v2;
        case PHI_PRED_EQ16: {
            uint16_t w = (uint16_t)(ram[pr->addr] | ((uint16_t)ram[pr->addr2] << 8));
            return w == (uint16_t)pr->v1;
        }
        case PHI_PRED_PX_IN:  return px >= pr->v1 && px <= pr->v2;
        case PHI_PRED_SCR_IN: return scr >= pr->v1 && scr <= pr->v2;
    }
    (void)s;
    return 0;
}

/*
 * Exact time T(dist256, f0, vmax, amax) to cover dist256 (in 1/256 px)
 * starting from velocity f0 (in 1/4096 px/step, clamped to [0, vmax*256]),
 * accelerating by at most amax (1/4096 px/step^2) up to vmax (1/16 px/step).
 *
 * Satisfies T(0, f) = 0 and T(dist, f) <= 1 + T(dist - f'/16, f') for all
 * 0 <= f' <= min(f_max, f + amax).
 */
static inline double kinematic_steps(double dist256, int32_t f0, int32_t vmax, int32_t amax) {
    if (dist256 <= 0.0 || vmax <= 0) return 0.0;
    double step_max = (double)vmax * 16.0; /* 1/256 px per step */
    if (amax <= 0) {
        return dist256 / step_max;
    }
    double fmax = (double)vmax * 256.0;
    double f = (double)f0;
    if (f < 0.0) f = 0.0;
    if (f > fmax) f = fmax;
    double u = fmax - f;
    double a = (double)amax;
    double s_cap = u * (f + fmax + a) / (32.0 * a);
    double r;
    if (dist256 >= s_cap) {
        double d_acc = (u > a) ? (u * (u - a)) / (32.0 * a) : 0.0;
        r = (dist256 + d_acc) / step_max;
    } else {
        double b = 2.0 * f + a;
        double disc = b * b + 128.0 * a * dist256;
        r = (-b + sqrt(disc)) / (2.0 * a);
    }
    /* Cap by 1 px/step so zero-velocity wall ejection (+1 px/step) cannot exceed -1/step. */
    double eject_cap = dist256 / 256.0;
    return (r > eject_cap) ? eject_cap : r;
}

static inline double apply_tally(const PhiSpec *s, double r, const uint8_t ram[GAP_RAM_SIZE]) {
    if (s->gt_digits <= 0 || s->gt_period <= 0) return r;
    int32_t t_val = read_game_timer(s, ram);
    int32_t ctrl = (s->gt_ctrl_addr >= 0) ? (int32_t)ram[s->gt_ctrl_addr] : 0;
    int32_t c = (ctrl > 0) ? (ctrl - 1) : 0;
    if (c >= s->gt_period) c = s->gt_period - 1;
    double red = (r + (double)(s->gt_period - 1 - c)) / (double)s->gt_period;
    double rem_t = (double)t_val - red;
    return r + (rem_t > 0.0 ? rem_t : 0.0);
}

static inline int32_t apply_grid(const PhiSpec *s, int32_t r_int, const uint8_t ram[GAP_RAM_SIZE],
                                 int32_t post_grid) {
    if (s->grid_addr < 0 || s->grid_period <= 0) return r_int + post_grid;
    int32_t g = (int32_t)ram[s->grid_addr];
    int32_t P = s->grid_period;
    if (g >= P) g %= P;
    int32_t rem = (g - r_int) % P;
    if (rem < 0) rem += P;
    return r_int + rem + post_grid;
}

static inline int32_t apply_grid_dbl(const PhiSpec *s, double r_dbl, int32_t add,
                                     const uint8_t ram[GAP_RAM_SIZE], int32_t post_grid) {
    if (s->freeze_addr >= 0 && ram[s->freeze_addr] > 0) {
        int32_t fz = (int32_t)ram[s->freeze_addr] - s->freeze_base;
        double extra = (fz > 0) ? (0.5 * (double)fz) : 0.0;
        int32_t c = (int32_t)floor(r_dbl + extra) + add + post_grid;
        return c < 0 ? 0 : c;
    }
    int32_t r_int = (int32_t)floor(r_dbl) + add;
    if (r_int < 0) r_int = 0;
    return apply_grid(s, r_int, ram, post_grid);
}

static int32_t eval_edge(const PhiSpec *s, const PhiEdge *e, const uint8_t ram[GAP_RAM_SIZE],
                         int32_t px, int32_t scr) {
    int32_t tail = (e->to_node >= 0) ? s->nodes[e->to_node].entry_phi : 0;
    int32_t g = (s->grid_addr >= 0) ? (int32_t)ram[s->grid_addr] : 0;
    int32_t P = (s->grid_period > 0) ? s->grid_period : 1;
    if (g >= P) g %= P;

    switch (e->kind) {
        case PHI_EDGE_CONST:
            return e->add + tail;

        case PHI_EDGE_TIMER: {
            int32_t v = (int32_t)ram[e->addr];
            int32_t c;
            if (e->flags & PHI_FLAG_GRID) {
                if (v == 0) c = e->add;
                else c = (g + 1) + (v - 1) * P + e->add;
            } else {
                c = v * e->p1 + e->add;
            }
            return c + tail;
        }

        case PHI_EDGE_SUB_TIMER: {
            int32_t d = (int32_t)ram[e->addr] - e->p1;
            if (d < 0) d = 0;
            int32_t c = d * e->p2 + e->add;
            if (e->flags & PHI_FLAG_TALLY) c += read_game_timer(s, ram);
            if (e->flags & PHI_FLAG_GRID) {
                if (e->p2 != 0 && s->freeze_addr >= 0 && ram[s->freeze_addr] > 0) {
                    return c + e->post_grid + tail;
                }
                return apply_grid_dbl(s, (double)c, 0, ram, e->post_grid) + tail;
            }
            return c + tail;
        }

        case PHI_EDGE_ADD_TIMER: {
            int32_t d = e->p1 - (int32_t)ram[e->addr];
            if (d < 0) d = 0;
            int32_t c = (e->p2 > 0) ? (d * e->p2) : (e->p2 < 0 ? (d / (-e->p2)) : 0);
            c += e->add;
            if (e->flags & PHI_FLAG_TALLY) c += read_game_timer(s, ram);
            if (e->flags & PHI_FLAG_GRID) {
                if (e->p2 != 0 && s->freeze_addr >= 0 && ram[s->freeze_addr] > 0) {
                    return c + e->post_grid + tail;
                }
                return apply_grid_dbl(s, (double)c, 0, ram, e->post_grid) + tail;
            }
            return c + tail;
        }

        case PHI_EDGE_SCREEN_LOAD: {
            int32_t t = (int32_t)ram[e->addr];
            int32_t col = (int32_t)ram[e->addr2];
            int32_t c = 0;
            if (t < e->p1) {
                int32_t pre = e->p3 - t;
                if (pre < 1) pre = 1;
                c = pre + e->p4 + e->add;
            } else if (t == e->p1) {
                c = ((col <= e->p2) ? (col + 1) : 0) + e->add;
            } else {
                int32_t rem = e->p5 - t;
                c = (rem > 0 ? rem : 0) + (e->add > 4 ? (e->add - 4) : 0);
            }
            if (e->flags & PHI_FLAG_TALLY) c += read_game_timer(s, ram);
            if (e->flags & PHI_FLAG_GRID) c = apply_grid(s, c, ram, e->post_grid);
            return c + tail;
        }

        case PHI_EDGE_INTERIM: {
            /* e->p1 = base_steps, e->p2 = phase_offset */
            int32_t rem = (g - e->p2) % P;
            if (rem < 0) rem += P;
            return e->p1 + rem + tail;
        }

        case PHI_EDGE_TALLY: {
            int32_t c = read_game_timer(s, ram) + e->add;
            if (e->flags & PHI_FLAG_GRID) return apply_grid_dbl(s, (double)c, 0, ram, e->post_grid) + tail;
            return c + tail;
        }

        case PHI_EDGE_POS_FWD: {
            if (e->flags & PHI_FLAG_BUCKET) {
                uint8_t sh = e->bucket_shift;
                uint8_t xmask = (sh >= 8u) ? 0x00u : (uint8_t)(0xFFu << sh);
                int32_t pg = (s->px_page_addr >= 0) ? (int32_t)ram[s->px_page_addr] : 0;
                int32_t xx = (s->px_x_addr >= 0) ? (int32_t)(ram[s->px_x_addr] & xmask) : 0;
                int32_t cur_px = (pg << 8) | xx;
                if (e->flags & PHI_FLAG_LOOP) {
                    if (ram[e->loop_flag_addr] == (uint8_t)e->loop_flag_val && cur_px < e->loop_thresh) {
                        cur_px += e->loop_shift;
                    }
                }
                int32_t cur_b = cur_px >> sh;
                int32_t tgt_b = e->p1 >> sh;
                double r = (tgt_b > cur_b) ? (double)(tgt_b - cur_b) : 0.0;
                if (e->flags & PHI_FLAG_TALLY) {
                    r = apply_tally(s, r, ram);
                } else if (e->flags & PHI_FLAG_TALLY_RAW) {
                    r += (double)read_game_timer(s, ram);
                }
                if (e->flags & PHI_FLAG_GRID) return apply_grid_dbl(s, r, e->add, ram, e->post_grid) + tail;
                int32_t c = (int32_t)floor(r) + e->add;
                if (c < 0) c = 0;
                return c + tail;
            }
            int32_t pos256;
            int32_t f0 = 0;
            if (e->flags & PHI_FLAG_USE_SCR) {
                int32_t cur_scr = scr;
                int32_t sub = ((e->flags & PHI_FLAG_USE_SUB) && s->px_sub_addr >= 0) ? (int32_t)ram[s->px_sub_addr] : 0;
                if ((e->flags & PHI_FLAG_USE_SUB) && s->scr_carry_addr >= 0) {
                    cur_scr += (int32_t)ram[s->scr_carry_addr];
                }
                if (e->flags & PHI_FLAG_LOOP) {
                    if (ram[e->loop_flag_addr] == (uint8_t)e->loop_flag_val && cur_scr < e->loop_thresh) {
                        cur_scr += e->loop_shift;
                    }
                }
                pos256 = (cur_scr << 8) | sub;
            } else {
                int32_t cur_px = px;
                int32_t sub = ((e->flags & PHI_FLAG_USE_SUB) && s->px_sub_addr >= 0) ? (int32_t)ram[s->px_sub_addr] : 0;
                if (e->flags & PHI_FLAG_LOOP) {
                    if (ram[e->loop_flag_addr] == (uint8_t)e->loop_flag_val && cur_px < e->loop_thresh) {
                        cur_px += e->loop_shift;
                    }
                }
                pos256 = (cur_px << 8) | sub;
                f0 = read_vel_f(s, ram, +1);
            }
            double dist256 = (double)(e->p1 * 256 - pos256);
            double r;
            if (e->amax <= 0 && !(e->flags & (PHI_FLAG_TALLY | PHI_FLAG_TALLY_RAW | PHI_FLAG_MAX_SCR)) &&
                !(s->freeze_addr >= 0 && (e->flags & PHI_FLAG_GRID) && ram[s->freeze_addr] > 0)) {
                int32_t d_int = e->p1 * 256 - pos256;
                int32_t step_max = e->vmax * 16;
                int32_t steps = (d_int > 0 && step_max > 0) ? (d_int / step_max) : 0;
                int32_t c = steps + e->add;
                if (e->flags & PHI_FLAG_GRID) c = apply_grid(s, c, ram, e->post_grid);
                return c + tail;
            }
            r = kinematic_steps(dist256, f0, e->vmax, e->amax);
            if (e->flags & PHI_FLAG_MAX_SCR) {
                double d_scr = (double)(e->scr_target - scr) * 256.0;
                int32_t sv = (e->scr_vmax > 0) ? e->scr_vmax : e->vmax;
                double r_scr = kinematic_steps(d_scr, 0, sv, 0);
                if (r_scr > r) r = r_scr;
            }
            if (e->flags & PHI_FLAG_TALLY) {
                r = apply_tally(s, r, ram);
            } else if (e->flags & PHI_FLAG_TALLY_RAW) {
                r += (double)read_game_timer(s, ram);
            }
            if (e->flags & PHI_FLAG_GRID) return apply_grid_dbl(s, r, e->add, ram, e->post_grid) + tail;
            int32_t c = (int32_t)floor(r) + e->add;
            if (c < 0) c = 0;
            return c + tail;
        }

        case PHI_EDGE_POS_REV: {
            if (e->flags & PHI_FLAG_BUCKET) {
                uint8_t sh = e->bucket_shift;
                uint8_t xmask = (sh >= 8u) ? 0x00u : (uint8_t)(0xFFu << sh);
                int32_t pg = (s->px_page_addr >= 0) ? (int32_t)ram[s->px_page_addr] : 0;
                int32_t xx = (s->px_x_addr >= 0) ? (int32_t)(ram[s->px_x_addr] & xmask) : 0;
                int32_t cur_b = ((pg << 8) | xx) >> sh;
                int32_t tgt_b = e->p1 >> sh;
                double r = (cur_b > tgt_b) ? (double)(cur_b - tgt_b) : 0.0;
                if (e->flags & PHI_FLAG_TALLY) r = apply_tally(s, r, ram);
                if (e->flags & PHI_FLAG_GRID) return apply_grid_dbl(s, r, e->add, ram, e->post_grid) + tail;
                int32_t c = (int32_t)floor(r) + e->add;
                if (c < 0) c = 0;
                return c + tail;
            }
            int32_t sub = ((e->flags & PHI_FLAG_USE_SUB) && s->px_sub_addr >= 0) ? (int32_t)ram[s->px_sub_addr] : 0;
            int32_t pos256 = (px << 8) | sub;
            double dist256 = (double)(pos256 - e->p1 * 256);
            int32_t f0 = read_vel_f(s, ram, -1);
            double r = kinematic_steps(dist256, f0, e->vmax, e->amax);
            if (e->flags & PHI_FLAG_TALLY) r = apply_tally(s, r, ram);
            int32_t c = (int32_t)floor(r) + e->add;
            if (c < 0) c = 0;
            if (e->flags & PHI_FLAG_GRID) c = apply_grid(s, c, ram, e->post_grid);
            return c + tail;
        }

        case PHI_EDGE_TURNAROUND: {
            /*
             * e->addr = cond_addr, e->p1 = cond_val (trigger reached when ram[addr] == p1)
             * e->p2 = trig_px, e->p3 = pipe_px, e->p4 = trig_scr (unused; folded into trig_px)
             */
            if (e->flags & PHI_FLAG_BUCKET) {
                uint8_t sh = e->bucket_shift;
                uint8_t xmask = (sh >= 8u) ? 0x00u : (uint8_t)(0xFFu << sh);
                int32_t pg = (s->px_page_addr >= 0) ? (int32_t)ram[s->px_page_addr] : 0;
                int32_t xx = (s->px_x_addr >= 0) ? (int32_t)(ram[s->px_x_addr] & xmask) : 0;
                int32_t cur_b = ((pg << 8) | xx) >> sh;
                int32_t trig_b = e->p2 >> sh;
                int32_t pipe_b = e->p3 >> sh;
                double r;
                if (ram[e->addr] != (uint8_t)e->p1) {
                    int32_t fwd = (trig_b > cur_b) ? (trig_b - cur_b) : 0;
                    int32_t bck = (trig_b > pipe_b) ? (trig_b - pipe_b) : 0;
                    r = (double)(fwd + bck);
                } else {
                    r = (cur_b > pipe_b) ? (double)(cur_b - pipe_b) : 0.0;
                }
                if (e->flags & PHI_FLAG_TALLY) r = apply_tally(s, r, ram);
                if (e->flags & PHI_FLAG_GRID) return apply_grid_dbl(s, r, e->add, ram, e->post_grid) + tail;
                int32_t c = (int32_t)floor(r) + e->add;
                if (c < 0) c = 0;
                return c + tail;
            }
            int32_t sub = ((e->flags & PHI_FLAG_USE_SUB) && s->px_sub_addr >= 0) ? (int32_t)ram[s->px_sub_addr] : 0;
            int32_t pos256 = (px << 8) | sub;
            double r;
            if (ram[e->addr] != (uint8_t)e->p1) {
                /* Phase 1: must first reach trigger, then reverse to pipe_px */
                double d_fwd = (double)(e->p2 * 256 - pos256);
                double t_fwd = kinematic_steps(d_fwd, read_vel_f(s, ram, +1), e->vmax, e->amax);
                double t_back = kinematic_steps((double)(e->p2 - e->p3) * 256.0, 0, e->vmax, e->amax);
                r = t_fwd + t_back;
            } else {
                /* Phase 2: trigger already set, reverse from px to pipe_px */
                double d_back = (double)(pos256 - e->p3 * 256);
                r = kinematic_steps(d_back, read_vel_f(s, ram, -1), e->vmax, e->amax);
            }
            if (e->flags & PHI_FLAG_TALLY) r = apply_tally(s, r, ram);
            if (e->flags & PHI_FLAG_GRID) return apply_grid_dbl(s, r, e->add, ram, e->post_grid) + tail;
            int32_t c = (int32_t)floor(r) + e->add;
            if (c < 0) c = 0;
            return c + tail;
        }

        case PHI_EDGE_ENEMY_FLIGHT: {
            /*
             * e->p1 = target_enemy_id (-1 = any)
             * e->p2 = spawn_x
             * e->p3 = spawn_trigger_px (player px threshold where rightward shot can occur)
             * e->p4 = enemy_goal_x
             * e->p5 = enemy_vmax (1/16 px/step)
             * e->scr_target = player_goal_x
             */
            int32_t sub = ((e->flags & PHI_FLAG_USE_SUB) && s->px_sub_addr >= 0) ? (int32_t)ram[s->px_sub_addr] : 0;
            int32_t pos256 = (px << 8) | sub;
            double t_player = kinematic_steps((double)(e->scr_target * 256 - pos256),
                                              read_vel_f(s, ram, +1), e->vmax, e->amax);
            double ev_step256 = (double)e->p5 * 16.0; /* 1/256 px per step */
            double t_enemy = 0.0;
            if (ev_step256 > 0.0) {
                /* Path 1: future shot from the rightmost spawner at e->p2 once player reaches e->p3 */
                double t_load = 0.0;
                if (e->p3 > 0) {
                    t_load = kinematic_steps((double)(e->p3 * 256 - pos256),
                                             read_vel_f(s, ram, +1), e->vmax, e->amax);
                }
                double edist_sp = (double)(e->p4 - (e->p2 + 1)) * 256.0;
                t_enemy = t_load + ((edist_sp > 0.0) ? (edist_sp / ev_step256) : 0.0);

                /* Path 2: any currently active rightward-moving matching enemy (from any spawner) */
                if (s->enemy_slots > 0 && s->enemy_flag_base >= 0) {
                    for (int i = 0; i < s->enemy_slots; i++) {
                        if (ram[s->enemy_flag_base + i] == 0) continue;
                        if (e->p1 >= 0 && ram[s->enemy_id_base + i] != (uint8_t)e->p1) continue;
                        if (s->enemy_state_base >= 0 && ram[s->enemy_state_base + i] == 0) continue;
                        int32_t ex = ((int32_t)ram[s->enemy_xpage_base + i] << 8) | (int32_t)ram[s->enemy_xpos_base + i];
                        if (ex > e->p4 + 64) continue;
                        if (ex < e->p4 && s->enemy_vx_base >= 0) {
                            if ((int8_t)ram[s->enemy_vx_base + i] != (int8_t)e->p5) continue;
                        }
                        int32_t esub = (s->enemy_sub_base >= 0) ? (int32_t)ram[s->enemy_sub_base + i] : 0;
                        int32_t ex256 = (ex << 8) | esub;
                        double edist = (double)(e->p4 * 256 - ex256);
                        double t_ex = (edist > 0.0) ? (edist / ev_step256) : 0.0;
                        if (t_ex < t_enemy) t_enemy = t_ex;
                    }
                }
            }
            double r = (t_enemy > t_player) ? t_enemy : t_player;
            if (e->flags & PHI_FLAG_TALLY) r = apply_tally(s, r, ram);
            if (e->flags & PHI_FLAG_GRID) return apply_grid_dbl(s, r, e->add, ram, e->post_grid) + tail;
            int32_t c = (int32_t)floor(r) + e->add;
            if (c < 0) c = 0;
            return c + tail;
        }

        case PHI_EDGE_POS_PWL: {
            int32_t pos = (e->flags & PHI_FLAG_USE_SCR) ? scr : px;
            if (e->flags & PHI_FLAG_LOOP) {
                if (ram[e->loop_flag_addr] == (uint8_t)e->loop_flag_val && pos < e->loop_thresh) {
                    pos += e->loop_shift;
                }
            }
            int32_t sub = (!(e->flags & PHI_FLAG_USE_SCR) && (e->flags & PHI_FLAG_USE_SUB) && s->px_sub_addr >= 0)
                          ? (int32_t)ram[s->px_sub_addr] : 0;
            double cur256 = (double)((pos << 8) | sub);
            double r = 0.0;
            for (int k = 0; k < e->n_pwl; k++) {
                double x0 = (double)e->pwl_x[k] * 256.0;
                double x1 = (double)e->pwl_x[k + 1] * 256.0;
                if (cur256 < x1) {
                    double lo = (cur256 > x0) ? cur256 : x0;
                    r += (x1 - lo) / ((double)e->pwl_v[k] * 16.0);
                }
            }
            if (e->flags & PHI_FLAG_TALLY) r = apply_tally(s, r, ram);
            if (e->flags & PHI_FLAG_GRID) return apply_grid_dbl(s, r, e->add, ram, e->post_grid) + tail;
            int32_t c = (int32_t)floor(r) + e->add;
            if (c < 0) c = 0;
            return c + tail;
        }

        case PHI_EDGE_ENEMY_Y_TIMER: {
            int32_t d = 0;
            if (s->enemy_slots > 0 && s->enemy_flag_base >= 0 && s->enemy_ypos_base >= 0) {
                for (int i = 0; i < s->enemy_slots; i++) {
                    if (ram[s->enemy_flag_base + i] && ram[s->enemy_id_base + i] == (uint8_t)e->p1) {
                        int32_t y = (int32_t)ram[s->enemy_ypos_base + i];
                        d = y - e->p2;
                        if (d < 0) d = 0;
                        break;
                    }
                }
            }
            int32_t c = d + e->add;
            if (e->flags & PHI_FLAG_TALLY) c += read_game_timer(s, ram);
            if (e->flags & PHI_FLAG_GRID) c = apply_grid(s, c, ram, e->post_grid);
            return c + tail;
        }

        case PHI_EDGE_ENEMY_STIMER: {
            int32_t v = 0;
            if (s->enemy_slots > 0 && s->enemy_flag_base >= 0) {
                for (int i = 0; i < s->enemy_slots; i++) {
                    if (ram[s->enemy_flag_base + i] && ram[s->enemy_id_base + i] == (uint8_t)e->p1) {
                        v = (int32_t)ram[(e->addr + i) & 0x7FFu];
                        break;
                    }
                }
            }
            int32_t c;
            if (e->flags & PHI_FLAG_GRID) {
                if (v == 0) {
                    if (e->p2 > 0) {
                        int32_t rem = (g - e->p3) % P;
                        if (rem < 0) rem += P;
                        c = e->p2 + rem;
                    } else {
                        c = e->add;
                    }
                } else {
                    c = (g + 1) + (v - 1) * P + e->add;
                }
            } else {
                c = v + e->add;
            }
            return c + tail;
        }
    }
    return tail;
}

static int parse_flags(char **toks, int start, int nt, PhiEdge *e) {
    for (int i = start; i < nt; i++) {
        if (strcmp(toks[i], "scr") == 0) e->flags |= PHI_FLAG_USE_SCR;
        else if (strcmp(toks[i], "sub") == 0) e->flags |= PHI_FLAG_USE_SUB;
        else if (strcmp(toks[i], "tally") == 0) e->flags |= PHI_FLAG_TALLY;
        else if (strcmp(toks[i], "tally_raw") == 0) e->flags |= PHI_FLAG_TALLY_RAW;
        else if (strcmp(toks[i], "grid") == 0 && i + 1 < nt) {
            e->flags |= PHI_FLAG_GRID;
            if (parse_hex_or_dec(toks[++i], &e->post_grid) != 0) return -1;
        } else if (strcmp(toks[i], "loop") == 0 && i + 4 < nt) {
            int la;
            if (parse_addr(toks[++i], &la) != 0 || la < 0) return -1;
            e->loop_flag_addr = (uint16_t)la;
            if (parse_hex_or_dec(toks[++i], &e->loop_flag_val) != 0) return -1;
            if (parse_hex_or_dec(toks[++i], &e->loop_thresh) != 0) return -1;
            if (parse_hex_or_dec(toks[++i], &e->loop_shift) != 0) return -1;
            e->flags |= PHI_FLAG_LOOP;
        } else if (strcmp(toks[i], "max_scr") == 0 && i + 2 < nt) {
            if (parse_hex_or_dec(toks[++i], &e->scr_target) != 0) return -1;
            if (parse_hex_or_dec(toks[++i], &e->scr_vmax) != 0) return -1;
            e->flags |= PHI_FLAG_MAX_SCR;
        } else if (strcmp(toks[i], "bucket") == 0 && i + 1 < nt) {
            int32_t sh;
            if (parse_hex_or_dec(toks[++i], &sh) != 0 || sh < 1 || sh > 8) return -1;
            e->bucket_shift = (uint8_t)sh;
            e->flags |= PHI_FLAG_BUCKET;
        } else {
            return -1;
        }
    }
    return 0;
}

int phi_find_node(const PhiSpec *spec, const char *name) {
    for (int i = 0; i < spec->n_nodes; i++) {
        if (strcmp(spec->nodes[i].name, name) == 0) return i;
    }
    return -1;
}

static int phi_finalize(PhiSpec *s, char *err, size_t errlen) {
    /* Resolve edge target node indices and collect watch addresses */
    for (int i = 0; i < s->n_end_preds; i++) {
        watch_add(s, s->end_preds[i].addr);
    }
    watch_add(s, s->px_page_addr);
    watch_add(s, s->px_x_addr);
    watch_add(s, s->px_sub_addr);
    watch_add(s, s->scr_page_addr);
    watch_add(s, s->scr_x_addr);
    watch_add(s, s->scr_carry_addr);
    watch_add(s, s->vel_spd_addr);
    watch_add(s, s->vel_frac_addr);
    watch_add(s, s->grid_addr);
    watch_add(s, s->pause_addr);
    watch_add(s, s->freeze_addr);
    watch_add(s, s->gt_ctrl_addr);
    for (int i = 0; i < s->gt_digits; i++) watch_add(s, s->gt_addr[i]);
    if (s->enemy_slots > 0 && s->enemy_flag_base >= 0) {
        for (int i = 0; i < s->enemy_slots; i++) {
            watch_add(s, s->enemy_flag_base + i);
            watch_add(s, s->enemy_id_base + i);
            watch_add(s, s->enemy_xpage_base + i);
            watch_add(s, s->enemy_xpos_base + i);
            if (s->enemy_ypos_base >= 0) watch_add(s, s->enemy_ypos_base + i);
            if (s->enemy_sub_base >= 0) watch_add(s, s->enemy_sub_base + i);
            if (s->enemy_vx_base >= 0) watch_add(s, s->enemy_vx_base + i);
            if (s->enemy_state_base >= 0) watch_add(s, s->enemy_state_base + i);
        }
    }
    watch_add(s, s->disp_addr0);
    watch_add(s, s->disp_addr1);

    for (int i = 0; i < s->n_nodes; i++) {
        PhiNode *n = &s->nodes[i];
        n->disp_v0 = -1;
        n->disp_v1 = -1;
        for (int p = 0; p < n->n_preds; p++) {
            PhiPred *pr = &n->preds[p];
            if (pr->kind != PHI_PRED_PX_IN && pr->kind != PHI_PRED_SCR_IN) {
                watch_add(s, pr->addr);
                if (pr->kind == PHI_PRED_EQ16) watch_add(s, pr->addr2);
                if (pr->kind == PHI_PRED_EQ && s->disp_addr0 >= 0 && pr->addr == (uint16_t)s->disp_addr0) {
                    n->disp_v0 = pr->v1;
                }
                if (pr->kind == PHI_PRED_EQ && s->disp_addr1 >= 0 && pr->addr == (uint16_t)s->disp_addr1) {
                    n->disp_v1 = pr->v1;
                }
            }
        }
        for (int j = 0; j < n->n_edges; j++) {
            PhiEdge *e = &n->edges[j];
            if (strcmp(e->to_name, "END") == 0) {
                e->to_node = -1;
            } else {
                int idx = phi_find_node(s, e->to_name);
                if (idx < 0) {
                    if (err) snprintf(err, errlen, "node '%s': unknown edge target '%s'", n->name, e->to_name);
                    return -1;
                }
                e->to_node = idx;
            }
            if (e->kind == PHI_EDGE_TIMER || e->kind == PHI_EDGE_SUB_TIMER ||
                e->kind == PHI_EDGE_ADD_TIMER || e->kind == PHI_EDGE_TURNAROUND) {
                watch_add(s, e->addr);
            }
            if (e->kind == PHI_EDGE_SCREEN_LOAD) {
                watch_add(s, e->addr);
                watch_add(s, e->addr2);
            }
            if (e->kind == PHI_EDGE_ENEMY_STIMER) {
                for (int k = 0; k < s->enemy_slots; k++) watch_add(s, (e->addr + k) & 0x7FF);
            }
            if (e->flags & PHI_FLAG_LOOP) {
                watch_add(s, e->loop_flag_addr);
            }
        }
    }

    /* Bellman-Ford shortest-path entry_phi computation */
    const int32_t INF = 1000000000;
    for (int i = 0; i < s->n_nodes; i++) {
        s->nodes[i].entry_phi = s->nodes[i].has_entry_const ? s->nodes[i].entry_const : INF;
    }

    uint8_t eram[GAP_RAM_SIZE];
    for (int iter = 0; iter < 128; iter++) {
        int changed = 0;
        for (int i = 0; i < s->n_nodes; i++) {
            PhiNode *n = &s->nodes[i];
            if (n->has_entry_const) continue;
            if (n->n_edges == 0) {
                if (n->entry_phi != 0) { n->entry_phi = 0; changed = 1; }
                continue;
            }
            memset(eram, 0, sizeof(eram));
            if (s->px_page_addr >= 0) eram[s->px_page_addr] = (uint8_t)((n->entry_px >> 8) & 0xFF);
            if (s->px_x_addr >= 0) eram[s->px_x_addr] = (uint8_t)(n->entry_px & 0xFF);
            if (s->scr_page_addr >= 0) eram[s->scr_page_addr] = (uint8_t)((n->entry_scr >> 8) & 0xFF);
            if (s->scr_x_addr >= 0) eram[s->scr_x_addr] = (uint8_t)(n->entry_scr & 0xFF);
            if (s->vel_spd_addr >= 0) eram[s->vel_spd_addr] = (uint8_t)(int8_t)n->entry_v;
            if (s->grid_addr >= 0 && n->entry_g >= 0) eram[s->grid_addr] = (uint8_t)n->entry_g;
            if (s->gt_digits > 0) {
                int32_t tv = n->entry_timer;
                for (int d = s->gt_digits - 1; d >= 0; d--) {
                    eram[s->gt_addr[d]] = (uint8_t)(tv % 10);
                    tv /= 10;
                }
                if (s->gt_ctrl_addr >= 0) eram[s->gt_ctrl_addr] = (uint8_t)s->gt_period;
            }
            for (int b = 0; b < n->n_entry_bytes; b++) {
                eram[n->entry_bytes[b].addr] = n->entry_bytes[b].val;
            }
            int32_t best = INF;
            for (int j = 0; j < n->n_edges; j++) {
                PhiEdge *e = &n->edges[j];
                if (e->to_node >= 0 && s->nodes[e->to_node].entry_phi >= INF / 2) continue;
                int32_t v = eval_edge(s, e, eram, n->entry_px, n->entry_scr);
                if (v < best) best = v;
            }
            if (best != n->entry_phi) {
                n->entry_phi = best;
                changed = 1;
            }
        }
        if (!changed) break;
    }
    for (int i = 0; i < s->n_nodes; i++) {
        if (s->nodes[i].entry_phi >= INF / 2) s->nodes[i].entry_phi = 0;
    }

    /* Build fast dispatch buckets on disp_addr0 (if configured) */
    if (s->disp_addr0 >= 0) {
        size_t total = 0;
        for (int b = 0; b < 256; b++) {
            int cnt = 0;
            for (int i = 0; i < s->n_nodes; i++) {
                if (s->nodes[i].disp_v0 < 0 || s->nodes[i].disp_v0 == b) cnt++;
            }
            s->bucket_count[b] = cnt;
            total += (size_t)cnt;
        }
        s->bucket_storage = (int *)malloc(total * sizeof(int));
        if (!s->bucket_storage) {
            if (err) snprintf(err, errlen, "out of memory");
            return -1;
        }
        int *cur = s->bucket_storage;
        for (int b = 0; b < 256; b++) {
            s->bucket_nodes[b] = cur;
            for (int i = 0; i < s->n_nodes; i++) {
                if (s->nodes[i].disp_v0 < 0 || s->nodes[i].disp_v0 == b) {
                    *cur++ = i;
                }
            }
        }
    }
    return 0;
}

int phi_load(const char *path, PhiSpec *s, char *err, size_t errlen) {
    memset(s, 0, sizeof(*s));
    s->px_page_addr = -1; s->px_x_addr = -1; s->px_sub_addr = -1;
    s->scr_page_addr = -1; s->scr_x_addr = -1; s->scr_carry_addr = -1;
    s->vel_spd_addr = -1; s->vel_frac_addr = -1;
    s->grid_addr = -1; s->pause_addr = -1; s->freeze_addr = -1;
    s->gt_ctrl_addr = -1;
    s->enemy_flag_base = -1; s->enemy_id_base = -1;
    s->enemy_xpage_base = -1; s->enemy_xpos_base = -1; s->enemy_ypos_base = -1;
    s->enemy_sub_base = -1; s->enemy_vx_base = -1; s->enemy_state_base = -1;
    s->disp_addr0 = -1; s->disp_addr1 = -1;

    FILE *f = fopen(path, "r");
    if (!f) {
        if (err) snprintf(err, errlen, "cannot open phi spec '%s'", path);
        return -1;
    }

    char line[1024];
    int lineno = 0;
    PhiNode *cur = NULL;

    while (fgets(line, sizeof(line), f)) {
        lineno++;
        char *toks[32];
        int nt = tokenize(line, toks, 32);
        if (nt == 0) continue;

        if (strcmp(toks[0], "[machine]") == 0) {
            cur = NULL;
            continue;
        }
        if (strcmp(toks[0], "node") == 0 && nt >= 2) {
            if (s->n_nodes >= PHI_MAX_NODES) {
                fclose(f);
                if (err) snprintf(err, errlen, "line %d: too many nodes (max %d)", lineno, PHI_MAX_NODES);
                return -1;
            }
            cur = &s->nodes[s->n_nodes++];
            memset(cur, 0, sizeof(*cur));
            snprintf(cur->name, sizeof(cur->name), "%s", toks[1]);
            cur->entry_g = -1;
            continue;
        }

        if (!cur) {
            /* Machine section */
            if (strcmp(toks[0], "end") == 0 && nt >= 4) {
                if (s->n_end_preds >= PHI_MAX_END_PREDS) goto bad;
                int a; int32_t m, v;
                if (parse_addr(toks[1], &a) != 0 || a < 0) goto bad;
                if (parse_hex_or_dec(toks[2], &m) != 0 || parse_hex_or_dec(toks[3], &v) != 0) goto bad;
                PhiPred *pr = &s->end_preds[s->n_end_preds++];
                pr->kind = PHI_PRED_BIT;
                pr->addr = (uint16_t)a;
                pr->v1 = m;
                pr->v2 = v;
            } else if (strcmp(toks[0], "pos_px") == 0 && nt >= 3) {
                if (parse_addr(toks[1], &s->px_page_addr) != 0) goto bad;
                if (parse_addr(toks[2], &s->px_x_addr) != 0) goto bad;
                if (nt >= 4 && parse_addr(toks[3], &s->px_sub_addr) != 0) goto bad;
            } else if (strcmp(toks[0], "pos_scr") == 0 && nt >= 3) {
                if (parse_addr(toks[1], &s->scr_page_addr) != 0) goto bad;
                if (parse_addr(toks[2], &s->scr_x_addr) != 0) goto bad;
                if (nt >= 4 && parse_addr(toks[3], &s->scr_carry_addr) != 0) goto bad;
            } else if (strcmp(toks[0], "vel") == 0 && nt >= 2) {
                if (parse_addr(toks[1], &s->vel_spd_addr) != 0) goto bad;
                if (nt >= 3 && parse_addr(toks[2], &s->vel_frac_addr) != 0) goto bad;
            } else if (strcmp(toks[0], "grid") == 0 && nt >= 3) {
                if (parse_addr(toks[1], &s->grid_addr) != 0) goto bad;
                int32_t per;
                if (parse_hex_or_dec(toks[2], &per) != 0 || per <= 0) goto bad;
                s->grid_period = per;
                if (nt >= 4 && parse_addr(toks[3], &s->pause_addr) != 0) goto bad;
            } else if (strcmp(toks[0], "freeze_timer") == 0 && nt >= 3) {
                if (parse_addr(toks[1], &s->freeze_addr) != 0) goto bad;
                if (parse_hex_or_dec(toks[2], &s->freeze_base) != 0) goto bad;
            } else if (strcmp(toks[0], "game_timer") == 0 && nt >= 4) {
                if (parse_addr(toks[1], &s->gt_ctrl_addr) != 0) goto bad;
                int32_t per;
                if (parse_hex_or_dec(toks[2], &per) != 0 || per <= 0) goto bad;
                s->gt_period = per;
                s->gt_digits = 0;
                for (int i = 3; i < nt && s->gt_digits < 3; i++) {
                    int a;
                    if (parse_addr(toks[i], &a) != 0 || a < 0) goto bad;
                    s->gt_addr[s->gt_digits++] = a;
                }
            } else if (strcmp(toks[0], "enemies") == 0 && nt >= 6) {
                int32_t ns;
                if (parse_hex_or_dec(toks[1], &ns) != 0 || ns <= 0) goto bad;
                s->enemy_slots = ns;
                if (parse_addr(toks[2], &s->enemy_flag_base) != 0) goto bad;
                if (parse_addr(toks[3], &s->enemy_id_base) != 0) goto bad;
                if (parse_addr(toks[4], &s->enemy_xpage_base) != 0) goto bad;
                if (parse_addr(toks[5], &s->enemy_xpos_base) != 0) goto bad;
                if (nt >= 7 && parse_addr(toks[6], &s->enemy_ypos_base) != 0) goto bad;
                if (nt >= 8 && parse_addr(toks[7], &s->enemy_sub_base) != 0) goto bad;
                if (nt >= 9 && parse_addr(toks[8], &s->enemy_vx_base) != 0) goto bad;
                if (nt >= 10 && parse_addr(toks[9], &s->enemy_state_base) != 0) goto bad;
            } else if (strcmp(toks[0], "dispatch") == 0 && nt >= 2) {
                if (parse_addr(toks[1], &s->disp_addr0) != 0) goto bad;
                if (nt >= 3 && parse_addr(toks[2], &s->disp_addr1) != 0) goto bad;
            } else {
                goto bad;
            }
            continue;
        }

        /* Inside a node */
        if (strcmp(toks[0], "when_eq") == 0 && nt >= 3) {
            if (cur->n_preds >= PHI_MAX_PREDS) goto bad;
            int a; int32_t v;
            if (parse_addr(toks[1], &a) != 0 || a < 0 || parse_hex_or_dec(toks[2], &v) != 0) goto bad;
            cur->preds[cur->n_preds++] = (PhiPred){PHI_PRED_EQ, (uint16_t)a, 0, v, 0};
        } else if (strcmp(toks[0], "when_ne") == 0 && nt >= 3) {
            if (cur->n_preds >= PHI_MAX_PREDS) goto bad;
            int a; int32_t v;
            if (parse_addr(toks[1], &a) != 0 || a < 0 || parse_hex_or_dec(toks[2], &v) != 0) goto bad;
            cur->preds[cur->n_preds++] = (PhiPred){PHI_PRED_NE, (uint16_t)a, 0, v, 0};
        } else if (strcmp(toks[0], "when_in") == 0 && nt >= 4) {
            if (cur->n_preds >= PHI_MAX_PREDS) goto bad;
            int a; int32_t lo, hi;
            if (parse_addr(toks[1], &a) != 0 || a < 0 ||
                parse_hex_or_dec(toks[2], &lo) != 0 || parse_hex_or_dec(toks[3], &hi) != 0) goto bad;
            cur->preds[cur->n_preds++] = (PhiPred){PHI_PRED_IN, (uint16_t)a, 0, lo, hi};
        } else if (strcmp(toks[0], "when_bit") == 0 && nt >= 4) {
            if (cur->n_preds >= PHI_MAX_PREDS) goto bad;
            int a; int32_t m, v;
            if (parse_addr(toks[1], &a) != 0 || a < 0 ||
                parse_hex_or_dec(toks[2], &m) != 0 || parse_hex_or_dec(toks[3], &v) != 0) goto bad;
            cur->preds[cur->n_preds++] = (PhiPred){PHI_PRED_BIT, (uint16_t)a, 0, m, v};
        } else if (strcmp(toks[0], "when_eq16") == 0 && nt >= 4) {
            if (cur->n_preds >= PHI_MAX_PREDS) goto bad;
            int a1, a2; int32_t v;
            if (parse_addr(toks[1], &a1) != 0 || a1 < 0 ||
                parse_addr(toks[2], &a2) != 0 || a2 < 0 ||
                parse_hex_or_dec(toks[3], &v) != 0) goto bad;
            cur->preds[cur->n_preds++] = (PhiPred){PHI_PRED_EQ16, (uint16_t)a1, (uint16_t)a2, v, 0};
        } else if (strcmp(toks[0], "when_px") == 0 && nt >= 3) {
            if (cur->n_preds >= PHI_MAX_PREDS) goto bad;
            int32_t lo, hi;
            if (parse_hex_or_dec(toks[1], &lo) != 0 || parse_hex_or_dec(toks[2], &hi) != 0) goto bad;
            cur->preds[cur->n_preds++] = (PhiPred){PHI_PRED_PX_IN, 0, 0, lo, hi};
        } else if (strcmp(toks[0], "when_scr") == 0 && nt >= 3) {
            if (cur->n_preds >= PHI_MAX_PREDS) goto bad;
            int32_t lo, hi;
            if (parse_hex_or_dec(toks[1], &lo) != 0 || parse_hex_or_dec(toks[2], &hi) != 0) goto bad;
            cur->preds[cur->n_preds++] = (PhiPred){PHI_PRED_SCR_IN, 0, 0, lo, hi};
        } else if (strcmp(toks[0], "entry_const") == 0 && nt >= 2) {
            if (parse_hex_or_dec(toks[1], &cur->entry_const) != 0) goto bad;
            cur->has_entry_const = 1;
        } else if (strcmp(toks[0], "entry_px") == 0 && nt >= 2) {
            if (parse_hex_or_dec(toks[1], &cur->entry_px) != 0) goto bad;
        } else if (strcmp(toks[0], "entry_scr") == 0 && nt >= 2) {
            if (parse_hex_or_dec(toks[1], &cur->entry_scr) != 0) goto bad;
        } else if (strcmp(toks[0], "entry_v") == 0 && nt >= 2) {
            if (parse_hex_or_dec(toks[1], &cur->entry_v) != 0) goto bad;
        } else if (strcmp(toks[0], "entry_timer") == 0 && nt >= 2) {
            if (parse_hex_or_dec(toks[1], &cur->entry_timer) != 0) goto bad;
        } else if (strcmp(toks[0], "entry_g") == 0 && nt >= 2) {
            if (parse_hex_or_dec(toks[1], &cur->entry_g) != 0) goto bad;
        } else if (strcmp(toks[0], "entry_byte") == 0 && nt >= 3) {
            if (cur->n_entry_bytes >= PHI_MAX_ENTRY_BYTES) goto bad;
            int a; int32_t v;
            if (parse_addr(toks[1], &a) != 0 || a < 0 || parse_hex_or_dec(toks[2], &v) != 0) goto bad;
            cur->entry_bytes[cur->n_entry_bytes++] = (PhiByteSet){(uint16_t)a, (uint8_t)v};
        } else if (strcmp(toks[0], "edge") == 0 && nt >= 3) {
            if (cur->n_edges >= PHI_MAX_EDGES) goto bad;
            PhiEdge *e = &cur->edges[cur->n_edges++];
            memset(e, 0, sizeof(*e));
            e->to_node = -1;
            snprintf(e->to_name, sizeof(e->to_name), "%s", toks[1]);

            if (strcmp(toks[2], "const") == 0 && nt >= 4) {
                e->kind = PHI_EDGE_CONST;
                if (parse_hex_or_dec(toks[3], &e->add) != 0) goto bad;
            } else if (strcmp(toks[2], "timer") == 0 && nt >= 6) {
                e->kind = PHI_EDGE_TIMER;
                int a;
                if (parse_addr(toks[3], &a) != 0 || a < 0) goto bad;
                e->addr = (uint16_t)a;
                if (parse_hex_or_dec(toks[4], &e->p1) != 0 || parse_hex_or_dec(toks[5], &e->add) != 0) goto bad;
                if (nt >= 7 && strcmp(toks[6], "grid") == 0) e->flags |= PHI_FLAG_GRID;
            } else if (strcmp(toks[2], "sub_timer") == 0 && nt >= 7) {
                e->kind = PHI_EDGE_SUB_TIMER;
                int a;
                if (parse_addr(toks[3], &a) != 0 || a < 0) goto bad;
                e->addr = (uint16_t)a;
                if (parse_hex_or_dec(toks[4], &e->p1) != 0 ||
                    parse_hex_or_dec(toks[5], &e->p2) != 0 ||
                    parse_hex_or_dec(toks[6], &e->add) != 0) goto bad;
                if (parse_flags(toks, 7, nt, e) != 0) goto bad;
            } else if (strcmp(toks[2], "add_timer") == 0 && nt >= 7) {
                e->kind = PHI_EDGE_ADD_TIMER;
                int a;
                if (parse_addr(toks[3], &a) != 0 || a < 0) goto bad;
                e->addr = (uint16_t)a;
                if (parse_hex_or_dec(toks[4], &e->p1) != 0 ||
                    parse_hex_or_dec(toks[5], &e->p2) != 0 ||
                    parse_hex_or_dec(toks[6], &e->add) != 0) goto bad;
                if (parse_flags(toks, 7, nt, e) != 0) goto bad;
            } else if (strcmp(toks[2], "screen_load") == 0 && nt >= 11) {
                /* edge TO screen_load TASK_ADDR COL_ADDR DRAW_TASK COL_MAX SKIP_TASK PRE_COLS END_TASK ADD */
                e->kind = PHI_EDGE_SCREEN_LOAD;
                int a1, a2;
                if (parse_addr(toks[3], &a1) != 0 || a1 < 0 ||
                    parse_addr(toks[4], &a2) != 0 || a2 < 0) goto bad;
                e->addr = (uint16_t)a1;
                e->addr2 = (uint16_t)a2;
                if (parse_hex_or_dec(toks[5], &e->p1) != 0 ||
                    parse_hex_or_dec(toks[6], &e->p2) != 0 ||
                    parse_hex_or_dec(toks[7], &e->p3) != 0 ||
                    parse_hex_or_dec(toks[8], &e->p4) != 0 ||
                    parse_hex_or_dec(toks[9], &e->p5) != 0 ||
                    parse_hex_or_dec(toks[10], &e->add) != 0) goto bad;
                if (parse_flags(toks, 11, nt, e) != 0) goto bad;
            } else if (strcmp(toks[2], "interim") == 0 && nt >= 5) {
                e->kind = PHI_EDGE_INTERIM;
                if (parse_hex_or_dec(toks[3], &e->p1) != 0 || parse_hex_or_dec(toks[4], &e->p2) != 0) goto bad;
            } else if (strcmp(toks[2], "tally") == 0 && nt >= 4) {
                e->kind = PHI_EDGE_TALLY;
                if (parse_hex_or_dec(toks[3], &e->add) != 0) goto bad;
                if (parse_flags(toks, 4, nt, e) != 0) goto bad;
            } else if (strcmp(toks[2], "pos_fwd") == 0 && nt >= 7) {
                e->kind = PHI_EDGE_POS_FWD;
                if (parse_hex_or_dec(toks[3], &e->p1) != 0 ||
                    parse_hex_or_dec(toks[4], &e->vmax) != 0 ||
                    parse_hex_or_dec(toks[5], &e->amax) != 0 ||
                    parse_hex_or_dec(toks[6], &e->add) != 0) goto bad;
                if (parse_flags(toks, 7, nt, e) != 0) goto bad;
            } else if (strcmp(toks[2], "pos_rev") == 0 && nt >= 7) {
                e->kind = PHI_EDGE_POS_REV;
                if (parse_hex_or_dec(toks[3], &e->p1) != 0 ||
                    parse_hex_or_dec(toks[4], &e->vmax) != 0 ||
                    parse_hex_or_dec(toks[5], &e->amax) != 0 ||
                    parse_hex_or_dec(toks[6], &e->add) != 0) goto bad;
                if (parse_flags(toks, 7, nt, e) != 0) goto bad;
            } else if (strcmp(toks[2], "turnaround") == 0 && nt >= 11) {
                /* edge TO turnaround COND_ADDR COND_VAL TRIG_PX PIPE_PX TRIG_SCR VMAX AMAX ADD [FLAGS] */
                e->kind = PHI_EDGE_TURNAROUND;
                int a;
                if (parse_addr(toks[3], &a) != 0 || a < 0) goto bad;
                e->addr = (uint16_t)a;
                if (parse_hex_or_dec(toks[4], &e->p1) != 0 ||
                    parse_hex_or_dec(toks[5], &e->p2) != 0 ||
                    parse_hex_or_dec(toks[6], &e->p3) != 0 ||
                    parse_hex_or_dec(toks[7], &e->p4) != 0 ||
                    parse_hex_or_dec(toks[8], &e->vmax) != 0 ||
                    parse_hex_or_dec(toks[9], &e->amax) != 0 ||
                    parse_hex_or_dec(toks[10], &e->add) != 0) goto bad;
                if (parse_flags(toks, 11, nt, e) != 0) goto bad;
            } else if (strcmp(toks[2], "enemy_flight") == 0 && nt >= 12) {
                /* edge TO enemy_flight ID SPAWN_X LOAD_SCR EGOAL_X EV16 PGOAL_X VMAX AMAX ADD [FLAGS] */
                e->kind = PHI_EDGE_ENEMY_FLIGHT;
                if (parse_hex_or_dec(toks[3], &e->p1) != 0 ||
                    parse_hex_or_dec(toks[4], &e->p2) != 0 ||
                    parse_hex_or_dec(toks[5], &e->p3) != 0 ||
                    parse_hex_or_dec(toks[6], &e->p4) != 0 ||
                    parse_hex_or_dec(toks[7], &e->p5) != 0 ||
                    parse_hex_or_dec(toks[8], &e->scr_target) != 0 ||
                    parse_hex_or_dec(toks[9], &e->vmax) != 0 ||
                    parse_hex_or_dec(toks[10], &e->amax) != 0 ||
                    parse_hex_or_dec(toks[11], &e->add) != 0) goto bad;
                if (parse_flags(toks, 12, nt, e) != 0) goto bad;
            } else if (strcmp(toks[2], "pos_pwl") == 0 && nt >= 7) {
                /* edge TO pos_pwl NSEGS x0 v0 x1 [v1 x2 ...] ADD [FLAGS] */
                e->kind = PHI_EDGE_POS_PWL;
                int32_t ns;
                if (parse_hex_or_dec(toks[3], &ns) != 0 || ns < 1 || ns > PHI_MAX_PWL_SEGS) goto bad;
                int idx = 4;
                if (idx + 2 * ns + 2 > nt) goto bad;
                e->n_pwl = ns;
                if (parse_hex_or_dec(toks[idx++], &e->pwl_x[0]) != 0) goto bad;
                for (int k = 0; k < ns; k++) {
                    if (parse_hex_or_dec(toks[idx++], &e->pwl_v[k]) != 0) goto bad;
                    if (parse_hex_or_dec(toks[idx++], &e->pwl_x[k + 1]) != 0) goto bad;
                }
                if (parse_hex_or_dec(toks[idx++], &e->add) != 0) goto bad;
                if (parse_flags(toks, idx, nt, e) != 0) goto bad;
            } else if (strcmp(toks[2], "enemy_y_timer") == 0 && nt >= 6) {
                e->kind = PHI_EDGE_ENEMY_Y_TIMER;
                if (parse_hex_or_dec(toks[3], &e->p1) != 0 ||
                    parse_hex_or_dec(toks[4], &e->p2) != 0 ||
                    parse_hex_or_dec(toks[5], &e->add) != 0) goto bad;
                if (parse_flags(toks, 6, nt, e) != 0) goto bad;
            } else if (strcmp(toks[2], "enemy_slot_timer") == 0 && nt >= 6) {
                e->kind = PHI_EDGE_ENEMY_STIMER;
                int a;
                if (parse_hex_or_dec(toks[3], &e->p1) != 0 ||
                    parse_addr(toks[4], &a) != 0 || a < 0 ||
                    parse_hex_or_dec(toks[5], &e->add) != 0) goto bad;
                e->addr = (uint16_t)a;
                if (nt >= 7 && strcmp(toks[6], "grid") == 0) {
                    e->flags |= PHI_FLAG_GRID;
                    if (nt >= 9) {
                        if (parse_hex_or_dec(toks[7], &e->p2) != 0 ||
                            parse_hex_or_dec(toks[8], &e->p3) != 0) goto bad;
                    }
                }
            } else {
                goto bad;
            }
        } else {
            goto bad;
        }
    }
    fclose(f);
    return phi_finalize(s, err, errlen);

bad:
    fclose(f);
    if (err) snprintf(err, errlen, "parse error in '%s' at line %d", path, lineno);
    phi_free(s);
    return -1;
}

void phi_free(PhiSpec *s) {
    if (!s) return;
    free(s->bucket_storage);
    s->bucket_storage = NULL;
    memset(s->bucket_nodes, 0, sizeof(s->bucket_nodes));
    memset(s->bucket_count, 0, sizeof(s->bucket_count));
}

int phi_is_end(const PhiSpec *s, const uint8_t ram[GAP_RAM_SIZE]) {
    if (s->n_end_preds == 0) return 0;
    for (int i = 0; i < s->n_end_preds; i++) {
        const PhiPred *pr = &s->end_preds[i];
        if ((ram[pr->addr] & (uint8_t)pr->v1) != (uint8_t)pr->v2) return 0;
    }
    return 1;
}

static inline int match_node(const PhiSpec *s, const PhiNode *n, const uint8_t ram[GAP_RAM_SIZE],
                             int32_t px, int32_t scr) {
    if (s->disp_addr1 >= 0 && n->disp_v1 >= 0 && ram[s->disp_addr1] != (uint8_t)n->disp_v1) {
        return 0;
    }
    for (int p = 0; p < n->n_preds; p++) {
        if (!eval_pred(s, &n->preds[p], ram, px, scr)) return 0;
    }
    return 1;
}

int32_t phi_eval(const PhiSpec *s, const uint8_t ram[GAP_RAM_SIZE], int *node_out) {
    if (phi_is_end(s, ram)) {
        if (node_out) *node_out = -1;
        return 0;
    }
    int32_t px = read_px(s, ram);
    int32_t scr = read_scr(s, ram);

    const PhiNode *matched = NULL;
    int matched_idx = -2;

    if (s->disp_addr0 >= 0 && s->bucket_storage) {
        uint8_t b = ram[s->disp_addr0];
        int cnt = s->bucket_count[b];
        const int *idxs = s->bucket_nodes[b];
        for (int k = 0; k < cnt; k++) {
            int i = idxs[k];
            if (match_node(s, &s->nodes[i], ram, px, scr)) {
                matched = &s->nodes[i];
                matched_idx = i;
                break;
            }
        }
    } else {
        for (int i = 0; i < s->n_nodes; i++) {
            if (match_node(s, &s->nodes[i], ram, px, scr)) {
                matched = &s->nodes[i];
                matched_idx = i;
                break;
            }
        }
    }

    if (node_out) *node_out = matched_idx;
    if (!matched || matched->n_edges == 0) return 0;

    int32_t best = eval_edge(s, &matched->edges[0], ram, px, scr);
    for (int j = 1; j < matched->n_edges; j++) {
        int32_t v = eval_edge(s, &matched->edges[j], ram, px, scr);
        if (v < best) best = v;
    }
    return best < 0 ? 0 : best;
}

static void add_pred_mask(const PhiSpec *s, const PhiPred *pr, uint8_t m[GAP_RAM_SIZE]) {
    switch (pr->kind) {
        case PHI_PRED_EQ:
        case PHI_PRED_NE:
        case PHI_PRED_IN:
            m[pr->addr & 0x7FFu] |= 0xFFu;
            break;
        case PHI_PRED_BIT:
            m[pr->addr & 0x7FFu] |= (uint8_t)pr->v1;
            break;
        case PHI_PRED_EQ16:
            m[pr->addr & 0x7FFu] |= 0xFFu;
            m[pr->addr2 & 0x7FFu] |= 0xFFu;
            break;
        case PHI_PRED_PX_IN:
            if (s->px_page_addr >= 0) m[s->px_page_addr] |= 0xFFu;
            if (s->px_x_addr >= 0) m[s->px_x_addr] |= 0xFFu;
            break;
        case PHI_PRED_SCR_IN:
            if (s->scr_page_addr >= 0) m[s->scr_page_addr] |= 0xFFu;
            if (s->scr_x_addr >= 0) m[s->scr_x_addr] |= 0xFFu;
            break;
    }
}

static void add_edge_mask(const PhiSpec *s, const PhiEdge *e, uint8_t m[GAP_RAM_SIZE]) {
    if (e->flags & PHI_FLAG_GRID) {
        if (s->grid_addr >= 0) m[s->grid_addr] |= 0xFFu;
        if (s->freeze_addr >= 0) m[s->freeze_addr] |= 0xFFu;
    }
    if (e->flags & (PHI_FLAG_TALLY | PHI_FLAG_TALLY_RAW)) {
        for (int i = 0; i < s->gt_digits; i++) m[s->gt_addr[i]] |= 0xFFu;
        if ((e->flags & PHI_FLAG_TALLY) && s->gt_ctrl_addr >= 0) m[s->gt_ctrl_addr] |= 0xFFu;
    }
    if (e->flags & PHI_FLAG_LOOP) {
        m[e->loop_flag_addr & 0x7FFu] |= 0xFFu;
    }
    switch (e->kind) {
        case PHI_EDGE_CONST:
            break;
        case PHI_EDGE_TIMER:
            m[e->addr & 0x7FFu] |= 0xFFu;
            break;
        case PHI_EDGE_SUB_TIMER:
        case PHI_EDGE_ADD_TIMER:
            if (e->p2 != 0) m[e->addr & 0x7FFu] |= 0xFFu;
            break;
        case PHI_EDGE_SCREEN_LOAD:
            m[e->addr & 0x7FFu] |= 0xFFu;
            m[e->addr2 & 0x7FFu] |= 0xFFu;
            break;
        case PHI_EDGE_INTERIM:
            if (s->grid_addr >= 0) m[s->grid_addr] |= 0xFFu;
            break;
        case PHI_EDGE_TALLY:
            for (int i = 0; i < s->gt_digits; i++) m[s->gt_addr[i]] |= 0xFFu;
            break;
        case PHI_EDGE_POS_FWD:
        case PHI_EDGE_POS_REV:
        case PHI_EDGE_TURNAROUND:
            if (e->kind == PHI_EDGE_TURNAROUND) m[e->addr & 0x7FFu] |= 0xFFu;
            if (e->flags & PHI_FLAG_BUCKET) {
                uint8_t sh = e->bucket_shift;
                uint8_t xmask = (sh >= 8u) ? 0x00u : (uint8_t)(0xFFu << sh);
                if (s->px_page_addr >= 0) m[s->px_page_addr] |= 0xFFu;
                if (s->px_x_addr >= 0 && xmask) m[s->px_x_addr] |= xmask;
            } else {
                if (e->flags & PHI_FLAG_USE_SCR) {
                    if (s->scr_page_addr >= 0) m[s->scr_page_addr] |= 0xFFu;
                    if (s->scr_x_addr >= 0) m[s->scr_x_addr] |= 0xFFu;
                    if ((e->flags & PHI_FLAG_USE_SUB) && s->scr_carry_addr >= 0) m[s->scr_carry_addr] |= 0xFFu;
                } else {
                    if (s->px_page_addr >= 0) m[s->px_page_addr] |= 0xFFu;
                    if (s->px_x_addr >= 0) m[s->px_x_addr] |= 0xFFu;
                }
                if ((e->flags & PHI_FLAG_USE_SUB) && s->px_sub_addr >= 0) m[s->px_sub_addr] |= 0xFFu;
                if (e->amax > 0) {
                    if (s->vel_spd_addr >= 0) m[s->vel_spd_addr] |= 0xFFu;
                    if (s->vel_frac_addr >= 0) m[s->vel_frac_addr] |= 0xFFu;
                }
            }
            break;
        case PHI_EDGE_POS_PWL:
            if (s->px_page_addr >= 0) m[s->px_page_addr] |= 0xFFu;
            if (s->px_x_addr >= 0) m[s->px_x_addr] |= 0xFFu;
            if ((e->flags & PHI_FLAG_USE_SUB) && s->px_sub_addr >= 0) m[s->px_sub_addr] |= 0xFFu;
            break;
        case PHI_EDGE_ENEMY_FLIGHT:
            if (s->px_page_addr >= 0) m[s->px_page_addr] |= 0xFFu;
            if (s->px_x_addr >= 0) m[s->px_x_addr] |= 0xFFu;
            if ((e->flags & PHI_FLAG_USE_SUB) && s->px_sub_addr >= 0) m[s->px_sub_addr] |= 0xFFu;
            if (e->amax > 0 && s->vel_spd_addr >= 0) m[s->vel_spd_addr] |= 0xFFu;
            if (e->amax > 0 && s->vel_frac_addr >= 0) m[s->vel_frac_addr] |= 0xFFu;
            for (int k = 0; k < s->enemy_slots; k++) {
                if (s->enemy_flag_base >= 0) m[(s->enemy_flag_base + k) & 0x7FFu] |= 0xFFu;
                if (s->enemy_id_base >= 0) m[(s->enemy_id_base + k) & 0x7FFu] |= 0xFFu;
                if (s->enemy_xpage_base >= 0) m[(s->enemy_xpage_base + k) & 0x7FFu] |= 0xFFu;
                if (s->enemy_xpos_base >= 0) m[(s->enemy_xpos_base + k) & 0x7FFu] |= 0xFFu;
                if (s->enemy_sub_base >= 0) m[(s->enemy_sub_base + k) & 0x7FFu] |= 0xFFu;
                if (s->enemy_vx_base >= 0) m[(s->enemy_vx_base + k) & 0x7FFu] |= 0xFFu;
                if (s->enemy_state_base >= 0) m[(s->enemy_state_base + k) & 0x7FFu] |= 0xFFu;
            }
            break;
        case PHI_EDGE_ENEMY_Y_TIMER:
            for (int k = 0; k < s->enemy_slots; k++) {
                if (s->enemy_flag_base >= 0) m[(s->enemy_flag_base + k) & 0x7FFu] |= 0xFFu;
                if (s->enemy_id_base >= 0) m[(s->enemy_id_base + k) & 0x7FFu] |= 0xFFu;
                if (s->enemy_ypos_base >= 0) m[(s->enemy_ypos_base + k) & 0x7FFu] |= 0xFFu;
            }
            break;
        case PHI_EDGE_ENEMY_STIMER:
            if (s->grid_addr >= 0 && (e->flags & PHI_FLAG_GRID)) m[s->grid_addr] |= 0xFFu;
            for (int k = 0; k < s->enemy_slots; k++) {
                if (s->enemy_flag_base >= 0) m[(s->enemy_flag_base + k) & 0x7FFu] |= 0xFFu;
                if (s->enemy_id_base >= 0) m[(s->enemy_id_base + k) & 0x7FFu] |= 0xFFu;
                m[(e->addr + k) & 0x7FFu] |= 0xFFu;
            }
            break;
    }
}

void phi_node_read_mask(const PhiSpec *s, int node_idx, uint8_t out_mask[GAP_RAM_SIZE]) {
    memset(out_mask, 0, GAP_RAM_SIZE);
    for (int i = 0; i < s->n_end_preds; i++) add_pred_mask(s, &s->end_preds[i], out_mask);
    if (node_idx < 0 || node_idx >= s->n_nodes) return;
    const PhiNode *n = &s->nodes[node_idx];
    for (int p = 0; p < n->n_preds; p++) add_pred_mask(s, &n->preds[p], out_mask);
    for (int j = 0; j < n->n_edges; j++) add_edge_mask(s, &n->edges[j], out_mask);
}

void phi_global_read_mask(const PhiSpec *s, uint8_t out_mask[GAP_RAM_SIZE]) {
    memset(out_mask, 0, GAP_RAM_SIZE);
    for (int i = 0; i < s->n_end_preds; i++) add_pred_mask(s, &s->end_preds[i], out_mask);
    for (int idx = 0; idx < s->n_nodes; idx++) {
        const PhiNode *n = &s->nodes[idx];
        for (int p = 0; p < n->n_preds; p++) add_pred_mask(s, &n->preds[p], out_mask);
        for (int j = 0; j < n->n_edges; j++) add_edge_mask(s, &n->edges[j], out_mask);
    }
}
