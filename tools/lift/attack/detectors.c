/*
 * detectors.c — Generic anomaly detectors and write-PC attribution for machine L.
 */

#include "detectors.h"

#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

void det_config_init(DetectorConfig *cfg) {
    memset(cfg, 0, sizeof(*cfg));
    cfg->sp_min = 0x00u;
    cfg->sp_max = 0xFFu;
}

static int parse_hex16(const char *s, uint16_t *out) {
    if (!s || !*s) return -1;
    if (s[0] == '$') s++;
    else if (s[0] == '0' && (s[1] == 'x' || s[1] == 'X')) s += 2;
    char *end = NULL;
    unsigned long v = strtoul(s, &end, 16);
    if (!end || *end != '\0' || v > 0xFFFFul) return -1;
    *out = (uint16_t)v;
    return 0;
}

static int parse_hex8(const char *s, uint8_t *out) {
    uint16_t v = 0;
    if (parse_hex16(s, &v) != 0 || v > 0xFFu) return -1;
    *out = (uint8_t)v;
    return 0;
}

static int parse_cond(const char *s, ByteCond *out) {
    memset(out, 0, sizeof(*out));
    const char *p = s;
    if (strncmp(p, "PREV:", 5) == 0 || strncmp(p, "prev:", 5) == 0) {
        out->on_prev = 1;
        p += 5;
    } else if (strncmp(p, "BOTH:", 5) == 0 || strncmp(p, "both:", 5) == 0) {
        out->on_prev = 2;
        p += 5;
    } else if (strncmp(p, "SAME:", 5) == 0 || strncmp(p, "same:", 5) == 0) {
        out->op = CMP_SAME;
        p += 5;
        uint16_t addr = 0;
        if (parse_hex16(p, &addr) != 0) return -1;
        out->addr = (uint16_t)(addr & 0x7FFu);
        return 0;
    }

    const char *op_pos = NULL;
    int op_len = 0;
    if ((op_pos = strstr(p, "!=")) != NULL) { out->op = CMP_NE; op_len = 2; }
    else if ((op_pos = strstr(p, ">=")) != NULL) { out->op = CMP_GE; op_len = 2; }
    else if ((op_pos = strstr(p, "<=")) != NULL) { out->op = CMP_LE; op_len = 2; }
    else if ((op_pos = strchr(p, '=')) != NULL) { out->op = CMP_EQ; op_len = 1; }
    else return -1;

    char abuf[32];
    size_t alen = (size_t)(op_pos - p);
    if (alen == 0 || alen >= sizeof(abuf)) return -1;
    memcpy(abuf, p, alen);
    abuf[alen] = '\0';
    uint16_t addr = 0;
    if (parse_hex16(abuf, &addr) != 0) return -1;
    uint8_t val = 0;
    if (parse_hex8(op_pos + op_len, &val) != 0) return -1;
    out->addr = (uint16_t)(addr & 0x7FFu);
    out->val = val;
    return 0;
}

static inline int eval_single_cmp(uint8_t v, CmpOp op, uint8_t target) {
    switch (op) {
        case CMP_EQ: return v == target;
        case CMP_NE: return v != target;
        case CMP_GE: return v >= target;
        case CMP_LE: return v <= target;
        default: return 0;
    }
}

static inline int eval_cond(const ByteCond *c, const uint8_t *prev_ram, const uint8_t *after_ram) {
    if (c->op == CMP_SAME) {
        return prev_ram[c->addr] == after_ram[c->addr];
    }
    if (c->on_prev == 1) {
        return eval_single_cmp(prev_ram[c->addr], c->op, c->val);
    }
    if (c->on_prev == 2) {
        return eval_single_cmp(prev_ram[c->addr], c->op, c->val) &&
               eval_single_cmp(after_ram[c->addr], c->op, c->val);
    }
    return eval_single_cmp(after_ram[c->addr], c->op, c->val);
}

int det_add_seen_spec(DetectorConfig *cfg, const char *spec, char *err, size_t errlen) {
    if (cfg->num_seen >= MAX_SEEN_RULES) {
        if (err) snprintf(err, errlen, "too many seen rules (max %d)", MAX_SEEN_RULES);
        return -1;
    }
    const char *colon = strchr(spec, ':');
    if (!colon) {
        if (err) snprintf(err, errlen, "bad seen spec '%s' (expected ADDR:v1,v2,...)", spec);
        return -1;
    }
    char abuf[32];
    size_t alen = (size_t)(colon - spec);
    if (alen == 0 || alen >= sizeof(abuf)) {
        if (err) snprintf(err, errlen, "bad addr in seen spec '%s'", spec);
        return -1;
    }
    memcpy(abuf, spec, alen);
    abuf[alen] = '\0';
    uint16_t addr = 0;
    if (parse_hex16(abuf, &addr) != 0) {
        if (err) snprintf(err, errlen, "bad hex addr '%s'", abuf);
        return -1;
    }

    SeenRule *r = &cfg->seen[cfg->num_seen];
    memset(r, 0, sizeof(*r));
    r->addr = (uint16_t)(addr & 0x7FFu);

    const char *p = colon + 1;
    while (*p) {
        while (*p == ',' || *p == ' ') p++;
        if (!*p) break;
        const char *q = p;
        while (*q && *q != ',' && *q != ' ') q++;
        char vbuf[32];
        size_t vlen = (size_t)(q - p);
        if (vlen >= sizeof(vbuf)) {
            if (err) snprintf(err, errlen, "bad token in seen spec '%s'", spec);
            return -1;
        }
        memcpy(vbuf, p, vlen);
        vbuf[vlen] = '\0';
        char *dash = strchr(vbuf, '-');
        if (dash) {
            *dash = '\0';
            uint8_t lo = 0, hi = 0;
            if (parse_hex8(vbuf, &lo) != 0 || parse_hex8(dash + 1, &hi) != 0 || lo > hi) {
                if (err) snprintf(err, errlen, "bad range in seen spec '%s'", spec);
                return -1;
            }
            for (int v = lo; v <= hi; v++) {
                r->allowed[v >> 6] |= (1ULL << (v & 63));
            }
        } else {
            uint8_t v = 0;
            if (parse_hex8(vbuf, &v) != 0) {
                if (err) snprintf(err, errlen, "bad byte '%s' in seen spec", vbuf);
                return -1;
            }
            r->allowed[v >> 6] |= (1ULL << (v & 63));
        }
        p = q;
    }
    cfg->num_seen++;
    return 0;
}

int det_load_seen_file(DetectorConfig *cfg, const char *path, char *err, size_t errlen) {
    FILE *f = fopen(path, "r");
    if (!f) {
        if (err) snprintf(err, errlen, "cannot open seen file '%s'", path);
        return -1;
    }
    char line[2048];
    while (fgets(line, sizeof(line), f)) {
        size_t n = strlen(line);
        while (n > 0 && (line[n - 1] == '\n' || line[n - 1] == '\r' || line[n - 1] == ' ')) {
            line[--n] = '\0';
        }
        if (n == 0 || line[0] == '#') continue;
        if (det_add_seen_spec(cfg, line, err, errlen) != 0) {
            fclose(f);
            return -1;
        }
    }
    fclose(f);
    return 0;
}

int det_add_bound_spec(DetectorConfig *cfg, const char *spec, int is_min, char *err, size_t errlen) {
    if (cfg->num_bounds >= MAX_BOUND_RULES) {
        if (err) snprintf(err, errlen, "too many bound rules");
        return -1;
    }
    char copy[256];
    snprintf(copy, sizeof(copy), "%s", spec);
    char *at = strchr(copy, '@');
    BoundRule *r = &cfg->bounds[cfg->num_bounds];
    memset(r, 0, sizeof(*r));
    r->is_min = (uint8_t)(is_min ? 1 : 0);
    if (at) {
        *at = '\0';
        if (parse_cond(at + 1, &r->gate) != 0) {
            if (err) snprintf(err, errlen, "bad gate in bound spec '%s'", spec);
            return -1;
        }
        r->has_gate = 1;
    }
    char *colon = strchr(copy, ':');
    if (!colon) {
        if (err) snprintf(err, errlen, "bad bound spec '%s' (expected ADDR:VAL[@GATE])", spec);
        return -1;
    }
    *colon = '\0';
    uint16_t addr = 0;
    uint8_t lim = 0;
    if (parse_hex16(copy, &addr) != 0 || parse_hex8(colon + 1, &lim) != 0) {
        if (err) snprintf(err, errlen, "bad hex in bound spec '%s'", spec);
        return -1;
    }
    r->addr = (uint16_t)(addr & 0x7FFu);
    r->limit = lim;
    cfg->num_bounds++;
    return 0;
}

int det_add_allnz_spec(DetectorConfig *cfg, const char *spec, char *err, size_t errlen) {
    if (cfg->num_allnz >= MAX_ALLNZ_RULES) {
        if (err) snprintf(err, errlen, "too many all-nz rules");
        return -1;
    }
    char copy[256];
    snprintf(copy, sizeof(copy), "%s", spec);
    char *at = strchr(copy, '@');
    AllNzRule *r = &cfg->allnz[cfg->num_allnz];
    memset(r, 0, sizeof(*r));
    if (at) {
        *at = '\0';
        if (parse_cond(at + 1, &r->gate) != 0) {
            if (err) snprintf(err, errlen, "bad gate in all-nz spec '%s'", spec);
            return -1;
        }
        r->has_gate = 1;
    }
    char *colon = strchr(copy, ':');
    if (!colon) {
        if (err) snprintf(err, errlen, "bad all-nz spec '%s' (expected ADDR:LEN[@GATE])", spec);
        return -1;
    }
    *colon = '\0';
    uint16_t addr = 0;
    if (parse_hex16(copy, &addr) != 0) {
        if (err) snprintf(err, errlen, "bad addr in all-nz spec '%s'", spec);
        return -1;
    }
    unsigned long len = strtoul(colon + 1, NULL, 10);
    if (len == 0 || (addr & 0x7FFu) + len > 2048u) {
        if (err) snprintf(err, errlen, "bad len in all-nz spec '%s'", spec);
        return -1;
    }
    r->addr = (uint16_t)(addr & 0x7FFu);
    r->len = (uint16_t)len;
    cfg->num_allnz++;
    return 0;
}

/* Format: HI:LO:MAX_INC[:MAX_DEC[@GATE1,GATE2,...]] */
int det_add_pos_spec(DetectorConfig *cfg, const char *spec, char *err, size_t errlen) {
    if (cfg->num_pos >= MAX_POS_RULES) {
        if (err) snprintf(err, errlen, "too many pos rules");
        return -1;
    }
    char copy[512];
    snprintf(copy, sizeof(copy), "%s", spec);
    PosLimitRule *r = &cfg->pos[cfg->num_pos];
    memset(r, 0, sizeof(*r));
    r->max_dec = -1;

    char *at = strchr(copy, '@');
    if (at) {
        *at = '\0';
        char *gp = at + 1;
        while (*gp) {
            char *comma = strchr(gp, ',');
            if (comma) *comma = '\0';
            if (r->num_gates >= MAX_POS_GATES) {
                if (err) snprintf(err, errlen, "too many gates in pos spec");
                return -1;
            }
            if (parse_cond(gp, &r->gates[r->num_gates]) != 0) {
                if (err) snprintf(err, errlen, "bad gate '%s' in pos spec", gp);
                return -1;
            }
            r->num_gates++;
            if (!comma) break;
            gp = comma + 1;
        }
    }

    char *c1 = strchr(copy, ':');
    if (!c1) goto bad;
    *c1 = '\0';
    char *c2 = strchr(c1 + 1, ':');
    if (!c2) goto bad;
    *c2 = '\0';
    char *c3 = strchr(c2 + 1, ':');
    if (c3) *c3 = '\0';

    uint16_t hi = 0, lo = 0;
    if (parse_hex16(copy, &hi) != 0 || parse_hex16(c1 + 1, &lo) != 0) goto bad;
    r->hi_addr = (uint16_t)(hi & 0x7FFu);
    r->lo_addr = (uint16_t)(lo & 0x7FFu);
    r->max_inc = (int32_t)strtol(c2 + 1, NULL, 10);
    if (c3) r->max_dec = (int32_t)strtol(c3 + 1, NULL, 10);
    cfg->num_pos++;
    return 0;
bad:
    if (err) snprintf(err, errlen, "bad pos spec '%s' (expected HI:LO:MAX_INC[:MAX_DEC][@GATES])", spec);
    return -1;
}

int det_add_goal_spec(DetectorConfig *cfg, const char *spec, char *err, size_t errlen) {
    if (cfg->num_goals >= MAX_GOAL_RULES) {
        if (err) snprintf(err, errlen, "too many goal rules");
        return -1;
    }
    char copy[512];
    snprintf(copy, sizeof(copy), "%s", spec);
    GoalRule *r = &cfg->goals[cfg->num_goals];
    memset(r, 0, sizeof(*r));
    char *p = copy;
    while (*p) {
        char *comma = strchr(p, ',');
        if (comma) *comma = '\0';
        if (r->num_conds >= MAX_GOAL_CONDS) {
            if (err) snprintf(err, errlen, "too many conditions in goal");
            return -1;
        }
        if (parse_cond(p, &r->conds[r->num_conds]) != 0) {
            if (err) snprintf(err, errlen, "bad cond '%s' in goal", p);
            return -1;
        }
        r->num_conds++;
        if (!comma) break;
        p = comma + 1;
    }
    if (r->num_conds == 0) {
        if (err) snprintf(err, errlen, "empty goal spec");
        return -1;
    }
    cfg->num_goals++;
    return 0;
}

int det_add_change_spec(DetectorConfig *cfg, const char *spec, char *err, size_t errlen) {
    if (cfg->num_changes >= MAX_CHANGE_RULES) {
        if (err) snprintf(err, errlen, "too many change rules");
        return -1;
    }
    char copy[128];
    snprintf(copy, sizeof(copy), "%s", spec);
    char *colon = strchr(copy, ':');
    uint16_t lo = 0, hi = 0;
    if (colon) {
        *colon = '\0';
        if (parse_hex16(copy, &lo) != 0 || parse_hex16(colon + 1, &hi) != 0) {
            if (err) snprintf(err, errlen, "bad change range '%s'", spec);
            return -1;
        }
    } else {
        if (parse_hex16(copy, &lo) != 0) {
            if (err) snprintf(err, errlen, "bad change addr '%s'", spec);
            return -1;
        }
        hi = lo;
    }
    lo &= 0x7FFu;
    hi &= 0x7FFu;
    if (lo > hi) {
        if (err) snprintf(err, errlen, "inverted change range '%s'", spec);
        return -1;
    }
    cfg->changes[cfg->num_changes].lo_addr = lo;
    cfg->changes[cfg->num_changes].hi_addr = hi;
    cfg->num_changes++;
    return 0;
}

void lift_to_gap_state(const LiftState *src, GapState *dst) {
    memset(dst, 0, sizeof(*dst));
    memcpy(dst->ram, src->ram, LIFT_RAM_SIZE);
    dst->a = src->a;
    dst->x = src->x;
    dst->y = src->y;
    dst->s = src->s;
    dst->p = src->p;
    dst->nmi_enabled = src->nmi_enabled;
    dst->vblank = src->vblank;
    dst->strobe = src->strobe;
    dst->shift[0] = src->shift[0];
    dst->shift[1] = src->shift[1];
    dst->pc = src->pc;
    dst->idle_pc = src->idle_pc;
    dst->idle_s = src->idle_s;
    dst->vram_inc32 = src->vram_inc32;
    dst->ppu_w = src->ppu_w;
    dst->ppu_buf = src->ppu_buf;
    dst->ppu_v = src->ppu_v;
    dst->ppu_t = src->ppu_t;
}

int det_check_step(const LiftRom *rom, const DetectorConfig *cfg,
                   const LiftState *before, const LiftState *after,
                   uint8_t pad1, uint8_t pad2, LiftError err,
                   const LiftStepInfo *opt_info, const SafetyResult *opt_safety,
                   DetectorHit *hit) {
    /* Exact Theorem R1 instruction-boundary safety checks (highest priority) */
    if (opt_safety && opt_safety->violations != 0) {
        uint32_t v = opt_safety->violations;
        memset(hit, 0, sizeof(*hit));
        hit->lift_err = err;
        hit->safety = *opt_safety;
        hit->addr = opt_safety->first_addr;
        hit->new_val = opt_safety->first_val;
        if (opt_info) {
            hit->step_info = *opt_info;
        }
        hit->step_info.err_pc = opt_safety->first_pc;
        hit->step_info.err_addr = opt_safety->first_addr;
        hit->step_info.err_opcode = opt_safety->first_op;
        hit->step_info.min_sp = opt_safety->min_sp;
        hit->step_info.max_sp = opt_safety->max_sp;

        if (v & SAFETY_BIT_PC_RANGE) hit->kind = DET_PC_LEFT_ROM;
        else if (v & SAFETY_BIT_UNOFFICIAL) hit->kind = DET_UNOFFICIAL_OP;
        else if (v & SAFETY_BIT_I_CLEAR) hit->kind = DET_I_FLAG_CLEAR;
        else if (v & SAFETY_BIT_BRK) hit->kind = DET_BRK_EXEC;
        else if (v & SAFETY_BIT_RMW_4016) hit->kind = DET_RMW_4016;
        else if (v & SAFETY_BIT_DMC_START) hit->kind = DET_DMC_START;
        else if (v & SAFETY_BIT_NMI_NEST) hit->kind = DET_NMI_NEST;
        else if (v & SAFETY_BIT_NMI_NO_2002) hit->kind = DET_NMI_NO_2002;
        else if (v & SAFETY_BIT_SP_RANGE) hit->kind = DET_SP_RANGE;
        else hit->kind = DET_NMI_SIDE_COND;
        return 1;
    }

    if (err != LIFT_OK) {
        memset(hit, 0, sizeof(*hit));
        hit->lift_err = err;
        if (opt_info) hit->step_info = *opt_info;
        if (err == LIFT_ERR_PC_OUT_OF_ROM || err == LIFT_ERR_JUMP_RAM) {
            hit->kind = DET_PC_LEFT_ROM;
        } else if (err == LIFT_ERR_UNOFFICIAL_OPCODE) {
            hit->kind = DET_UNOFFICIAL_OP;
        } else if (err == LIFT_ERR_SP_OUT_OF_RANGE || err == LIFT_ERR_SP_WRAP) {
            hit->kind = DET_SP_RANGE;
        } else if (err == LIFT_ERR_NO_2002_READ || err == LIFT_ERR_NMI_DISABLED_AT_RTI ||
                   err == LIFT_ERR_NMI_NOT_ENABLED) {
            hit->kind = DET_NMI_NO_2002;
        } else if (err == LIFT_ERR_EARLY_NMI_ENABLE || err == LIFT_ERR_RTI_BAD_RETURN) {
            hit->kind = DET_NMI_NEST;
        } else {
            hit->kind = DET_NMI_SIDE_COND;
        }
        return 1;
    }

    /* Stack range check: exact info or fast canary below sp_min */
    if (cfg->check_sp) {
        if (opt_info) {
            if (opt_info->min_sp < cfg->sp_min || opt_info->max_sp > cfg->sp_max) {
                memset(hit, 0, sizeof(*hit));
                hit->kind = DET_SP_RANGE;
                hit->lift_err = LIFT_ERR_SP_OUT_OF_RANGE;
                hit->step_info = *opt_info;
                return 1;
            }
        } else if (cfg->sp_min > 0) {
            uint16_t lo = (uint16_t)(cfg->sp_min >= 16u ? cfg->sp_min - 16u : 0u);
            uint16_t len = (uint16_t)(cfg->sp_min - lo);
            if (memcmp(before->ram + 0x100u + lo, after->ram + 0x100u + lo, len) != 0 ||
                after->s < cfg->sp_min || after->s > cfg->sp_max) {
                /* Verify with exact lift_step to eliminate false positives */
                LiftState tmp = *before;
                LiftConfig lcfg = lift_default_config();
                lcfg.sp_min = cfg->sp_min;
                lcfg.sp_max = cfg->sp_max;
                LiftStepInfo info;
                LiftError verr = lift_step(rom, &lcfg, &tmp, pad1, pad2, &info);
                if (verr != LIFT_OK || info.min_sp < cfg->sp_min || info.max_sp > cfg->sp_max) {
                    memset(hit, 0, sizeof(*hit));
                    hit->kind = (verr == LIFT_ERR_SP_OUT_OF_RANGE || verr == LIFT_ERR_SP_WRAP ||
                                 info.min_sp < cfg->sp_min || info.max_sp > cfg->sp_max)
                                    ? DET_SP_RANGE : DET_NMI_SIDE_COND;
                    hit->lift_err = (verr != LIFT_OK) ? verr : LIFT_ERR_SP_OUT_OF_RANGE;
                    hit->step_info = info;
                    return 1;
                }
            }
        }
    }

    const uint8_t *pram = before->ram;
    const uint8_t *aram = after->ram;

    /* Goal rules (highest priority after CPU/SP errors) */
    for (int i = 0; i < cfg->num_goals; i++) {
        const GoalRule *g = &cfg->goals[i];
        int ok = 1;
        for (int j = 0; j < g->num_conds; j++) {
            if (!eval_cond(&g->conds[j], pram, aram)) {
                ok = 0;
                break;
            }
        }
        if (ok) {
            memset(hit, 0, sizeof(*hit));
            hit->kind = DET_GOAL;
            hit->rule_idx = i;
            hit->addr = g->conds[0].addr;
            hit->old_val = pram[hit->addr];
            hit->new_val = aram[hit->addr];
            return 1;
        }
    }

    /* Unseen value rules */
    for (int i = 0; i < cfg->num_seen; i++) {
        const SeenRule *r = &cfg->seen[i];
        uint8_t v = aram[r->addr];
        if (!(r->allowed[v >> 6] & (1ULL << (v & 63u)))) {
            memset(hit, 0, sizeof(*hit));
            hit->kind = DET_UNSEEN_VAL;
            hit->rule_idx = i;
            hit->addr = r->addr;
            hit->old_val = pram[r->addr];
            hit->new_val = v;
            return 1;
        }
    }

    /* Bound rules */
    for (int i = 0; i < cfg->num_bounds; i++) {
        const BoundRule *r = &cfg->bounds[i];
        if (r->has_gate && !eval_cond(&r->gate, pram, aram)) continue;
        uint8_t v = aram[r->addr];
        if ((!r->is_min && v > r->limit) || (r->is_min && v < r->limit)) {
            memset(hit, 0, sizeof(*hit));
            hit->kind = r->is_min ? DET_BOUND_MIN : DET_BOUND_MAX;
            hit->rule_idx = i;
            hit->addr = r->addr;
            hit->old_val = pram[r->addr];
            hit->new_val = v;
            return 1;
        }
    }

    /* All-nonzero rules */
    for (int i = 0; i < cfg->num_allnz; i++) {
        const AllNzRule *r = &cfg->allnz[i];
        if (r->has_gate && !eval_cond(&r->gate, pram, aram)) continue;
        int all = 1;
        for (uint16_t k = 0; k < r->len; k++) {
            if (aram[r->addr + k] == 0) {
                all = 0;
                break;
            }
        }
        if (all) {
            memset(hit, 0, sizeof(*hit));
            hit->kind = DET_ALL_NONZERO;
            hit->rule_idx = i;
            hit->addr = r->addr;
            hit->addr2 = (uint16_t)(r->addr + r->len - 1u);
            hit->old_val = pram[r->addr];
            hit->new_val = aram[r->addr];
            return 1;
        }
    }

    /* Position-limit rules */
    for (int i = 0; i < cfg->num_pos; i++) {
        const PosLimitRule *r = &cfg->pos[i];
        int ok = 1;
        for (int j = 0; j < r->num_gates; j++) {
            if (!eval_cond(&r->gates[j], pram, aram)) {
                ok = 0;
                break;
            }
        }
        if (!ok) continue;
        int32_t p0 = (int32_t)(((uint32_t)pram[r->hi_addr] << 8) | pram[r->lo_addr]);
        int32_t p1 = (int32_t)(((uint32_t)aram[r->hi_addr] << 8) | aram[r->lo_addr]);
        int32_t d = p1 - p0;
        if (d > r->max_inc || (r->max_dec >= 0 && -d > r->max_dec)) {
            memset(hit, 0, sizeof(*hit));
            hit->kind = DET_POS_LIMIT;
            hit->rule_idx = i;
            hit->addr = r->hi_addr;
            hit->addr2 = r->lo_addr;
            hit->old_val = pram[r->lo_addr];
            hit->new_val = aram[r->lo_addr];
            hit->delta = d;
            return 1;
        }
    }

    /* Changed-range rules */
    for (int i = 0; i < cfg->num_changes; i++) {
        const ChangeRangeRule *r = &cfg->changes[i];
        for (uint16_t a = r->lo_addr; a <= r->hi_addr; a++) {
            if (pram[a] != aram[a]) {
                memset(hit, 0, sizeof(*hit));
                hit->kind = DET_RANGE_CHANGE;
                hit->rule_idx = i;
                hit->addr = a;
                hit->old_val = pram[a];
                hit->new_val = aram[a];
                return 1;
            }
        }
    }

    return 0;
}

void det_attribute_hit(const LiftRom *lrom, const GapRom *grom,
                       const DetectorConfig *cfg,
                       const LiftState *before, uint8_t pad1, uint8_t pad2,
                       DetectorHit *hit) {
    /* 1. Re-run with lift_step to get full LiftStepInfo */
    LiftState ltmp = *before;
    LiftConfig lcfg = lift_default_config();
    lcfg.sp_min = cfg->sp_min;
    lcfg.sp_max = cfg->sp_max;
    LiftStepInfo info;
    LiftError err = lift_step(lrom, &lcfg, &ltmp, pad1, pad2, &info);
    hit->lift_err = err;
    hit->step_info = info;
    if (hit->safety.violations != 0) {
        hit->step_info.err_pc = hit->safety.first_pc;
        hit->step_info.err_addr = hit->safety.first_addr;
        hit->step_info.err_opcode = hit->safety.first_op;
        hit->step_info.min_sp = hit->safety.min_sp;
        hit->step_info.max_sp = hit->safety.max_sp;
    }

    /* 2. Re-run with gap_step + GapWatch to record exact write PCs */
    GapState gst;
    lift_to_gap_state(before, &gst);
    GapWatch w;
    memset(&w, 0, sizeof(w));
    w.events = hit->writes;
    w.cap = MAX_ATTR_EVENTS;

    if (hit->kind == DET_UNSEEN_VAL || hit->kind == DET_BOUND_MAX ||
        hit->kind == DET_BOUND_MIN || hit->kind == DET_RANGE_CHANGE) {
        gap_watch_add(&w, hit->addr);
    } else if (hit->kind == DET_POS_LIMIT) {
        gap_watch_add(&w, hit->addr);
        gap_watch_add(&w, hit->addr2);
    } else if (hit->kind == DET_ALL_NONZERO) {
        for (uint16_t a = hit->addr; a <= hit->addr2; a++) gap_watch_add(&w, a);
    } else if (hit->kind == DET_GOAL) {
        const GoalRule *g = &cfg->goals[hit->rule_idx];
        for (int j = 0; j < g->num_conds; j++) gap_watch_add(&w, g->conds[j].addr);
    } else if (hit->kind == DET_SP_RANGE) {
        for (uint16_t a = 0x100u; a < 0x200u; a++) gap_watch_add(&w, a);
    }
    for (int i = 0; i < cfg->num_extra_watch; i++) {
        gap_watch_add(&w, cfg->extra_watch[i]);
    }

    gap_step(grom, &gst, pad1, pad2, &w, 500000u);
    hit->num_writes = w.count;
    hit->writes_overflow = w.overflow;
}

const char *det_kind_name(DetectorKind k) {
    switch (k) {
        case DET_NONE: return "none";
        case DET_PC_LEFT_ROM: return "pc_left_rom";
        case DET_UNOFFICIAL_OP: return "unofficial_op";
        case DET_SP_RANGE: return "sp_range";
        case DET_NMI_SIDE_COND: return "nmi_side_cond";
        case DET_UNSEEN_VAL: return "unseen_val";
        case DET_BOUND_MAX: return "bound_max";
        case DET_BOUND_MIN: return "bound_min";
        case DET_ALL_NONZERO: return "all_nonzero";
        case DET_POS_LIMIT: return "pos_limit";
        case DET_GOAL: return "goal";
        case DET_RANGE_CHANGE: return "range_change";
        case DET_I_FLAG_CLEAR: return "i_flag_clear";
        case DET_BRK_EXEC: return "brk_exec";
        case DET_RMW_4016: return "rmw_4016";
        case DET_DMC_START: return "dmc_start";
        case DET_NMI_NEST: return "nmi_nest";
        case DET_NMI_NO_2002: return "nmi_no_2002";
        default: return "unknown";
    }
}

void det_safety_counts_add(SafetyCounts *dst, uint32_t v) {
    if (!v) return;
    if (v & SAFETY_BIT_PC_RANGE)    dst->pc_range++;
    if (v & SAFETY_BIT_I_CLEAR)     dst->i_clear++;
    if (v & SAFETY_BIT_BRK)         dst->brk_exec++;
    if (v & SAFETY_BIT_RMW_4016)    dst->rmw_4016++;
    if (v & SAFETY_BIT_DMC_START)   dst->dmc_start++;
    if (v & SAFETY_BIT_NMI_NEST)    dst->nmi_nest++;
    if (v & SAFETY_BIT_NMI_NO_2002) dst->nmi_no_2002++;
    if (v & SAFETY_BIT_UNOFFICIAL)  dst->unofficial_op++;
    if (v & SAFETY_BIT_SP_RANGE)    dst->sp_range++;
}

void det_safety_counts_format(const SafetyCounts *c, char *buf, size_t buflen) {
    snprintf(buf, buflen,
             "pc_outside_8000_fffd=%llu i_flag_clear=%llu brk_exec=%llu "
             "rmw_4016=%llu dmc_start=%llu nmi_nest=%llu nmi_no_2002=%llu "
             "unofficial_op=%llu sp_range=%llu",
             (unsigned long long)c->pc_range,
             (unsigned long long)c->i_clear,
             (unsigned long long)c->brk_exec,
             (unsigned long long)c->rmw_4016,
             (unsigned long long)c->dmc_start,
             (unsigned long long)c->nmi_nest,
             (unsigned long long)c->nmi_no_2002,
             (unsigned long long)c->unofficial_op,
             (unsigned long long)c->sp_range);
}

void det_format_pad(uint8_t v, char out[9]) {
    static const char ch[8] = {'R', 'L', 'D', 'U', 'T', 'S', 'B', 'A'};
    static const uint8_t bit[8] = {0x80u, 0x40u, 0x20u, 0x10u, 0x08u, 0x04u, 0x02u, 0x01u};
    for (int i = 0; i < 8; i++) out[i] = (v & bit[i]) ? ch[i] : '.';
    out[8] = '\0';
}

int det_write_step_pad(const char *path, const uint8_t *p1, const uint8_t *p2, size_t len) {
    FILE *f = fopen(path, "w");
    if (!f) return -1;
    char b1[9], b2[9];
    for (size_t i = 0; i < len; i++) {
        det_format_pad(p1[i], b1);
        det_format_pad(p2[i], b2);
        fprintf(f, "%s|%s\n", b1, b2);
    }
    fclose(f);
    return 0;
}

uint64_t det_hit_signature(const DetectorHit *hit) {
    uint64_t h = 14695981039346656037ULL;
    #define MIX(val) do { h ^= (uint64_t)(val); h *= 1099511628211ULL; } while (0)
    MIX(hit->kind);
    MIX(hit->rule_idx);
    MIX(hit->addr);
    MIX(hit->addr2);
    if (hit->kind == DET_UNSEEN_VAL || hit->kind == DET_BOUND_MAX ||
        hit->kind == DET_BOUND_MIN || hit->kind == DET_RANGE_CHANGE) {
        MIX(hit->new_val);
    } else if (hit->kind == DET_POS_LIMIT) {
        MIX((uint32_t)hit->delta);
    } else if (hit->kind == DET_PC_LEFT_ROM || hit->kind == DET_UNOFFICIAL_OP ||
               hit->kind == DET_NMI_SIDE_COND || hit->kind == DET_I_FLAG_CLEAR ||
               hit->kind == DET_BRK_EXEC || hit->kind == DET_RMW_4016 ||
               hit->kind == DET_DMC_START || hit->kind == DET_NMI_NEST ||
               hit->kind == DET_NMI_NO_2002) {
        MIX(hit->lift_err);
        MIX(hit->step_info.err_pc);
        MIX(hit->step_info.err_addr);
        MIX(hit->step_info.err_opcode);
        MIX(hit->new_val);
    } else if (hit->kind == DET_SP_RANGE) {
        MIX(hit->step_info.min_sp);
        MIX(hit->step_info.max_sp);
    }
    /* Mix unique write PCs */
    uint16_t seen_pcs[32];
    int n_pcs = 0;
    for (size_t i = 0; i < hit->num_writes && n_pcs < 32; i++) {
        uint16_t pc = hit->writes[i].pc;
        int dup = 0;
        for (int j = 0; j < n_pcs; j++) if (seen_pcs[j] == pc) { dup = 1; break; }
        if (!dup) {
            seen_pcs[n_pcs++] = pc;
            MIX(pc);
            MIX(hit->writes[i].addr);
        }
    }
    #undef MIX
    return h;
}

void det_format_writes(const DetectorHit *hit, char *buf, size_t buflen) {
    if (buflen == 0) return;
    buf[0] = '\0';
    size_t pos = 0;
    size_t max_show = hit->num_writes < 16 ? hit->num_writes : 16;
    for (size_t i = 0; i < max_show; i++) {
        const GapWriteEvent *e = &hit->writes[i];
        int n = snprintf(buf + pos, buflen - pos, "%s$%04X:$%04X(%02X->%02X)",
                         i ? ";" : "", e->pc, e->addr, e->old_val, e->new_val);
        if (n < 0 || (size_t)n >= buflen - pos) break;
        pos += (size_t)n;
    }
    if (hit->num_writes > max_show && pos + 8 < buflen) {
        snprintf(buf + pos, buflen - pos, ";...(%zu)", hit->num_writes);
    }
}
