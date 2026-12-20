#include "step.h"
#include "decode.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* Flag bit positions in P (NV-BDIZC). */
#define BIT_C 0
#define BIT_Z 1
#define BIT_I 2
#define BIT_D 3
#define BIT_B 4
#define BIT_U 5
#define BIT_V 6
#define BIT_N 7

#define MASK_C 0x01u
#define MASK_Z 0x02u
#define MASK_I 0x04u
#define MASK_D 0x08u
#define MASK_B 0x10u
#define MASK_U 0x20u
#define MASK_V 0x40u
#define MASK_N 0x80u

/* Fork diagnostic kinds (stored in DiagEntry.reason when recording forks). */
enum {
    FORK_BRANCH_N = 1,
    FORK_BRANCH_V = 2,
    FORK_BRANCH_C = 3,
    FORK_BRANCH_Z = 4,
    FORK_JMP_IND  = 5,
    FORK_RTS      = 6,
    FORK_RTI      = 7,
    FORK_READ_LIM = 8,
    FORK_WEAK_WR  = 9
};

/* Register provenance: links A/X/Y back to an unmodified RAM byte (or masked byte). */
enum {
    RSRC_NONE    = 0,
    RSRC_RAM     = 1, /* reg == RAM[addr] */
    RSRC_AND_RAM = 2  /* reg == RAM[addr] & and_mask */
};

typedef struct {
    uint8_t  kind;
    uint8_t  and_mask;
    uint16_t addr;
} RegSrc;

enum {
    ZP_NONE    = 0,
    ZP_REG     = 1, /* Z = (reg[r] == 0) */
    ZP_RAM     = 2, /* Z = (RAM[addr] == 0) */
    ZP_CMP     = 3, /* Z = (reg[r] == cmp_rhs) */
    ZP_BIT_AND = 4  /* Z = ((RAM[addr] & bit_mask) == 0) */
};

enum {
    NP_NONE = 0,
    NP_REG  = 1, /* N = bit7(reg[r]) */
    NP_RAM  = 2  /* N = bit7(RAM[addr]) */
};

enum {
    CP_NONE    = 0,
    CP_CMP     = 1, /* C = (reg[r] >= cmp_rhs) */
    CP_BIT_RAM = 2  /* C = bit(RAM[addr], bit_pos) */
};

enum {
    VP_NONE    = 0,
    VP_BIT_RAM = 1  /* V = bit6(RAM[addr]) */
};

typedef struct {
    RegSrc   reg_src[3]; /* 0=A, 1=X, 2=Y */
    uint8_t  z_kind;
    uint8_t  z_reg;
    uint8_t  z_bit_mask;
    uint16_t z_addr;
    Ab       z_cmp_rhs;
    uint16_t z_rhs_ram; /* 0xFFFF if none */

    uint8_t  n_kind;
    uint8_t  n_reg;
    uint16_t n_addr;

    uint8_t  c_kind;
    uint8_t  c_reg;
    uint8_t  c_bit_pos;
    uint16_t c_addr;
    Ab       c_cmp_rhs;
    uint16_t c_rhs_ram; /* 0xFFFF if none */

    uint8_t  v_kind;
    uint16_t v_addr;
} Provenance;

/* Side-condition tracking per path (docs/optimality.md section 2). */
typedef struct {
    uint8_t  disabled;         /* NMI has been disabled by a write to $2000 with bit 7 = 0 */
    uint8_t  read_2002;        /* $2002 has been definitely read while disabled */
    uint8_t  enabled;          /* NMI has been re-enabled by a write to $2000 with bit 7 = 1 */
    uint8_t  entry_s;          /* S at idle loop before NMI entry */
    uint16_t idle_pc;          /* PC at idle loop before NMI entry */
} SideCond;

/*
 * Transient 2C02 PPU register slice for CHR-ROM reads through $2006/$2007
 * while rendering is disabled ($2001 bits 3-4 == 0).
 * Initialized to all-unknown at NMI entry (sound over-approximation across frames).
 * Reference: https://www.nesdev.org/wiki/PPU_registers
 */
typedef struct {
    uint8_t  render_on;  /* AF_0 = disabled, AF_1 = enabled, AF_UNK = unknown */
    uint8_t  w;          /* AF_0, AF_1, AF_UNK (write toggle for $2005/$2006) */
    uint8_t  inc32;      /* AF_0 = +1, AF_1 = +32, AF_UNK = unknown ($2000.2) */
    uint8_t  t_hi_known;
    uint8_t  t_hi;       /* 6-bit high byte from first $2006 write */
    uint8_t  v_known;
    uint16_t v;          /* 14-bit VRAM address */
    Ab       read_buf;   /* buffered $2007 read latch */
} PpuTransient;

static inline void ppu_trans_unknown(PpuTransient *p) {
    p->render_on = AF_UNK;
    p->w = AF_UNK;
    p->inc32 = AF_UNK;
    p->t_hi_known = 0u;
    p->t_hi = 0u;
    p->v_known = 0u;
    p->v = 0u;
    p->read_buf = ab_top();
}

static inline bool ppu_trans_subset(const PpuTransient *a, const PpuTransient *b) {
    if ((a->render_on & b->render_on) != a->render_on) return false;
    if ((a->w & b->w) != a->w) return false;
    if ((a->inc32 & b->inc32) != a->inc32) return false;
    if (b->t_hi_known && (!a->t_hi_known || a->t_hi != b->t_hi)) return false;
    if (b->v_known && (!a->v_known || a->v != b->v)) return false;
    return ab_subset(a->read_buf, b->read_buf);
}

typedef struct {
    AbsState     st;
    Provenance   prov;
    SideCond     sc;
    PpuTransient ppu;
    uint32_t     instrs;
    uint32_t     forks_on_path;
} ExecPath;

static inline void prov_clear(Provenance *p) {
    memset(p, 0, sizeof(*p));
    p->z_rhs_ram = 0xFFFFu;
    p->c_rhs_ram = 0xFFFFu;
}

static inline Ab *reg_ptr(AbsState *st, int r) {
    if (r == 0) return &st->a;
    if (r == 1) return &st->x;
    return &st->y;
}

static inline void prov_on_write_ram(Provenance *p, uint16_t addr) {
    addr &= 0x7FFu;
    for (int i = 0; i < 3; i++) {
        if (p->reg_src[i].kind != RSRC_NONE && p->reg_src[i].addr == addr) {
            p->reg_src[i].kind = RSRC_NONE;
        }
    }
    if ((p->z_kind == ZP_RAM || p->z_kind == ZP_BIT_AND) && p->z_addr == addr) {
        p->z_kind = ZP_NONE;
    }
    if (p->z_kind == ZP_CMP && p->z_rhs_ram == addr) {
        p->z_rhs_ram = 0xFFFFu;
    }
    if (p->n_kind == NP_RAM && p->n_addr == addr) {
        p->n_kind = NP_NONE;
    }
    if (p->c_kind == CP_BIT_RAM && p->c_addr == addr) {
        p->c_kind = CP_NONE;
    }
    if (p->c_kind == CP_CMP && p->c_rhs_ram == addr) {
        p->c_rhs_ram = 0xFFFFu;
    }
    if (p->v_kind == VP_BIT_RAM && p->v_addr == addr) {
        p->v_kind = VP_NONE;
    }
}

static inline void prov_on_weak_write_ram(Provenance *p) {
    for (int i = 0; i < 3; i++) {
        p->reg_src[i].kind = RSRC_NONE;
    }
    if (p->z_kind == ZP_RAM || p->z_kind == ZP_BIT_AND) p->z_kind = ZP_NONE;
    if (p->z_kind == ZP_CMP) p->z_rhs_ram = 0xFFFFu;
    if (p->n_kind == NP_RAM) p->n_kind = NP_NONE;
    if (p->c_kind == CP_BIT_RAM) p->c_kind = CP_NONE;
    if (p->c_kind == CP_CMP) p->c_rhs_ram = 0xFFFFu;
    if (p->v_kind == VP_BIT_RAM) p->v_kind = VP_NONE;
}

static inline void prov_on_write_reg(Provenance *p, uint8_t r) {
    p->reg_src[r].kind = RSRC_NONE;
    if ((p->z_kind == ZP_REG || p->z_kind == ZP_CMP) && p->z_reg == r) {
        p->z_kind = ZP_NONE;
    }
    if (p->n_kind == NP_REG && p->n_reg == r) {
        p->n_kind = NP_NONE;
    }
    if (p->c_kind == CP_CMP && p->c_reg == r) {
        p->c_kind = CP_NONE;
    }
}

static inline void set_flag(AbsState *st, int bit, uint8_t f) {
    st->p = ab_set_bit(st->p, bit, f);
}

static inline uint8_t get_flag(const AbsState *st, int bit) {
    return af_from_bit(st->p, bit);
}

static inline void set_nz_reg(ExecPath *ep, uint8_t r, Ab v) {
    set_flag(&ep->st, BIT_Z, ab_flag_z(v));
    set_flag(&ep->st, BIT_N, ab_flag_n(v));
    ep->prov.z_kind = ZP_REG;
    ep->prov.z_reg  = r;
    ep->prov.n_kind = NP_REG;
    ep->prov.n_reg  = r;
}

/* Diagnostics helpers. */
void step_diag_init(StepDiag *d) {
    memset(d, 0, sizeof(*d));
}

static void diag_record(
    DiagEntry *arr, uint32_t *count, uint64_t *total,
    uint16_t pc, uint8_t opcode, uint8_t reason, uint8_t sub_reason,
    uint8_t val, uint8_t mask, uint16_t src_addr, uint64_t spawned
) {
    (*total)++;
    for (uint32_t i = 0; i < *count; i++) {
        if (arr[i].pc == pc && arr[i].opcode == opcode &&
            arr[i].reason == reason && arr[i].sub_reason == sub_reason) {
            arr[i].count++;
            arr[i].spawned += spawned;
            return;
        }
    }
    if (*count < DIAG_CAP) {
        DiagEntry *e = &arr[(*count)++];
        e->pc = pc;
        e->opcode = opcode;
        e->reason = reason;
        e->sub_reason = sub_reason;
        e->sample_val = val;
        e->sample_mask = mask;
        e->sample_addr = src_addr;
        e->count = 1;
        e->spawned = spawned;
    }
}

const char *giveup_reason_name(GiveUpReason r) {
    switch (r) {
        case GIVEUP_NONE:              return "none";
        case GIVEUP_INPUT_TOP:         return "input_top";
        case GIVEUP_WRITE_LIMIT:       return "write_limit";
        case GIVEUP_JUMP_LIMIT:        return "jump_limit";
        case GIVEUP_UNK_SP:            return "unknown_sp";
        case GIVEUP_PATH_LIMIT:        return "path_limit";
        case GIVEUP_STEP_LIMIT:        return "step_limit";
        case GIVEUP_TOTAL_INSTR_LIMIT: return "total_instr_limit";
        default:                       return "unknown";
    }
}

const char *unsafe_reason_name(UnsafeReason r) {
    switch (r) {
        case UNSAFE_NONE:              return "none";
        case UNSAFE_PC_OUT_OF_ROM:     return "pc_out_of_rom";
        case UNSAFE_I_FLAG_CLEAR:      return "i_flag_clear";
        case UNSAFE_UNOFFICIAL_OP:     return "unofficial_opcode";
        case UNSAFE_BRK:               return "brk";
        case UNSAFE_DOUBLE_WRITE_4016: return "double_write_4016";
        case UNSAFE_DMC_ENABLE:        return "dmc_enable_4015";
        case UNSAFE_SIDE_COND:         return "side_condition";
        default:                       return "unknown";
    }
}

const char *side_cond_name(SideCondError e) {
    switch (e) {
        case SC_OK:                     return "ok";
        case SC_ENABLE_WITHOUT_DISABLE: return "enable_without_disable";
        case SC_ENABLE_WITHOUT_2002:    return "enable_without_2002_read";
        case SC_DOUBLE_ENABLE:          return "double_enable";
        case SC_DISABLE_AFTER_ENABLE:   return "disable_after_enable";
        case SC_INSTR_AFTER_ENABLE:     return "instr_after_enable";
        case SC_PPUCTRL_UNK_BIT7:       return "ppuctrl_unknown_bit7";
        case SC_RTI_WITHOUT_ENABLE:     return "rti_without_enable";
        case SC_RTI_WRONG_SP:           return "rti_wrong_sp";
        case SC_RTI_WRONG_PC:           return "rti_wrong_pc";
        default:                        return "unknown";
    }
}

void step_result_init(StepResult *res) {
    memset(res, 0, sizeof(*res));
}

void step_result_free(StepResult *res) {
    free(res->exits);
    memset(res, 0, sizeof(*res));
}

void step_result_clear(StepResult *res) {
    res->n_exits = 0;
    res->gave_up = false;
    res->giveup_reason = GIVEUP_NONE;
    res->giveup_pc = 0;
    res->giveup_src_addr = 0xFFFFu;
    res->giveup_opcode = 0;
    res->giveup_count = 0;
    res->giveup_val = 0;
    res->giveup_mask = 0;
    res->has_unsafe = false;
    res->unsafe_reason = UNSAFE_NONE;
    res->side_cond_err = SC_OK;
    res->unsafe_pc = 0;
    res->unsafe_opcode = 0;
    res->unsafe_val = 0;
    res->unsafe_mask = 0;
    res->may_hit_goal_mid_step = false;
    res->first_fork_pc = 0;
    res->first_fork_opcode = 0;
    res->_pad_res = 0;
    res->instrs_executed = 0;
    res->paths_explored = 0;
}

static bool step_result_push_raw(StepResult *res, const AbsState *st) {
    if (res->n_exits >= res->cap_exits) {
        uint32_t ncap = res->cap_exits ? res->cap_exits * 2u : 16u;
        AbsState *p = (AbsState *)realloc(res->exits, (size_t)ncap * sizeof(AbsState));
        if (!p) return false;
        res->exits = p;
        res->cap_exits = ncap;
    }
    res->exits[res->n_exits++] = *st;
    return true;
}

/* Check if `a` and `b` differ in at most 1 byte (RAM or reg) and merging is lossless. */
static bool try_lossless_one_byte_merge(AbsState *dst, const AbsState *a, const AbsState *b) {
    if (a->is_top || b->is_top || a->pc != b->pc || a->strobe != b->strobe) return false;
    int diff_kind = -1; /* 0..6 = regs/shifts, >= 8 = ram addr + 8 */
    Ab da = {0, 0}, db = {0, 0};

    const Ab *ra[7] = { &a->a, &a->x, &a->y, &a->s, &a->p, &a->shift[0], &a->shift[1] };
    const Ab *rb[7] = { &b->a, &b->x, &b->y, &b->s, &b->p, &b->shift[0], &b->shift[1] };
    for (int i = 0; i < 7; i++) {
        if (!ab_eq(*ra[i], *rb[i])) {
            if (diff_kind != -1) return false;
            diff_kind = i;
            da = *ra[i];
            db = *rb[i];
        }
    }
    for (uint32_t w = 0; w < RAM_WORDS; w++) {
        uint64_t dv = a->ram_val.w[w] ^ b->ram_val.w[w];
        uint64_t dm = a->ram_mask.w[w] ^ b->ram_mask.w[w];
        uint64_t d = dv | dm;
        if (d != 0ull) {
            for (int byte = 0; byte < 8; byte++) {
                if ((d >> (byte * 8)) & 0xFFu) {
                    if (diff_kind != -1) return false;
                    uint32_t addr = w * 8u + (uint32_t)byte;
                    diff_kind = (int)(addr + 8u);
                    da.val  = a->ram_val.b[addr];
                    da.mask = a->ram_mask.b[addr];
                    db.val  = b->ram_val.b[addr];
                    db.mask = b->ram_mask.b[addr];
                }
            }
        }
    }
    if (diff_kind == -1) {
        *dst = *a;
        return true;
    }
    Ab joined = ab_join(da, db);
    /* Lossless iff |a u b| == |join(a, b)| (note |a n b| handled via ab_meet). */
    Ab inter;
    uint32_t inter_cnt = ab_meet(da, db, &inter) ? ab_count(inter) : 0u;
    uint32_t union_cnt = ab_count(da) + ab_count(db) - inter_cnt;
    if (ab_count(joined) != union_cnt) {
        return false;
    }
    *dst = *a;
    if (diff_kind == 0) dst->a = joined;
    else if (diff_kind == 1) dst->x = joined;
    else if (diff_kind == 2) dst->y = joined;
    else if (diff_kind == 3) dst->s = joined;
    else if (diff_kind == 4) dst->p = joined;
    else if (diff_kind == 5) dst->shift[0] = joined;
    else if (diff_kind == 6) dst->shift[1] = joined;
    else {
        uint32_t addr = (uint32_t)(diff_kind - 8);
        dst->ram_val.b[addr]  = joined.val;
        dst->ram_mask.b[addr] = joined.mask;
    }
    return true;
}

/* Insert an exit state into `res` with subsumption & optional lossless 1-byte merging. */
static bool step_result_add_exit(StepResult *res, const AbsState *st_in, const KeepMask *keep, bool merge_one_byte) {
    AbsState cand = *st_in;
    state_zero_pad(&cand);
    if (keep) {
        state_apply_keep(&cand, keep);
    }
    for (;;) {
        /* 1. If covered by any existing exit, drop cand. */
        for (uint32_t i = 0; i < res->n_exits; i++) {
            if (state_subset(&cand, &res->exits[i])) {
                return true;
            }
        }
        /* 2. Remove any existing exits covered by cand. */
        uint32_t dst_i = 0;
        for (uint32_t i = 0; i < res->n_exits; i++) {
            if (!state_subset(&res->exits[i], &cand)) {
                if (dst_i != i) res->exits[dst_i] = res->exits[i];
                dst_i++;
            }
        }
        res->n_exits = dst_i;

        /* 3. Optional lossless 1-byte cube merge with an existing exit. */
        bool merged = false;
        if (merge_one_byte) {
            for (uint32_t i = 0; i < res->n_exits; i++) {
                AbsState combined;
                if (try_lossless_one_byte_merge(&combined, &res->exits[i], &cand)) {
                    /* Remove i and loop to check cascading merges/subsumptions. */
                    res->exits[i] = res->exits[res->n_exits - 1u];
                    res->n_exits--;
                    cand = combined;
                    merged = true;
                    break;
                }
            }
        }
        if (!merged) {
            return step_result_push_raw(res, &cand);
        }
    }
}

/* Step execution context (worklist + seen states at backward branches). */
typedef struct {
    uint16_t     pc;
    uint8_t      sc_bits;
    uint8_t      _pad;
    int32_t      next; /* next index in bucket chain, -1 if end */
    PpuTransient ppu;
    AbsState     st;
} SeenEntry;

#define SEEN_BUCKETS   256u
#define SEEN_MAX       4096u
#define BACK_RING_SIZE 64u

typedef struct {
    const NromRom    *rom;
    Ab                pad[2];
    const KeepMask   *keep;
    const StepConfig *cfg;
    StepResult       *res;
    StepDiag         *diag;
    bool              is_reset_mode;
    uint8_t           written_this_step[RAM_SIZE];

    ExecPath         *work;
    uint32_t          work_len;
    uint32_t          work_cap;

    SeenEntry        *seen;
    uint32_t          seen_len;
    uint32_t          seen_cap;
    int32_t           seen_head[SEEN_BUCKETS];

    /* Dedicated circular ring buffer strictly for backward edges ($2002 loops, etc.):
     * never stops recording even when `seen` reaches SEEN_MAX, so polling loops always
     * terminate in 2 iterations regardless of total path count. */
    SeenEntry        *back_ring;
    uint32_t          back_ring_len;
    uint32_t          back_ring_pos;

    uint32_t          premature_nmi_windows;
} StepCtx;

static void ctx_init(StepCtx *ctx) {
    memset(ctx, 0, sizeof(*ctx));
    for (uint32_t i = 0; i < SEEN_BUCKETS; i++) ctx->seen_head[i] = -1;
}

static void ctx_free(StepCtx *ctx) {
    free(ctx->work);
    free(ctx->seen);
    free(ctx->back_ring);
}

static bool ctx_push_work(StepCtx *ctx, const ExecPath *ep) {
    if (ctx->work_len >= ctx->cfg->max_paths) {
        return false;
    }
    if (ctx->work_len >= ctx->work_cap) {
        uint32_t ncap = ctx->work_cap ? ctx->work_cap * 2u : 64u;
        if (ncap > ctx->cfg->max_paths) ncap = ctx->cfg->max_paths;
        ExecPath *p = (ExecPath *)realloc(ctx->work, (size_t)ncap * sizeof(ExecPath));
        if (!p) return false;
        ctx->work = p;
        ctx->work_cap = ncap;
    }
    ctx->work[ctx->work_len++] = *ep;
    return true;
}

static inline uint8_t sc_pack(const SideCond *sc) {
    return (uint8_t)((sc->disabled ? 1u : 0u) |
                     (sc->read_2002 ? 2u : 0u) |
                     (sc->enabled ? 4u : 0u));
}

/* Returns true if (pc, sc, st) is already covered by a previously seen state at this PC. */
static bool ctx_check_or_add_seen(StepCtx *ctx, const ExecPath *ep, bool is_back_edge) {
    uint16_t pc = ep->st.pc;
    uint8_t scb = sc_pack(&ep->sc);
    if (is_back_edge && ctx->back_ring) {
        for (uint32_t i = 0; i < ctx->back_ring_len; i++) {
            const SeenEntry *be = &ctx->back_ring[i];
            if (be->pc == pc && be->sc_bits == scb &&
                ppu_trans_subset(&ep->ppu, &be->ppu) &&
                state_subset(&ep->st, &be->st)) {
                return true;
            }
        }
    }
    uint32_t b = (uint32_t)((pc ^ (pc >> 8) ^ ((uint16_t)scb << 4)) & (SEEN_BUCKETS - 1u));
    int scanned = 0;
    for (int32_t idx = ctx->seen_head[b]; idx >= 0 && scanned < 64; idx = ctx->seen[idx].next, scanned++) {
        if (ctx->seen[idx].pc == pc && ctx->seen[idx].sc_bits == scb) {
            if (ppu_trans_subset(&ep->ppu, &ctx->seen[idx].ppu) &&
                state_subset(&ep->st, &ctx->seen[idx].st)) {
                return true;
            }
        }
    }
    if (is_back_edge) {
        if (!ctx->back_ring) {
            ctx->back_ring = (SeenEntry *)malloc(BACK_RING_SIZE * sizeof(SeenEntry));
        }
        if (ctx->back_ring) {
            SeenEntry *be = &ctx->back_ring[ctx->back_ring_pos];
            be->pc = pc;
            be->sc_bits = scb;
            be->_pad = 0;
            be->next = -1;
            be->ppu = ep->ppu;
            be->st = ep->st;
            ctx->back_ring_pos = (ctx->back_ring_pos + 1u) & (BACK_RING_SIZE - 1u);
            if (ctx->back_ring_len < BACK_RING_SIZE) ctx->back_ring_len++;
        }
    }
    uint32_t cap_lim = is_back_edge ? SEEN_MAX : (SEEN_MAX - 512u);
    if (ctx->seen_len < cap_lim) {
        if (ctx->seen_len >= ctx->seen_cap) {
            uint32_t ncap = ctx->seen_cap ? ctx->seen_cap * 2u : 64u;
            if (ncap > SEEN_MAX) ncap = SEEN_MAX;
            SeenEntry *p = (SeenEntry *)realloc(ctx->seen, (size_t)ncap * sizeof(SeenEntry));
            if (!p) return false;
            ctx->seen = p;
            ctx->seen_cap = ncap;
        }
        int32_t nidx = (int32_t)ctx->seen_len++;
        SeenEntry *e = &ctx->seen[nidx];
        e->pc = pc;
        e->sc_bits = scb;
        e->_pad = 0;
        e->next = ctx->seen_head[b];
        e->ppu = ep->ppu;
        e->st = ep->st;
        ctx->seen_head[b] = nidx;
    }
    return false;
}

static void ctx_giveup(
    StepCtx *ctx, GiveUpReason reason,
    uint16_t pc, uint8_t opcode, uint32_t count, uint8_t val, uint8_t mask, uint16_t src_addr
) {
    if (!ctx->res->gave_up) {
        ctx->res->gave_up = true;
        ctx->res->giveup_reason = reason;
        ctx->res->giveup_pc = pc;
        ctx->res->giveup_src_addr = src_addr;
        ctx->res->giveup_opcode = opcode;
        ctx->res->giveup_count = count;
        ctx->res->giveup_val = val;
        ctx->res->giveup_mask = mask;
    }
    if (ctx->diag) {
        diag_record(ctx->diag->giveups, &ctx->diag->n_giveups, &ctx->diag->total_giveups,
                    pc, opcode, (uint8_t)reason, 0u, val, mask, src_addr, count);
    }
}

static void ctx_unsafe(
    StepCtx *ctx, UnsafeReason reason, SideCondError sc_err,
    uint16_t pc, uint8_t opcode, uint8_t val, uint8_t mask, uint16_t src_addr
) {
    if (!ctx->res->has_unsafe) {
        ctx->res->has_unsafe = true;
        ctx->res->unsafe_reason = reason;
        ctx->res->side_cond_err = sc_err;
        ctx->res->unsafe_pc = pc;
        ctx->res->unsafe_opcode = opcode;
        ctx->res->unsafe_val = val;
        ctx->res->unsafe_mask = mask;
    }
    if (ctx->diag) {
        diag_record(ctx->diag->unsafes, &ctx->diag->n_unsafes, &ctx->diag->total_unsafes,
                    pc, opcode, (uint8_t)reason, (uint8_t)sc_err, val, mask, src_addr, 1u);
    }
}

static inline void ctx_check_goal_write(StepCtx *ctx, const AbsState *st, uint16_t ram_idx) {
    const GoalSpec *g = ctx->cfg->goal;
    if (!g || g->n_clauses == 0u || ctx->res->may_hit_goal_mid_step) return;
    for (uint32_t i = 0; i < g->n_clauses; i++) {
        if ((g->clauses[i].addr & 0x7FFu) == ram_idx) {
            if (goal_may_hold(st, g)) {
                ctx->res->may_hit_goal_mid_step = true;
            }
            return;
        }
    }
}

/* Concrete single-address read (updates ports, $2002 side cond, RBW tracking). */
static Ab mem_read_concrete(StepCtx *ctx, ExecPath *ep, uint16_t addr, bool definite) {
    if (addr < 0x2000u) {
        uint16_t idx = (uint16_t)(addr & 0x7FFu);
        if (ctx->cfg->track_rbw && ctx->diag) {
            ctx->diag->ram_ever_read[idx] = 1u;
            if (!ctx->written_this_step[idx]) {
                ctx->diag->ram_rbw[idx] = 1u;
            }
        }
        return state_ram_get(&ep->st, idx);
    }
    if (addr < 0x4000u) {
        uint16_t reg = addr & 7u;
        if (reg == 2u) {
            if (definite) {
                if (ep->sc.disabled && !ep->sc.enabled) {
                    ep->sc.read_2002 = 1u;
                }
                ep->ppu.w = AF_0;
            } else {
                ep->ppu.w |= AF_0;
            }
            return ab_top();
        }
        if (reg == 7u) {
            /*
             * 2C02 buffered PPUDATA read:
             * https://www.nesdev.org/wiki/PPU_registers#PPUDATA
             * Soundly exact only when rendering is definitely disabled, v is known,
             * inc32 is known, and the access is definite.
             */
            if (definite && ep->ppu.render_on == AF_0 && ep->ppu.v_known &&
                ep->ppu.inc32 != AF_UNK) {
                uint16_t v = (uint16_t)(ep->ppu.v & 0x3FFFu);
                Ab ret;
                Ab fetched = (v < 0x2000u && ctx->rom->has_chr_rom)
                           ? ab_const(ctx->rom->chr[v])
                           : ab_top();
                if (v < 0x3F00u) {
                    ret = ep->ppu.read_buf;
                    ep->ppu.read_buf = fetched;
                } else {
                    /* Palette read ($3F00-$3FFF) is unbuffered; palette RAM is unknown in L. */
                    ret = ab_top();
                    ep->ppu.read_buf = ab_top();
                }
                uint16_t step = (ep->ppu.inc32 == AF_1) ? 32u : 1u;
                ep->ppu.v = (uint16_t)((ep->ppu.v + step) & 0x3FFFu);
                return ret;
            }
            ep->ppu.v_known = 0u;
            ep->ppu.read_buf = ab_top();
            return ab_top();
        }
        return ab_top();
    }
    if (addr == 0x4016u || addr == 0x4017u) {
        int port = (addr == 0x4017u) ? 1 : 0;
        uint8_t bit0 = AF_EMPTY;
        Ab cur_shift = ep->st.shift[port];
        Ab new_shift_if_0 = { (uint8_t)((cur_shift.val >> 1) | 0x80u),
                              (uint8_t)((cur_shift.mask >> 1) | 0x80u) };
        if (ep->st.strobe & AF_1) {
            bit0 |= af_from_bit(ctx->pad[port], 0);
        }
        if (ep->st.strobe & AF_0) {
            bit0 |= af_from_bit(cur_shift, 0);
        }
        if (definite) {
            if (ep->st.strobe == AF_1) {
                ep->st.shift[port] = ctx->pad[port];
            } else if (ep->st.strobe == AF_0) {
                ep->st.shift[port] = new_shift_if_0;
            } else {
                ep->st.shift[port] = ab_join(ctx->pad[port], new_shift_if_0);
            }
        } else {
            /* Maybe-read: join shifted and unshifted. */
            Ab after = (ep->st.strobe == AF_1) ? ctx->pad[port]
                     : (ep->st.strobe == AF_0) ? new_shift_if_0
                     : ab_join(ctx->pad[port], new_shift_if_0);
            ep->st.shift[port] = ab_join(cur_shift, after);
        }
        /*
         * crates/nes/src/lib.rt: read_cpu returns (open_bus & 0xE0) | bit0.
         * Bits 1..4 are always 0; bits 5..7 are open bus (unknown in L).
         */
        Ab ret = { 0x00u, 0x1Eu }; /* bits 1..4 known 0, bits 5..7 unknown */
        ret = ab_set_bit(ret, 0, bit0);
        return ret;
    }
    if (addr >= 0x8000u) {
        return ab_const(rom_read8(ctx->rom, addr));
    }
    return ab_top();
}

/* Concrete single-address write (returns false if side-condition violation -> giveup). */
static bool mem_write_concrete(
    StepCtx *ctx, ExecPath *ep, uint16_t addr, Ab val,
    bool definite, uint16_t cur_pc, uint8_t opcode
) {
    if (addr < 0x2000u) {
        uint16_t idx = (uint16_t)(addr & 0x7FFu);
        if (definite) {
            state_ram_set(&ep->st, idx, val);
            prov_on_write_ram(&ep->prov, idx);
            if (ctx->cfg->track_rbw && ctx->diag) {
                ctx->diag->ram_ever_written[idx] = 1u;
                ctx->written_this_step[idx] = 1u;
            }
        } else {
            state_ram_join(&ep->st, idx, val);
            prov_on_weak_write_ram(&ep->prov);
        }
        ctx_check_goal_write(ctx, &ep->st, idx);
        return true;
    }
    if (addr < 0x4000u) {
        uint16_t reg = addr & 7u;
        if (reg == 0u) {
            uint8_t inc_bit = af_from_bit(val, 2);
            if (definite) ep->ppu.inc32 = inc_bit;
            else ep->ppu.inc32 |= inc_bit;

            uint8_t bit7 = af_from_bit(val, 7);
            if (ctx->is_reset_mode) {
                if (bit7 == AF_1) {
                    ep->sc.enabled = 1u;
                } else if (bit7 == AF_0) {
                    ep->sc.enabled = 0u;
                } else {
                    ctx_unsafe(ctx, UNSAFE_SIDE_COND, SC_PPUCTRL_UNK_BIT7,
                               cur_pc, opcode, val.val, val.mask, 0xFFFFu);
                    return false;
                }
                return true;
            }
            if (!ctx->cfg->strict_side_cond) {
                return true;
            }
            if (bit7 == AF_UNK) {
                ctx_unsafe(ctx, UNSAFE_SIDE_COND, SC_PPUCTRL_UNK_BIT7,
                           cur_pc, opcode, val.val, val.mask, 0xFFFFu);
                return false;
            }
            if (bit7 == AF_0) {
                if (ep->sc.enabled) {
                    ctx_unsafe(ctx, UNSAFE_SIDE_COND, SC_DISABLE_AFTER_ENABLE,
                               cur_pc, opcode, val.val, val.mask, 0xFFFFu);
                    return false;
                }
                if (definite) {
                    ep->sc.disabled = 1u;
                }
            } else { /* bit7 == AF_1 */
                if (!ep->sc.disabled) {
                    ctx_unsafe(ctx, UNSAFE_SIDE_COND, SC_ENABLE_WITHOUT_DISABLE,
                               cur_pc, opcode, val.val, val.mask, 0xFFFFu);
                    return false;
                }
                if (!ep->sc.read_2002) {
                    ctx_unsafe(ctx, UNSAFE_SIDE_COND, SC_ENABLE_WITHOUT_2002,
                               cur_pc, opcode, val.val, val.mask, 0xFFFFu);
                    return false;
                }
                if (ep->sc.enabled) {
                    ctx_unsafe(ctx, UNSAFE_SIDE_COND, SC_DOUBLE_ENABLE,
                               cur_pc, opcode, val.val, val.mask, 0xFFFFu);
                    return false;
                }
                ep->sc.enabled = 1u;
            }
        } else if (reg == 1u) {
            /* PPUMASK: bits 3-4 control rendering. */
            uint8_t r_on;
            if ((ab_hi(val) & 0x18u) == 0u) r_on = AF_0;
            else if ((ab_lo(val) & 0x18u) != 0u) r_on = AF_1;
            else r_on = AF_UNK;
            if (definite) ep->ppu.render_on = r_on;
            else ep->ppu.render_on |= r_on;
            if (ep->ppu.render_on != AF_0) {
                ep->ppu.v_known = 0u;
                ep->ppu.read_buf = ab_top();
            }
        } else if (reg == 5u) {
            if (definite && ep->ppu.w != AF_UNK) {
                ep->ppu.w = (ep->ppu.w == AF_0) ? AF_1 : AF_0;
            } else {
                ep->ppu.w = AF_UNK;
            }
            ep->ppu.t_hi_known = 0u;
        } else if (reg == 6u) {
            if (definite && ep->ppu.w == AF_0) {
                if (ab_is_known(val)) {
                    ep->ppu.t_hi = (uint8_t)(val.val & 0x3Fu);
                    ep->ppu.t_hi_known = 1u;
                } else {
                    ep->ppu.t_hi_known = 0u;
                }
                ep->ppu.w = AF_1;
            } else if (definite && ep->ppu.w == AF_1) {
                if (ep->ppu.render_on == AF_0 && ep->ppu.t_hi_known && ab_is_known(val)) {
                    ep->ppu.v = (uint16_t)(((uint16_t)ep->ppu.t_hi << 8) | val.val);
                    ep->ppu.v_known = 1u;
                } else {
                    ep->ppu.v_known = 0u;
                }
                ep->ppu.w = AF_0;
            } else {
                ep->ppu.w = AF_UNK;
                ep->ppu.t_hi_known = 0u;
                ep->ppu.v_known = 0u;
            }
        } else if (reg == 7u) {
            if (definite && ep->ppu.render_on == AF_0 && ep->ppu.v_known &&
                ep->ppu.inc32 != AF_UNK) {
                uint16_t step = (ep->ppu.inc32 == AF_1) ? 32u : 1u;
                ep->ppu.v = (uint16_t)((ep->ppu.v + step) & 0x3FFFu);
            } else {
                ep->ppu.v_known = 0u;
            }
        }
        return true;
    }
    if (addr == 0x4015u && ctx->cfg->strict_side_cond) {
        /* APU status register ($4015): bit 4 starts the DMC sample channel.
         * Once enabled, dmc_active makes controller reads inexact in L. */
        if ((ab_hi(val) & 0x10u) != 0u) {
            ctx_unsafe(ctx, UNSAFE_DMC_ENABLE, SC_OK,
                       cur_pc, opcode, val.val, val.mask, 0xFFFFu);
            return false;
        }
    }
    if (addr == 0x4016u) {
        uint8_t sbit = af_from_bit(val, 0);
        uint8_t old_strobe = ep->st.strobe;
        if (definite) {
            if ((old_strobe & AF_1) || (sbit & AF_1)) {
                if (sbit == AF_1 || old_strobe == AF_1) {
                    ep->st.shift[0] = ctx->pad[0];
                    ep->st.shift[1] = ctx->pad[1];
                } else {
                    ep->st.shift[0] = ab_join(ep->st.shift[0], ctx->pad[0]);
                    ep->st.shift[1] = ab_join(ep->st.shift[1], ctx->pad[1]);
                }
            }
            ep->st.strobe = sbit;
        } else {
            if ((old_strobe & AF_1) || (sbit & AF_1)) {
                ep->st.shift[0] = ab_join(ep->st.shift[0], ctx->pad[0]);
                ep->st.shift[1] = ab_join(ep->st.shift[1], ctx->pad[1]);
            }
            ep->st.strobe |= sbit;
        }
        return true;
    }
    /* Other PPU/APU/ROM writes have no effect on L's state. */
    return true;
}

/*
 * Address list resolved for an instruction's effective address.
 * exact_count <= 256 when resolved concretely; overflow = true if exceeded limit.
 */
typedef struct {
    uint16_t addrs[256];
    uint32_t count;
    bool     overflow;
    uint32_t raw_count;
    uint8_t  unk_val;
    uint8_t  unk_mask;
    uint16_t unk_src_addr;
} AddrSet;

static bool resolve_addr(
    StepCtx *ctx, ExecPath *ep, uint8_t mode, uint16_t op_addr, uint32_t limit, AddrSet *out
) {
    out->count = 0;
    out->overflow = false;
    out->raw_count = 1;
    out->unk_val = 0;
    out->unk_mask = 0xFFu;
    out->unk_src_addr = 0xFFFFu;

    uint32_t eff_lim = (limit > 256u) ? 256u : limit;

    switch (mode) {
        case AM_ZP:
            out->addrs[0] = (uint16_t)rom_read8(ctx->rom, (uint16_t)(op_addr + 1u));
            out->count = 1;
            return true;
        case AM_ABS:
            out->addrs[0] = rom_read16(ctx->rom, (uint16_t)(op_addr + 1u));
            out->count = 1;
            return true;
        case AM_ZPX:
        case AM_ZPY: {
            uint8_t base = rom_read8(ctx->rom, (uint16_t)(op_addr + 1u));
            int ridx = (mode == AM_ZPX) ? 1 : 2;
            Ab idx = (mode == AM_ZPX) ? ep->st.x : ep->st.y;
            uint32_t cnt = ab_count(idx);
            out->raw_count = cnt;
            out->unk_val = idx.val;
            out->unk_mask = idx.mask;
            if (ep->prov.reg_src[ridx].kind != RSRC_NONE) {
                out->unk_src_addr = ep->prov.reg_src[ridx].addr;
            }
            if (cnt > eff_lim) {
                out->overflow = true;
                return false;
            }
            uint8_t vals[256];
            ab_enumerate(idx, vals);
            for (uint32_t i = 0; i < cnt; i++) {
                out->addrs[i] = (uint16_t)(uint8_t)(base + vals[i]);
            }
            out->count = cnt;
            return true;
        }
        case AM_ABX:
        case AM_ABY: {
            uint16_t base = rom_read16(ctx->rom, (uint16_t)(op_addr + 1u));
            int ridx = (mode == AM_ABX) ? 1 : 2;
            Ab idx = (mode == AM_ABX) ? ep->st.x : ep->st.y;
            uint32_t cnt = ab_count(idx);
            out->raw_count = cnt;
            out->unk_val = idx.val;
            out->unk_mask = idx.mask;
            if (ep->prov.reg_src[ridx].kind != RSRC_NONE) {
                out->unk_src_addr = ep->prov.reg_src[ridx].addr;
            }
            if (cnt > eff_lim) {
                out->overflow = true;
                return false;
            }
            uint8_t vals[256];
            ab_enumerate(idx, vals);
            for (uint32_t i = 0; i < cnt; i++) {
                out->addrs[i] = (uint16_t)(base + (uint16_t)vals[i]);
            }
            out->count = cnt;
            return true;
        }
        case AM_IZX: {
            uint8_t zp = rom_read8(ctx->rom, (uint16_t)(op_addr + 1u));
            Ab x = ep->st.x;
            uint32_t xc = ab_count(x);
            if (xc > eff_lim) {
                out->overflow = true;
                out->raw_count = xc;
                out->unk_val = x.val;
                out->unk_mask = x.mask;
                return false;
            }
            uint8_t xvals[256];
            ab_enumerate(x, xvals);
            uint32_t total = 0;
            for (uint32_t i = 0; i < xc; i++) {
                uint8_t p0 = (uint8_t)(zp + xvals[i]);
                uint8_t p1 = (uint8_t)(p0 + 1u);
                Ab lo = mem_read_concrete(ctx, ep, p0, xc == 1u);
                Ab hi = mem_read_concrete(ctx, ep, p1, xc == 1u);
                uint32_t lc = ab_count(lo), hc = ab_count(hi);
                uint32_t prod = lc * hc;
                if (total + prod > eff_lim) {
                    out->overflow = true;
                    out->raw_count = total + prod;
                    out->unk_val = (lc > 1) ? lo.val : hi.val;
                    out->unk_mask = (lc > 1) ? lo.mask : hi.mask;
                    out->unk_src_addr = (lc > 1) ? p0 : p1;
                    return false;
                }
                uint8_t lvs[256], hvs[256];
                ab_enumerate(lo, lvs);
                ab_enumerate(hi, hvs);
                for (uint32_t hi_i = 0; hi_i < hc; hi_i++) {
                    for (uint32_t lo_i = 0; lo_i < lc; lo_i++) {
                        out->addrs[total++] = (uint16_t)((uint16_t)lvs[lo_i] | ((uint16_t)hvs[hi_i] << 8));
                    }
                }
            }
            out->count = total;
            out->raw_count = total;
            return true;
        }
        case AM_IZY: {
            uint8_t zp = rom_read8(ctx->rom, (uint16_t)(op_addr + 1u));
            uint8_t zp1 = (uint8_t)(zp + 1u);
            Ab lo = mem_read_concrete(ctx, ep, zp, true);
            Ab hi = mem_read_concrete(ctx, ep, zp1, true);
            Ab y  = ep->st.y;
            uint32_t lc = ab_count(lo), hc = ab_count(hi), yc = ab_count(y);
            uint32_t prod = lc * hc * yc;
            out->raw_count = prod;
            if (yc > 1) {
                out->unk_val = y.val;
                out->unk_mask = y.mask;
                if (ep->prov.reg_src[2].kind != RSRC_NONE) out->unk_src_addr = ep->prov.reg_src[2].addr;
            } else if (lc > 1) {
                out->unk_val = lo.val; out->unk_mask = lo.mask; out->unk_src_addr = zp;
            } else if (hc > 1) {
                out->unk_val = hi.val; out->unk_mask = hi.mask; out->unk_src_addr = zp1;
            }
            if (prod > eff_lim) {
                out->overflow = true;
                return false;
            }
            uint8_t lvs[256], hvs[256], yvs[256];
            ab_enumerate(lo, lvs);
            ab_enumerate(hi, hvs);
            ab_enumerate(y, yvs);
            uint32_t n = 0;
            for (uint32_t hi_i = 0; hi_i < hc; hi_i++) {
                for (uint32_t lo_i = 0; lo_i < lc; lo_i++) {
                    uint16_t base = (uint16_t)((uint16_t)lvs[lo_i] | ((uint16_t)hvs[hi_i] << 8));
                    for (uint32_t yi = 0; yi < yc; yi++) {
                        out->addrs[n++] = (uint16_t)(base + (uint16_t)yvs[yi]);
                    }
                }
            }
            out->count = n;
            return true;
        }
        default:
            return false;
    }
}

/* Read operand value via resolved AddrSet. Also outputs single concrete RAM addr if applicable. */
static Ab read_operand(
    StepCtx *ctx, ExecPath *ep, uint8_t mode, uint16_t op_addr, uint8_t opcode,
    uint16_t *out_ram_addr
) {
    *out_ram_addr = 0xFFFFu;
    if (mode == AM_IMM) {
        return ab_const(rom_read8(ctx->rom, (uint16_t)(op_addr + 1u)));
    }
    AddrSet as;
    if (!resolve_addr(ctx, ep, mode, op_addr, ctx->cfg->read_limit, &as)) {
        /* Exceeded read limit -> sound over-approximation is Top; conservatively widen ports. */
        ep->st.shift[0] = ab_top();
        ep->st.shift[1] = ab_top();
        if (ctx->diag) {
            ctx->diag->total_read_limit_hits++;
            if (ctx->cfg->track_forks) {
                diag_record(ctx->diag->forks, &ctx->diag->n_forks, &ctx->diag->total_forks,
                            op_addr, opcode, FORK_READ_LIM, 0,
                            as.unk_val, as.unk_mask, as.unk_src_addr, as.raw_count);
            }
        }
        return ab_top();
    }
    if (as.count == 1u) {
        uint16_t a = as.addrs[0];
        if (a < 0x2000u) *out_ram_addr = (uint16_t)(a & 0x7FFu);
        return mem_read_concrete(ctx, ep, a, true);
    }
    Ab acc = mem_read_concrete(ctx, ep, as.addrs[0], false);
    for (uint32_t i = 1; i < as.count; i++) {
        Ab v = mem_read_concrete(ctx, ep, as.addrs[i], false);
        acc = ab_join(acc, v);
        if (acc.mask == 0u && i + 1 < as.count) {
            /* Still must conservatively widen shift regs if remaining addrs hit $4016/$4017. */
            for (uint32_t j = i + 1; j < as.count; j++) {
                if (as.addrs[j] == 0x4016u || as.addrs[j] == 0x4017u) {
                    (void)mem_read_concrete(ctx, ep, as.addrs[j], false);
                }
            }
            break;
        }
    }
    return acc;
}

static bool write_operand(
    StepCtx *ctx, ExecPath *ep, uint8_t mode, uint16_t op_addr, uint8_t opcode, Ab val,
    uint16_t *out_def_ram_addr
) {
    if (out_def_ram_addr) *out_def_ram_addr = 0xFFFFu;
    AddrSet as;
    if (!resolve_addr(ctx, ep, mode, op_addr, ctx->cfg->write_limit, &as)) {
        ctx_giveup(ctx, GIVEUP_WRITE_LIMIT, op_addr, opcode,
                   as.raw_count, as.unk_val, as.unk_mask, as.unk_src_addr);
        return false;
    }
    if (as.count == 1u) {
        if (!mem_write_concrete(ctx, ep, as.addrs[0], val, true, op_addr, opcode)) return false;
        if (out_def_ram_addr && as.addrs[0] < 0x2000u) {
            *out_def_ram_addr = (uint16_t)(as.addrs[0] & 0x7FFu);
        }
        return true;
    }
    if (ctx->diag) {
        ctx->diag->total_weak_writes++;
        if (ctx->cfg->track_forks) {
            diag_record(ctx->diag->forks, &ctx->diag->n_forks, &ctx->diag->total_forks,
                        op_addr, opcode, FORK_WEAK_WR, 0,
                        as.unk_val, as.unk_mask, as.unk_src_addr, as.count);
        }
    }
    for (uint32_t i = 0; i < as.count; i++) {
        if (!mem_write_concrete(ctx, ep, as.addrs[i], val, false, op_addr, opcode)) {
            return false;
        }
    }
    return true;
}

/* Stack push / pull helpers. Returns false on GIVEUP_UNK_SP. */
static bool stack_push(StepCtx *ctx, ExecPath *ep, Ab val, uint16_t cur_pc, uint8_t opcode) {
    if (!ab_is_known(ep->st.s)) {
        uint32_t cnt = ab_count(ep->st.s);
        if (cnt > ctx->cfg->write_limit) {
            ctx_giveup(ctx, GIVEUP_UNK_SP, cur_pc, opcode, cnt,
                       ep->st.s.val, ep->st.s.mask, 0xFFFFu);
            return false;
        }
        uint8_t svals[256];
        ab_enumerate(ep->st.s, svals);
        for (uint32_t i = 0; i < cnt; i++) {
            uint16_t idx = (uint16_t)(0x0100u | svals[i]);
            state_ram_join(&ep->st, idx, val);
            ctx_check_goal_write(ctx, &ep->st, idx);
        }
        prov_on_weak_write_ram(&ep->prov);
        uint8_t dz, dn;
        ep->st.s = ab_dec(ep->st.s, &dz, &dn);
        return true;
    }
    uint16_t sp_addr = (uint16_t)(0x0100u | ep->st.s.val);
    mem_write_concrete(ctx, ep, sp_addr, val, true, cur_pc, opcode);
    ep->st.s = ab_const((uint8_t)(ep->st.s.val - 1u));
    return true;
}

static bool stack_pull(StepCtx *ctx, ExecPath *ep, Ab *out, uint16_t cur_pc, uint8_t opcode) {
    if (!ab_is_known(ep->st.s)) {
        uint32_t cnt = ab_count(ep->st.s);
        uint8_t dz, dn;
        ep->st.s = ab_inc(ep->st.s, &dz, &dn);
        if (cnt > ctx->cfg->read_limit) {
            *out = ab_top();
            return true;
        }
        uint8_t svals[256];
        ab_enumerate(ep->st.s, svals);
        Ab acc = state_ram_get(&ep->st, (uint16_t)(0x0100u | svals[0]));
        for (uint32_t i = 1; i < cnt; i++) {
            acc = ab_join(acc, state_ram_get(&ep->st, (uint16_t)(0x0100u | svals[i])));
        }
        *out = acc;
        (void)cur_pc; (void)opcode;
        return true;
    }
    ep->st.s = ab_const((uint8_t)(ep->st.s.val + 1u));
    uint16_t sp_addr = (uint16_t)(0x0100u | ep->st.s.val);
    *out = mem_read_concrete(ctx, ep, sp_addr, true);
    return true;
}

/* Refine register and its RegSrc RAM byte to `refined`. Returns false if contradiction. */
static bool refine_reg_and_src(ExecPath *ep, uint8_t r, Ab refined) {
    Ab *rp = reg_ptr(&ep->st, r);
    Ab m;
    if (!ab_meet(*rp, refined, &m)) return false;
    *rp = m;
    RegSrc rs = ep->prov.reg_src[r];
    if (rs.kind == RSRC_RAM) {
        Ab cur = state_ram_get(&ep->st, rs.addr);
        Ab rm;
        if (!ab_meet(cur, m, &rm)) return false;
        state_ram_set(&ep->st, rs.addr, rm);
    } else if (rs.kind == RSRC_AND_RAM) {
        /* RAM[addr] & rs.and_mask == m. */
        /* Any known bit in m that is in rs.and_mask constrains RAM[addr]. */
        /* Any known 1 bit in m outside rs.and_mask is impossible. */
        if ((m.val & (uint8_t)~rs.and_mask) != 0u) return false;
        uint8_t relevant = (uint8_t)(m.mask & rs.and_mask);
        Ab constraint = { (uint8_t)(m.val & relevant), relevant };
        Ab cur = state_ram_get(&ep->st, rs.addr);
        Ab rm;
        if (!ab_meet(cur, constraint, &rm)) return false;
        state_ram_set(&ep->st, rs.addr, rm);
    }
    return true;
}

static bool refine_ram_ne_zero_masked(ExecPath *ep, uint16_t addr, uint8_t mask) {
    Ab cur = state_ram_get(&ep->st, addr);
    uint8_t poss_ones = (uint8_t)(ab_hi(cur) & mask);
    if (poss_ones == 0u) return false;
    if ((poss_ones & (uint8_t)(poss_ones - 1u)) == 0u) {
        /* Exactly one bit in mask can be 1: it must be 1. */
        Ab c = { poss_ones, poss_ones };
        Ab rm;
        if (!ab_meet(cur, c, &rm)) return false;
        state_ram_set(&ep->st, addr, rm);
    }
    return true;
}

/* Refine `ep` assuming flag `flag_bit` has concrete value `val_bit` (0 or 1). */
static bool refine_on_flag(ExecPath *ep, int flag_bit, uint8_t val_bit) {
    uint8_t f = val_bit ? AF_1 : AF_0;
    if ((get_flag(&ep->st, flag_bit) & f) == 0u) return false;
    set_flag(&ep->st, flag_bit, f);

    const Provenance *pr = &ep->prov;
    if (flag_bit == BIT_Z) {
        if (pr->z_kind == ZP_REG) {
            uint8_t r = pr->z_reg;
            if (val_bit == 1u) {
                /* reg[r] == 0 */
                if (!refine_reg_and_src(ep, r, ab_const(0u))) return false;
            } else {
                /* reg[r] != 0 */
                Ab nr;
                if (!ab_refine_ne(*reg_ptr(&ep->st, r), 0u, &nr)) return false;
                if (!refine_reg_and_src(ep, r, nr)) return false;
                if (pr->reg_src[r].kind == RSRC_AND_RAM) {
                    if (!refine_ram_ne_zero_masked(ep, pr->reg_src[r].addr, pr->reg_src[r].and_mask)) {
                        return false;
                    }
                }
            }
        } else if (pr->z_kind == ZP_RAM) {
            Ab cur = state_ram_get(&ep->st, pr->z_addr);
            Ab nr;
            if (val_bit == 1u) {
                if (!ab_meet(cur, ab_const(0u), &nr)) return false;
            } else {
                if (!ab_refine_ne(cur, 0u, &nr)) return false;
            }
            state_ram_set(&ep->st, pr->z_addr, nr);
        } else if (pr->z_kind == ZP_CMP) {
            uint8_t r = pr->z_reg;
            Ab lhs = *reg_ptr(&ep->st, r);
            Ab rhs = pr->z_cmp_rhs;
            if (pr->z_rhs_ram != 0xFFFFu) {
                Ab rm;
                if (!ab_meet(rhs, state_ram_get(&ep->st, pr->z_rhs_ram), &rm)) return false;
                rhs = rm;
            }
            if (val_bit == 1u) {
                /* lhs == rhs */
                Ab m;
                if (!ab_meet(lhs, rhs, &m)) return false;
                if (!refine_reg_and_src(ep, r, m)) return false;
                if (pr->z_rhs_ram != 0xFFFFu) {
                    Ab rm;
                    if (!ab_meet(state_ram_get(&ep->st, pr->z_rhs_ram), m, &rm)) return false;
                    state_ram_set(&ep->st, pr->z_rhs_ram, rm);
                }
            } else {
                /* lhs != rhs */
                if (ab_is_known(rhs)) {
                    Ab nr;
                    if (!ab_refine_ne(lhs, rhs.val, &nr)) return false;
                    if (!refine_reg_and_src(ep, r, nr)) return false;
                }
                if (ab_is_known(lhs) && pr->z_rhs_ram != 0xFFFFu) {
                    Ab nr;
                    if (!ab_refine_ne(state_ram_get(&ep->st, pr->z_rhs_ram), lhs.val, &nr)) return false;
                    state_ram_set(&ep->st, pr->z_rhs_ram, nr);
                }
            }
        } else if (pr->z_kind == ZP_BIT_AND) {
            if (val_bit == 1u) {
                Ab cur = state_ram_get(&ep->st, pr->z_addr);
                Ab c = { 0u, pr->z_bit_mask };
                Ab rm;
                if (!ab_meet(cur, c, &rm)) return false;
                state_ram_set(&ep->st, pr->z_addr, rm);
            } else {
                if (!refine_ram_ne_zero_masked(ep, pr->z_addr, pr->z_bit_mask)) return false;
            }
        }
    } else if (flag_bit == BIT_N) {
        if (pr->n_kind == NP_REG) {
            Ab nr;
            if (!ab_refine_bit(*reg_ptr(&ep->st, pr->n_reg), 7, f, &nr)) return false;
            if (!refine_reg_and_src(ep, pr->n_reg, nr)) return false;
        } else if (pr->n_kind == NP_RAM) {
            Ab cur = state_ram_get(&ep->st, pr->n_addr);
            Ab nr;
            if (!ab_refine_bit(cur, 7, f, &nr)) return false;
            state_ram_set(&ep->st, pr->n_addr, nr);
        }
    } else if (flag_bit == BIT_C) {
        if (pr->c_kind == CP_CMP) {
            uint8_t r = pr->c_reg;
            Ab lhs = *reg_ptr(&ep->st, r);
            Ab rhs = pr->c_cmp_rhs;
            if (pr->c_rhs_ram != 0xFFFFu) {
                Ab rm;
                if (!ab_meet(rhs, state_ram_get(&ep->st, pr->c_rhs_ram), &rm)) return false;
                rhs = rm;
            }
            if (val_bit == 1u) {
                /* lhs >= rhs */
                Ab nlhs;
                if (!ab_refine_range(lhs, ab_lo(rhs), 255u, &nlhs)) return false;
                if (!refine_reg_and_src(ep, r, nlhs)) return false;
                if (pr->c_rhs_ram != 0xFFFFu) {
                    Ab nrhs;
                    if (!ab_refine_range(rhs, 0u, ab_hi(nlhs), &nrhs)) return false;
                    state_ram_set(&ep->st, pr->c_rhs_ram, nrhs);
                }
            } else {
                /* lhs < rhs */
                uint8_t rhi = ab_hi(rhs);
                if (rhi == 0u) return false;
                Ab nlhs;
                if (!ab_refine_range(lhs, 0u, (uint8_t)(rhi - 1u), &nlhs)) return false;
                if (!refine_reg_and_src(ep, r, nlhs)) return false;
                if (pr->c_rhs_ram != 0xFFFFu) {
                    uint8_t llo = ab_lo(nlhs);
                    if (llo == 255u) return false;
                    Ab nrhs;
                    if (!ab_refine_range(rhs, (uint8_t)(llo + 1u), 255u, &nrhs)) return false;
                    state_ram_set(&ep->st, pr->c_rhs_ram, nrhs);
                }
            }
        } else if (pr->c_kind == CP_BIT_RAM) {
            Ab cur = state_ram_get(&ep->st, pr->c_addr);
            Ab nr;
            if (!ab_refine_bit(cur, pr->c_bit_pos, f, &nr)) return false;
            state_ram_set(&ep->st, pr->c_addr, nr);
        }
    } else if (flag_bit == BIT_V) {
        if (pr->v_kind == VP_BIT_RAM) {
            Ab cur = state_ram_get(&ep->st, pr->v_addr);
            Ab nr;
            if (!ab_refine_bit(cur, 6, f, &nr)) return false;
            state_ram_set(&ep->st, pr->v_addr, nr);
        }
    }
    return true;
}

static uint16_t diag_flag_source(const ExecPath *ep, int flag_bit, uint8_t *out_val, uint8_t *out_mask) {
    const Provenance *pr = &ep->prov;
    *out_val = 0; *out_mask = 0;
    if (flag_bit == BIT_Z) {
        if (pr->z_kind == ZP_REG || pr->z_kind == ZP_CMP) {
            Ab v = (pr->z_reg == 0) ? ep->st.a : (pr->z_reg == 1 ? ep->st.x : ep->st.y);
            *out_val = v.val; *out_mask = v.mask;
            return (pr->reg_src[pr->z_reg].kind != RSRC_NONE) ? pr->reg_src[pr->z_reg].addr : 0xFFFFu;
        }
        if (pr->z_kind == ZP_RAM || pr->z_kind == ZP_BIT_AND) {
            Ab v = state_ram_get(&ep->st, pr->z_addr);
            *out_val = v.val; *out_mask = v.mask;
            return pr->z_addr;
        }
    } else if (flag_bit == BIT_N) {
        if (pr->n_kind == NP_REG) {
            Ab v = (pr->n_reg == 0) ? ep->st.a : (pr->n_reg == 1 ? ep->st.x : ep->st.y);
            *out_val = v.val; *out_mask = v.mask;
            return (pr->reg_src[pr->n_reg].kind != RSRC_NONE) ? pr->reg_src[pr->n_reg].addr : 0xFFFFu;
        }
        if (pr->n_kind == NP_RAM) {
            Ab v = state_ram_get(&ep->st, pr->n_addr);
            *out_val = v.val; *out_mask = v.mask;
            return pr->n_addr;
        }
    } else if (flag_bit == BIT_C) {
        if (pr->c_kind == CP_CMP) {
            Ab v = (pr->c_reg == 0) ? ep->st.a : (pr->c_reg == 1 ? ep->st.x : ep->st.y);
            *out_val = v.val; *out_mask = v.mask;
            return (pr->reg_src[pr->c_reg].kind != RSRC_NONE) ? pr->reg_src[pr->c_reg].addr : 0xFFFFu;
        }
        if (pr->c_kind == CP_BIT_RAM) {
            Ab v = state_ram_get(&ep->st, pr->c_addr);
            *out_val = v.val; *out_mask = v.mask;
            return pr->c_addr;
        }
    } else if (flag_bit == BIT_V && pr->v_kind == VP_BIT_RAM) {
        Ab v = state_ram_get(&ep->st, pr->v_addr);
        *out_val = v.val; *out_mask = v.mask;
        return pr->v_addr;
    }
    return 0xFFFFu;
}

static uint16_t instr_len(uint8_t mode) {
    switch (mode) {
        case AM_IMP: case AM_ACC: case AM_RTS: case AM_RTI: case AM_BRK: return 1u;
        case AM_IMM: case AM_ZP: case AM_ZPX: case AM_ZPY:
        case AM_IZX: case AM_IZY: case AM_REL: return 2u;
        case AM_ABS: case AM_ABX: case AM_ABY:
        case AM_JMP_ABS: case AM_JMP_IND: case AM_JSR: return 3u;
        default: return 1u;
    }
}

/*
 * Execute a single instruction on `ep` in-place.
 * Returns:
 *   0 = path ended (either exited cleanly into ctx->res, pruned by seen, or gave up)
 *   1 = continue executing `ep`
 * Note: additional forked paths are pushed onto ctx->work.
 */
static int exec_one_instr(StepCtx *ctx, ExecPath *ep, bool single_instr_mode, AbsState *single_out, int *single_n, int single_cap) {
    uint16_t pc = ep->st.pc;
    /* R1 safety check 1: PC must be in cartridge PRG-ROM [$8000..$FFFD]. */
    if (pc < 0x8000u || (ctx->cfg->strict_side_cond && !single_instr_mode && pc > 0xFFFDu)) {
        ctx_unsafe(ctx, UNSAFE_PC_OUT_OF_ROM, SC_OK, pc, 0,
                   (uint8_t)(pc & 0xFFu), (uint8_t)(pc >> 8), 0xFFFFu);
        return 0;
    }

    uint8_t opcode = rom_read8(ctx->rom, pc);
    DecodedOp dec = DECODE_TABLE[opcode];
    /* R1 safety check 2: official opcode only. */
    if (dec.op == OP_ILL) {
        ctx_unsafe(ctx, UNSAFE_UNOFFICIAL_OP, SC_OK, pc, opcode, 0, 0, 0xFFFFu);
        return 0;
    }

    uint16_t ilen = instr_len(dec.mode);
    if (ctx->cfg->strict_side_cond && !single_instr_mode) {
        /* R1 safety check 1b: all instruction bytes must lie in PRG-ROM ($8000..$FFFF). */
        if ((uint32_t)pc + (uint32_t)ilen > 0x10000u) {
            ctx_unsafe(ctx, UNSAFE_PC_OUT_OF_ROM, SC_OK, pc, opcode,
                       (uint8_t)(pc & 0xFFu), (uint8_t)(pc >> 8), 0xFFFFu);
            return 0;
        }
        /* R1 safety check 3: I flag must be definitely set at every instruction boundary. */
        if (get_flag(&ep->st, BIT_I) != AF_1) {
            ctx_unsafe(ctx, UNSAFE_I_FLAG_CLEAR, SC_OK, pc, opcode,
                       ep->st.p.val, ep->st.p.mask, 0xFFFFu);
            return 0;
        }
        /* R1 safety check 4: BRK is forbidden. */
        if (dec.op == OP_BRK) {
            ctx_unsafe(ctx, UNSAFE_BRK, SC_OK, pc, opcode, 0, 0, 0xFFFFu);
            return 0;
        }
    }

    /* Reset mode: stop when reaching `JMP self` with NMI enabled. */
    if (ctx->is_reset_mode && !single_instr_mode) {
        if (dec.op == OP_JMP && dec.mode == AM_JMP_ABS) {
            uint16_t target = rom_read16(ctx->rom, (uint16_t)(pc + 1u));
            if (target == pc && ep->sc.enabled) {
                step_result_add_exit(ctx->res, &ep->st, ctx->keep, ctx->cfg->merge_one_byte);
                return 0;
            }
        }
        if (ep->sc.enabled) {
            ctx->premature_nmi_windows++;
        }
    }

    /* NMI mode side condition: after re-enabling NMI, ONLY RTI may execute! */
    if (!ctx->is_reset_mode && !single_instr_mode && ctx->cfg->strict_side_cond) {
        if (ep->sc.enabled && dec.op != OP_RTI) {
            ctx_unsafe(ctx, UNSAFE_SIDE_COND, SC_INSTR_AFTER_ENABLE, pc, opcode, 0, 0, 0xFFFFu);
            return 0;
        }
    }

    ep->instrs++;
    ctx->res->instrs_executed++;
    if (ctx->diag) ctx->diag->total_instrs++;
    if (!single_instr_mode) {
        if (ep->instrs > ctx->cfg->max_instrs) {
            ctx_giveup(ctx, GIVEUP_STEP_LIMIT, pc, opcode, ep->instrs, 0, 0, 0xFFFFu);
            return 0;
        }
        if (ctx->cfg->max_total_instrs > 0u && ctx->res->instrs_executed > ctx->cfg->max_total_instrs) {
            ctx_giveup(ctx, GIVEUP_TOTAL_INSTR_LIMIT, pc, opcode,
                       (uint32_t)(ctx->res->instrs_executed > 0xFFFFFFFFull ? 0xFFFFFFFFu : ctx->res->instrs_executed),
                       0, 0, 0xFFFFu);
            return 0;
        }
    }

    uint16_t next_pc = (uint16_t)(pc + ilen);

    switch (dec.op) {
        /* ---- Loads ---- */
        case OP_LDA:
        case OP_LDX:
        case OP_LDY: {
            uint16_t ram_addr;
            Ab v = read_operand(ctx, ep, dec.mode, pc, opcode, &ram_addr);
            uint8_t r = (dec.op == OP_LDA) ? 0u : (dec.op == OP_LDX ? 1u : 2u);
            prov_on_write_reg(&ep->prov, r);
            *reg_ptr(&ep->st, r) = v;
            if (ram_addr != 0xFFFFu) {
                ep->prov.reg_src[r].kind = RSRC_RAM;
                ep->prov.reg_src[r].addr = ram_addr;
                ep->prov.reg_src[r].and_mask = 0xFFu;
            }
            set_nz_reg(ep, r, v);
            ep->st.pc = next_pc;
            break;
        }

        /* ---- Stores ---- */
        case OP_STA:
        case OP_STX:
        case OP_STY: {
            uint8_t r = (dec.op == OP_STA) ? 0u : (dec.op == OP_STX ? 1u : 2u);
            Ab v = *reg_ptr(&ep->st, r);
            uint16_t ram_addr = 0xFFFFu;
            if (!write_operand(ctx, ep, dec.mode, pc, opcode, v, &ram_addr)) return 0;
            if (ram_addr != 0xFFFFu && ep->prov.reg_src[r].kind == RSRC_NONE) {
                ep->prov.reg_src[r].kind = RSRC_RAM;
                ep->prov.reg_src[r].addr = ram_addr;
                ep->prov.reg_src[r].and_mask = 0xFFu;
            }
            ep->st.pc = next_pc;
            break;
        }

        /* ---- Bitwise / Arithmetic ---- */
        case OP_ORA: {
            uint16_t ram_addr;
            Ab v = read_operand(ctx, ep, dec.mode, pc, opcode, &ram_addr);
            prov_on_write_reg(&ep->prov, 0u);
            ep->st.a = ab_or(ep->st.a, v);
            set_nz_reg(ep, 0u, ep->st.a);
            ep->st.pc = next_pc;
            break;
        }
        case OP_AND: {
            uint16_t ram_addr;
            Ab v = read_operand(ctx, ep, dec.mode, pc, opcode, &ram_addr);
            RegSrc prev_src = ep->prov.reg_src[0];
            prov_on_write_reg(&ep->prov, 0u);
            ep->st.a = ab_and(ep->st.a, v);
            if (ab_is_known(v) && prev_src.kind != RSRC_NONE) {
                ep->prov.reg_src[0].kind = RSRC_AND_RAM;
                ep->prov.reg_src[0].addr = prev_src.addr;
                ep->prov.reg_src[0].and_mask = (uint8_t)(prev_src.and_mask & v.val);
            }
            set_nz_reg(ep, 0u, ep->st.a);
            ep->st.pc = next_pc;
            break;
        }
        case OP_EOR: {
            uint16_t ram_addr;
            Ab v = read_operand(ctx, ep, dec.mode, pc, opcode, &ram_addr);
            prov_on_write_reg(&ep->prov, 0u);
            ep->st.a = ab_xor(ep->st.a, v);
            set_nz_reg(ep, 0u, ep->st.a);
            ep->st.pc = next_pc;
            break;
        }
        case OP_ADC:
        case OP_SBC: {
            uint16_t ram_addr;
            Ab v = read_operand(ctx, ep, dec.mode, pc, opcode, &ram_addr);
            uint8_t cin = get_flag(&ep->st, BIT_C);
            AbAdcResult r = (dec.op == OP_ADC) ? ab_adc(ep->st.a, v, cin) : ab_sbc(ep->st.a, v, cin);
            prov_on_write_reg(&ep->prov, 0u);
            ep->st.a = r.res;
            set_flag(&ep->st, BIT_C, r.c);
            set_flag(&ep->st, BIT_V, r.v);
            set_flag(&ep->st, BIT_Z, r.z);
            set_flag(&ep->st, BIT_N, r.n);
            ep->prov.c_kind = CP_NONE;
            ep->prov.v_kind = VP_NONE;
            ep->prov.z_kind = ZP_REG; ep->prov.z_reg = 0u;
            ep->prov.n_kind = NP_REG; ep->prov.n_reg = 0u;
            ep->st.pc = next_pc;
            break;
        }
        case OP_CMP:
        case OP_CPX:
        case OP_CPY: {
            uint16_t ram_addr;
            Ab v = read_operand(ctx, ep, dec.mode, pc, opcode, &ram_addr);
            uint8_t r = (dec.op == OP_CMP) ? 0u : (dec.op == OP_CPX ? 1u : 2u);
            uint8_t fc, fz, fn;
            ab_cmp(*reg_ptr(&ep->st, r), v, &fc, &fz, &fn);
            set_flag(&ep->st, BIT_C, fc);
            set_flag(&ep->st, BIT_Z, fz);
            set_flag(&ep->st, BIT_N, fn);
            ep->prov.c_kind = CP_CMP;
            ep->prov.c_reg = r;
            ep->prov.c_cmp_rhs = v;
            ep->prov.c_rhs_ram = ram_addr;
            ep->prov.z_kind = ZP_CMP;
            ep->prov.z_reg = r;
            ep->prov.z_cmp_rhs = v;
            ep->prov.z_rhs_ram = ram_addr;
            ep->prov.n_kind = NP_NONE;
            ep->st.pc = next_pc;
            break;
        }
        case OP_BIT: {
            uint16_t ram_addr;
            Ab v = read_operand(ctx, ep, dec.mode, pc, opcode, &ram_addr);
            set_flag(&ep->st, BIT_N, af_from_bit(v, 7));
            set_flag(&ep->st, BIT_V, af_from_bit(v, 6));
            set_flag(&ep->st, BIT_Z, ab_flag_z(ab_and(ep->st.a, v)));
            if (ram_addr != 0xFFFFu) {
                ep->prov.n_kind = NP_RAM; ep->prov.n_addr = ram_addr;
                ep->prov.v_kind = VP_BIT_RAM; ep->prov.v_addr = ram_addr;
                if (ab_is_known(ep->st.a)) {
                    ep->prov.z_kind = ZP_BIT_AND;
                    ep->prov.z_addr = ram_addr;
                    ep->prov.z_bit_mask = ep->st.a.val;
                } else {
                    ep->prov.z_kind = ZP_NONE;
                }
            } else {
                ep->prov.n_kind = NP_NONE;
                ep->prov.v_kind = VP_NONE;
                ep->prov.z_kind = ZP_NONE;
            }
            ep->st.pc = next_pc;
            break;
        }

        /* ---- RMW (Accumulator or Memory) ---- */
        case OP_ASL:
        case OP_LSR:
        case OP_ROL:
        case OP_ROR:
        case OP_INC:
        case OP_DEC: {
            if (dec.mode == AM_ACC) {
                RegSrc old_src = ep->prov.reg_src[0];
                uint8_t cin = get_flag(&ep->st, BIT_C);
                uint8_t cout = AF_UNK;
                Ab nv;
                uint8_t shifted_bit = 0;
                if (dec.op == OP_ASL)      { nv = ab_asl(ep->st.a, &cout); shifted_bit = 7; }
                else if (dec.op == OP_LSR) { nv = ab_lsr(ep->st.a, &cout); shifted_bit = 0; }
                else if (dec.op == OP_ROL) { nv = ab_rol(ep->st.a, cin, &cout); shifted_bit = 7; }
                else                       { nv = ab_ror(ep->st.a, cin, &cout); shifted_bit = 0; }
                prov_on_write_reg(&ep->prov, 0u);
                ep->st.a = nv;
                set_flag(&ep->st, BIT_C, cout);
                if (old_src.kind == RSRC_RAM ||
                    (old_src.kind == RSRC_AND_RAM && (old_src.and_mask & (1u << shifted_bit)))) {
                    ep->prov.c_kind = CP_BIT_RAM;
                    ep->prov.c_addr = old_src.addr;
                    ep->prov.c_bit_pos = shifted_bit;
                } else {
                    ep->prov.c_kind = CP_NONE;
                }
                set_nz_reg(ep, 0u, nv);
                ep->st.pc = next_pc;
                break;
            }
            /* Memory RMW */
            AddrSet as;
            if (!resolve_addr(ctx, ep, dec.mode, pc, ctx->cfg->write_limit, &as)) {
                ctx_giveup(ctx, GIVEUP_WRITE_LIMIT, pc, opcode,
                           as.raw_count, as.unk_val, as.unk_mask, as.unk_src_addr);
                return 0;
            }
            /* R1 safety check: no RMW instruction may write $4016 twice or $4015 (DMC). */
            if (ctx->cfg->strict_side_cond && !single_instr_mode) {
                for (uint32_t i = 0; i < as.count; i++) {
                    if (as.addrs[i] == 0x4016u) {
                        ctx_unsafe(ctx, UNSAFE_DOUBLE_WRITE_4016, SC_OK, pc, opcode,
                                   as.unk_val, as.unk_mask, as.unk_src_addr);
                        return 0;
                    }
                    if (as.addrs[i] == 0x4015u) {
                        ctx_unsafe(ctx, UNSAFE_DMC_ENABLE, SC_OK, pc, opcode,
                                   as.unk_val, as.unk_mask, as.unk_src_addr);
                        return 0;
                    }
                }
            }
            uint8_t cin = get_flag(&ep->st, BIT_C);
            if (as.count == 1u) {
                uint16_t a = as.addrs[0];
                Ab old_v = mem_read_concrete(ctx, ep, a, true);
                Ab nv;
                uint8_t fz, fn, fc;
                if (dec.op == OP_INC) {
                    nv = ab_inc(old_v, &fz, &fn);
                    set_flag(&ep->st, BIT_Z, fz);
                    set_flag(&ep->st, BIT_N, fn);
                } else if (dec.op == OP_DEC) {
                    nv = ab_dec(old_v, &fz, &fn);
                    set_flag(&ep->st, BIT_Z, fz);
                    set_flag(&ep->st, BIT_N, fn);
                } else {
                    if (dec.op == OP_ASL)      nv = ab_asl(old_v, &fc);
                    else if (dec.op == OP_LSR) nv = ab_lsr(old_v, &fc);
                    else if (dec.op == OP_ROL) nv = ab_rol(old_v, cin, &fc);
                    else                       nv = ab_ror(old_v, cin, &fc);
                    set_flag(&ep->st, BIT_C, fc);
                    set_flag(&ep->st, BIT_Z, ab_flag_z(nv));
                    set_flag(&ep->st, BIT_N, ab_flag_n(nv));
                    ep->prov.c_kind = CP_NONE;
                }
                if (!mem_write_concrete(ctx, ep, a, nv, true, pc, opcode)) return 0;
                if (a < 0x2000u) {
                    ep->prov.z_kind = ZP_RAM; ep->prov.z_addr = (uint16_t)(a & 0x7FFu);
                    ep->prov.n_kind = NP_RAM; ep->prov.n_addr = (uint16_t)(a & 0x7FFu);
                } else {
                    ep->prov.z_kind = ZP_NONE; ep->prov.n_kind = NP_NONE;
                }
            } else {
                /* Multi-address weak RMW: compute per address and join flags & weak-write. */
                if (ctx->diag) {
                    ctx->diag->total_weak_writes++;
                    if (ctx->cfg->track_forks) {
                        diag_record(ctx->diag->forks, &ctx->diag->n_forks, &ctx->diag->total_forks,
                                    pc, opcode, FORK_WEAK_WR, 0,
                                    as.unk_val, as.unk_mask, as.unk_src_addr, as.count);
                    }
                }
                uint8_t agg_c = AF_EMPTY, agg_z = AF_EMPTY, agg_n = AF_EMPTY;
                Ab new_vals[256];
                for (uint32_t i = 0; i < as.count; i++) {
                    Ab old_v = mem_read_concrete(ctx, ep, as.addrs[i], false);
                    uint8_t fz, fn, fc = AF_EMPTY;
                    if (dec.op == OP_INC) {
                        new_vals[i] = ab_inc(old_v, &fz, &fn);
                    } else if (dec.op == OP_DEC) {
                        new_vals[i] = ab_dec(old_v, &fz, &fn);
                    } else {
                        if (dec.op == OP_ASL)      new_vals[i] = ab_asl(old_v, &fc);
                        else if (dec.op == OP_LSR) new_vals[i] = ab_lsr(old_v, &fc);
                        else if (dec.op == OP_ROL) new_vals[i] = ab_rol(old_v, cin, &fc);
                        else                       new_vals[i] = ab_ror(old_v, cin, &fc);
                        fz = ab_flag_z(new_vals[i]);
                        fn = ab_flag_n(new_vals[i]);
                    }
                    agg_c |= fc; agg_z |= fz; agg_n |= fn;
                }
                for (uint32_t i = 0; i < as.count; i++) {
                    if (!mem_write_concrete(ctx, ep, as.addrs[i], new_vals[i], false, pc, opcode)) return 0;
                }
                if (dec.op != OP_INC && dec.op != OP_DEC) {
                    set_flag(&ep->st, BIT_C, agg_c);
                    ep->prov.c_kind = CP_NONE;
                }
                set_flag(&ep->st, BIT_Z, agg_z);
                set_flag(&ep->st, BIT_N, agg_n);
                ep->prov.z_kind = ZP_NONE;
                ep->prov.n_kind = NP_NONE;
            }
            ep->st.pc = next_pc;
            break;
        }

        /* ---- Register INC/DEC & Transfers ---- */
        case OP_INX: case OP_INY: case OP_DEX: case OP_DEY: {
            uint8_t r = (dec.op == OP_INX || dec.op == OP_DEX) ? 1u : 2u;
            uint8_t fz, fn;
            Ab nv = (dec.op == OP_INX || dec.op == OP_INY)
                  ? ab_inc(*reg_ptr(&ep->st, r), &fz, &fn)
                  : ab_dec(*reg_ptr(&ep->st, r), &fz, &fn);
            prov_on_write_reg(&ep->prov, r);
            *reg_ptr(&ep->st, r) = nv;
            set_flag(&ep->st, BIT_Z, fz);
            set_flag(&ep->st, BIT_N, fn);
            ep->prov.z_kind = ZP_REG; ep->prov.z_reg = r;
            ep->prov.n_kind = NP_REG; ep->prov.n_reg = r;
            ep->st.pc = next_pc;
            break;
        }
        case OP_TAX: case OP_TAY: case OP_TXA: case OP_TYA: {
            uint8_t from = (dec.op == OP_TAX || dec.op == OP_TAY) ? 0u : (dec.op == OP_TXA ? 1u : 2u);
            uint8_t to   = (dec.op == OP_TXA || dec.op == OP_TYA) ? 0u : (dec.op == OP_TAX ? 1u : 2u);
            RegSrc src = ep->prov.reg_src[from];
            Ab v = *reg_ptr(&ep->st, from);
            prov_on_write_reg(&ep->prov, to);
            *reg_ptr(&ep->st, to) = v;
            ep->prov.reg_src[to] = src;
            set_nz_reg(ep, to, v);
            ep->st.pc = next_pc;
            break;
        }
        case OP_TSX: {
            prov_on_write_reg(&ep->prov, 1u);
            ep->st.x = ep->st.s;
            set_nz_reg(ep, 1u, ep->st.x);
            ep->st.pc = next_pc;
            break;
        }
        case OP_TXS: {
            ep->st.s = ep->st.x;
            ep->st.pc = next_pc;
            break;
        }

        /* ---- Flags & NOP ---- */
        case OP_CLC: set_flag(&ep->st, BIT_C, AF_0); ep->prov.c_kind = CP_NONE; ep->st.pc = next_pc; break;
        case OP_SEC: set_flag(&ep->st, BIT_C, AF_1); ep->prov.c_kind = CP_NONE; ep->st.pc = next_pc; break;
        case OP_CLD: set_flag(&ep->st, BIT_D, AF_0); ep->st.pc = next_pc; break;
        case OP_SED: set_flag(&ep->st, BIT_D, AF_1); ep->st.pc = next_pc; break;
        case OP_CLI: set_flag(&ep->st, BIT_I, AF_0); ep->st.pc = next_pc; break;
        case OP_SEI: set_flag(&ep->st, BIT_I, AF_1); ep->st.pc = next_pc; break;
        case OP_CLV: set_flag(&ep->st, BIT_V, AF_0); ep->prov.v_kind = VP_NONE; ep->st.pc = next_pc; break;
        case OP_NOP: ep->st.pc = next_pc; break;

        /* ---- Stack ---- */
        case OP_PHA:
            if (!stack_push(ctx, ep, ep->st.a, pc, opcode)) return 0;
            ep->st.pc = next_pc;
            break;
        case OP_PHP: {
            Ab pushed = { (uint8_t)(ep->st.p.val | MASK_B | MASK_U),
                          (uint8_t)(ep->st.p.mask | MASK_B | MASK_U) };
            if (!stack_push(ctx, ep, pushed, pc, opcode)) return 0;
            ep->st.pc = next_pc;
            break;
        }
        case OP_PLA: {
            Ab v;
            if (!stack_pull(ctx, ep, &v, pc, opcode)) return 0;
            prov_on_write_reg(&ep->prov, 0u);
            ep->st.a = v;
            set_nz_reg(ep, 0u, v);
            ep->st.pc = next_pc;
            break;
        }
        case OP_PLP: {
            Ab v;
            if (!stack_pull(ctx, ep, &v, pc, opcode)) return 0;
            ep->st.p.mask = (uint8_t)(v.mask | MASK_B | MASK_U);
            ep->st.p.val  = (uint8_t)((v.val | MASK_U) & (uint8_t)~MASK_B);
            ep->prov.z_kind = ZP_NONE;
            ep->prov.n_kind = NP_NONE;
            ep->prov.c_kind = CP_NONE;
            ep->prov.v_kind = VP_NONE;
            ep->st.pc = next_pc;
            break;
        }

        /* ---- Relative Branches ---- */
        case OP_BPL: case OP_BMI: case OP_BVC: case OP_BVS:
        case OP_BCC: case OP_BCS: case OP_BNE: case OP_BEQ: {
            int flag_bit = (dec.op == OP_BPL || dec.op == OP_BMI) ? BIT_N
                         : (dec.op == OP_BVC || dec.op == OP_BVS) ? BIT_V
                         : (dec.op == OP_BCC || dec.op == OP_BCS) ? BIT_C : BIT_Z;
            uint8_t take_val = (dec.op == OP_BMI || dec.op == OP_BVS ||
                                dec.op == OP_BCS || dec.op == OP_BEQ) ? 1u : 0u;
            int8_t rel = (int8_t)rom_read8(ctx->rom, (uint16_t)(pc + 1u));
            uint16_t target = (uint16_t)((int32_t)next_pc + (int32_t)rel);
            uint8_t fl = get_flag(&ep->st, flag_bit);

            bool can_take   = (fl & (take_val ? AF_1 : AF_0)) != 0u;
            bool can_notake = (fl & (take_val ? AF_0 : AF_1)) != 0u;

            if (can_take && !can_notake) {
                if (!refine_on_flag(ep, flag_bit, take_val)) return 0;
                ep->st.pc = target;
                break;
            }
            if (!can_take && can_notake) {
                if (!refine_on_flag(ep, flag_bit, (uint8_t)(1u - take_val))) return 0;
                ep->st.pc = next_pc;
                break;
            }

            /* Both branches potentially feasible: refine each and check feasibility! */
            ExecPath taken = *ep;
            ExecPath untaken = *ep;
            bool ok_t = refine_on_flag(&taken, flag_bit, take_val);
            bool ok_u = refine_on_flag(&untaken, flag_bit, (uint8_t)(1u - take_val));
            taken.st.pc = target;
            untaken.st.pc = next_pc;

            if (!ok_t && !ok_u) return 0;
            if (ok_t && !ok_u) { *ep = taken; break; }
            if (!ok_t && ok_u) { *ep = untaken; break; }

            if (single_instr_mode) {
                if (*single_n < single_cap) single_out[(*single_n)++] = untaken.st;
                if (*single_n < single_cap) single_out[(*single_n)++] = taken.st;
                return 0;
            }

            /* Genuine fork! Record diagnostics. */
            if (ctx->res->first_fork_pc == 0u && target > pc) {
                ctx->res->first_fork_pc = pc;
                ctx->res->first_fork_opcode = opcode;
            }
            if (ctx->diag && ctx->cfg->track_forks) {
                uint8_t dv, dm;
                uint16_t sa = diag_flag_source(ep, flag_bit, &dv, &dm);
                uint8_t fk = (flag_bit == BIT_N) ? FORK_BRANCH_N
                           : (flag_bit == BIT_V) ? FORK_BRANCH_V
                           : (flag_bit == BIT_C) ? FORK_BRANCH_C : FORK_BRANCH_Z;
                diag_record(ctx->diag->forks, &ctx->diag->n_forks, &ctx->diag->total_forks,
                            pc, opcode, fk, (uint8_t)flag_bit, dv, dm, sa, 1u);
            }

            taken.forks_on_path++;
            untaken.forks_on_path++;

            /* Deduplicate/cycle-detect at both taken and untaken targets on a fork. */
            bool is_back = (target <= pc);
            bool taken_pruned = ctx_check_or_add_seen(ctx, &taken, is_back);
            bool untaken_pruned = ctx_check_or_add_seen(ctx, &untaken, false);

            if (taken_pruned && untaken_pruned) return 0;
            if (!taken_pruned && untaken_pruned) {
                *ep = taken;
                break;
            }
            if (taken_pruned && !untaken_pruned) {
                *ep = untaken;
                break;
            }
            if (is_back) {
                /* For backward edges (e.g. $2002 poll loops), close the tight loop immediately
                 * before exploring the forward fallthrough so BackRing catches it in 2 iterations. */
                if (!ctx_push_work(ctx, &untaken)) {
                    uint8_t dv, dm;
                    uint16_t sa = diag_flag_source(ep, flag_bit, &dv, &dm);
                    ctx_giveup(ctx, GIVEUP_PATH_LIMIT, pc, opcode,
                               ctx->work_len, dv, dm, sa);
                    return 0;
                }
                *ep = taken;
                break;
            }
            if (!ctx_push_work(ctx, &taken)) {
                uint8_t dv, dm;
                uint16_t sa = diag_flag_source(ep, flag_bit, &dv, &dm);
                ctx_giveup(ctx, GIVEUP_PATH_LIMIT, pc, opcode,
                           ctx->work_len, dv, dm, sa);
                return 0;
            }
            /* Continue current path on the untaken (forward) branch first. */
            *ep = untaken;
            break;
        }

        /* ---- Jumps & Calls ---- */
        case OP_JMP: {
            if (dec.mode == AM_JMP_ABS) {
                uint16_t target = rom_read16(ctx->rom, (uint16_t)(pc + 1u));
                ep->st.pc = target;
                if (!single_instr_mode && target <= pc && ep->forks_on_path > 0u) {
                    if (ctx_check_or_add_seen(ctx, ep, true)) return 0;
                }
                break;
            }
            /* AM_JMP_IND with NMOS 6502 page-wrap bug: ($xxFF) reads lo from $xxFF, hi from $xx00. */
            uint16_t ptr = rom_read16(ctx->rom, (uint16_t)(pc + 1u));
            uint16_t ptr_hi = (uint16_t)((ptr & 0xFF00u) | ((ptr + 1u) & 0x00FFu));
            Ab lo = mem_read_concrete(ctx, ep, ptr, true);
            Ab hi = mem_read_concrete(ctx, ep, ptr_hi, true);
            uint32_t lc = ab_count(lo), hc = ab_count(hi);
            uint32_t prod = lc * hc;
            if (prod == 1u) {
                uint16_t target = (uint16_t)((uint16_t)lo.val | ((uint16_t)hi.val << 8));
                ep->st.pc = target;
                break;
            }
            if (prod > ctx->cfg->jump_limit) {
                uint8_t dv = (lc > 1) ? lo.val : hi.val;
                uint8_t dm = (lc > 1) ? lo.mask : hi.mask;
                uint16_t sa = (ptr < 0x2000u) ? (uint16_t)(((lc > 1) ? ptr : ptr_hi) & 0x7FFu) : 0xFFFFu;
                ctx_giveup(ctx, GIVEUP_JUMP_LIMIT, pc, opcode, prod, dv, dm, sa);
                return 0;
            }
            if (ctx->diag && ctx->cfg->track_forks) {
                uint16_t sa = (ptr < 0x2000u) ? (uint16_t)(ptr & 0x7FFu) : 0xFFFFu;
                diag_record(ctx->diag->forks, &ctx->diag->n_forks, &ctx->diag->total_forks,
                            pc, opcode, FORK_JMP_IND, 0, lo.val, lo.mask, sa, prod - 1u);
            }
            uint8_t lvs[256], hvs[256];
            ab_enumerate(lo, lvs);
            ab_enumerate(hi, hvs);
            bool first = true;
            ExecPath base_ep = *ep;
            base_ep.forks_on_path++;
            for (uint32_t hi_i = 0; hi_i < hc; hi_i++) {
                for (uint32_t lo_i = 0; lo_i < lc; lo_i++) {
                    uint16_t target = (uint16_t)((uint16_t)lvs[lo_i] | ((uint16_t)hvs[hi_i] << 8));
                    if (single_instr_mode) {
                        if (*single_n < single_cap) {
                            AbsState s = base_ep.st;
                            s.pc = target;
                            single_out[(*single_n)++] = s;
                        }
                    } else if (first) {
                        *ep = base_ep;
                        ep->st.pc = target;
                        first = false;
                    } else {
                        ExecPath br = base_ep;
                        br.st.pc = target;
                        if (!ctx_push_work(ctx, &br)) {
                            ctx_giveup(ctx, GIVEUP_PATH_LIMIT, pc, opcode,
                                       ctx->work_len, lo.val, lo.mask, 0xFFFFu);
                            return 0;
                        }
                    }
                }
            }
            if (single_instr_mode) return 0;
            break;
        }
        case OP_JSR: {
            uint16_t target = rom_read16(ctx->rom, (uint16_t)(pc + 1u));
            uint16_t ret = (uint16_t)(pc + 2u);
            if (!stack_push(ctx, ep, ab_const((uint8_t)(ret >> 8)), pc, opcode)) return 0;
            if (!stack_push(ctx, ep, ab_const((uint8_t)(ret & 0xFFu)), pc, opcode)) return 0;
            ep->st.pc = target;
            break;
        }
        case OP_RTS: {
            Ab lo, hi;
            if (!stack_pull(ctx, ep, &lo, pc, opcode)) return 0;
            if (!stack_pull(ctx, ep, &hi, pc, opcode)) return 0;
            uint32_t lc = ab_count(lo), hc = ab_count(hi);
            uint32_t prod = lc * hc;
            if (prod == 1u) {
                uint16_t ret = (uint16_t)((uint16_t)lo.val | ((uint16_t)hi.val << 8));
                ep->st.pc = (uint16_t)(ret + 1u);
                if (!single_instr_mode && ep->forks_on_path > 0u) {
                    if (ctx_check_or_add_seen(ctx, ep, false)) return 0;
                }
                break;
            }
            if (prod > ctx->cfg->jump_limit) {
                ctx_giveup(ctx, GIVEUP_JUMP_LIMIT, pc, opcode, prod,
                           (lc > 1) ? lo.val : hi.val, (lc > 1) ? lo.mask : hi.mask, 0xFFFFu);
                return 0;
            }
            if (ctx->diag && ctx->cfg->track_forks) {
                diag_record(ctx->diag->forks, &ctx->diag->n_forks, &ctx->diag->total_forks,
                            pc, opcode, FORK_RTS, 0, lo.val, lo.mask, 0xFFFFu, prod - 1u);
            }
            uint8_t lvs[256], hvs[256];
            ab_enumerate(lo, lvs);
            ab_enumerate(hi, hvs);
            bool first = true;
            ExecPath base_ep = *ep;
            base_ep.forks_on_path++;
            for (uint32_t hi_i = 0; hi_i < hc; hi_i++) {
                for (uint32_t lo_i = 0; lo_i < lc; lo_i++) {
                    uint16_t target = (uint16_t)(((uint16_t)lvs[lo_i] | ((uint16_t)hvs[hi_i] << 8)) + 1u);
                    if (single_instr_mode) {
                        if (*single_n < single_cap) {
                            AbsState s = base_ep.st;
                            s.pc = target;
                            single_out[(*single_n)++] = s;
                        }
                    } else if (first) {
                        *ep = base_ep;
                        ep->st.pc = target;
                        first = false;
                    } else {
                        ExecPath br = base_ep;
                        br.st.pc = target;
                        if (!ctx_push_work(ctx, &br)) {
                            ctx_giveup(ctx, GIVEUP_PATH_LIMIT, pc, opcode,
                                       ctx->work_len, lo.val, lo.mask, 0xFFFFu);
                            return 0;
                        }
                    }
                }
            }
            if (single_instr_mode) return 0;
            break;
        }
        case OP_RTI: {
            Ab pv, lo, hi;
            if (!stack_pull(ctx, ep, &pv, pc, opcode)) return 0;
            if (!stack_pull(ctx, ep, &lo, pc, opcode)) return 0;
            if (!stack_pull(ctx, ep, &hi, pc, opcode)) return 0;
            ep->st.p.mask = (uint8_t)(pv.mask | MASK_B | MASK_U);
            ep->st.p.val  = (uint8_t)((pv.val | MASK_U) & (uint8_t)~MASK_B);
            ep->prov.z_kind = ZP_NONE;
            ep->prov.n_kind = NP_NONE;
            ep->prov.c_kind = CP_NONE;
            ep->prov.v_kind = VP_NONE;

            if (single_instr_mode) {
                uint32_t lc = ab_count(lo), hc = ab_count(hi);
                if (lc * hc > ctx->cfg->jump_limit) return 0;
                uint8_t lvs[256], hvs[256];
                ab_enumerate(lo, lvs);
                ab_enumerate(hi, hvs);
                for (uint32_t hi_i = 0; hi_i < hc; hi_i++) {
                    for (uint32_t lo_i = 0; lo_i < lc; lo_i++) {
                        if (*single_n < single_cap) {
                            AbsState s = ep->st;
                            s.pc = (uint16_t)((uint16_t)lvs[lo_i] | ((uint16_t)hvs[hi_i] << 8));
                            single_out[(*single_n)++] = s;
                        }
                    }
                }
                return 0;
            }

            /* NMI step completion + R1 safety & sec 2 side-condition checks! */
            if (ctx->cfg->strict_side_cond) {
                if (!ep->sc.enabled) {
                    ctx_unsafe(ctx, UNSAFE_SIDE_COND, SC_RTI_WITHOUT_ENABLE, pc, opcode, 0, 0, 0xFFFFu);
                    return 0;
                }
                if (!ab_is_known(ep->st.s) || ep->st.s.val != ep->sc.entry_s) {
                    ctx_unsafe(ctx, UNSAFE_SIDE_COND, SC_RTI_WRONG_SP, pc, opcode,
                               ep->st.s.val, ep->st.s.mask, 0xFFFFu);
                    return 0;
                }
                if (get_flag(&ep->st, BIT_I) != AF_1) {
                    ctx_unsafe(ctx, UNSAFE_I_FLAG_CLEAR, SC_OK, pc, opcode,
                               ep->st.p.val, ep->st.p.mask, 0xFFFFu);
                    return 0;
                }
            }
            if (!ab_is_known(lo) || !ab_is_known(hi)) {
                ctx_unsafe(ctx, UNSAFE_SIDE_COND, SC_RTI_WRONG_PC, pc, opcode,
                           lo.val, lo.mask, 0xFFFFu);
                return 0;
            }
            uint16_t ret_pc = (uint16_t)((uint16_t)lo.val | ((uint16_t)hi.val << 8));
            if (ctx->cfg->strict_side_cond && ret_pc != ep->sc.idle_pc) {
                ctx_unsafe(ctx, UNSAFE_SIDE_COND, SC_RTI_WRONG_PC, pc, opcode,
                           lo.val, hi.val, 0xFFFFu);
                return 0;
            }
            ep->st.pc = ret_pc;
            if (ctx->cfg->goal && goal_may_hold(&ep->st, ctx->cfg->goal)) {
                ctx->res->may_hit_goal_mid_step = true;
            }
            if (!step_result_add_exit(ctx->res, &ep->st, ctx->keep, ctx->cfg->merge_one_byte)) {
                ctx_giveup(ctx, GIVEUP_PATH_LIMIT, pc, opcode, ctx->res->n_exits, 0, 0, 0xFFFFu);
                return 0;
            }
            if (ctx->res->n_exits > ctx->cfg->max_exits) {
                ctx_giveup(ctx, GIVEUP_PATH_LIMIT, pc, opcode, ctx->res->n_exits, 0, 0, 0xFFFFu);
                return 0;
            }
            return 0; /* Path finished cleanly! */
        }
        case OP_BRK: {
            uint16_t ret = (uint16_t)(pc + 2u);
            if (!stack_push(ctx, ep, ab_const((uint8_t)(ret >> 8)), pc, opcode)) return 0;
            if (!stack_push(ctx, ep, ab_const((uint8_t)(ret & 0xFFu)), pc, opcode)) return 0;
            Ab pushed = { (uint8_t)(ep->st.p.val | MASK_B | MASK_U),
                          (uint8_t)(ep->st.p.mask | MASK_B | MASK_U) };
            if (!stack_push(ctx, ep, pushed, pc, opcode)) return 0;
            set_flag(&ep->st, BIT_I, AF_1);
            ep->st.pc = rom_read16(ctx->rom, 0xFFFEu);
            break;
        }
        default:
            ctx_unsafe(ctx, UNSAFE_UNOFFICIAL_OP, SC_OK, pc, opcode, 0, 0, 0xFFFFu);
            return 0;
    }

    if (single_instr_mode) {
        if (*single_n < single_cap) single_out[(*single_n)++] = ep->st;
        return 0;
    }
    return 1;
}

static void run_worklist(StepCtx *ctx) {
    while (ctx->work_len > 0 && !ctx->res->gave_up && !ctx->res->has_unsafe) {
        ExecPath ep = ctx->work[--ctx->work_len];
        ctx->res->paths_explored++;
        while (!ctx->res->gave_up && !ctx->res->has_unsafe) {
            int cont = exec_one_instr(ctx, &ep, false, NULL, NULL, 0);
            if (!cont) break;
        }
    }
    if (ctx->res->gave_up || ctx->res->has_unsafe) {
        /* Sound over-approximation: successor is the set of all states { Top }. */
        ctx->res->n_exits = 0;
        AbsState top;
        state_set_top(&top);
        step_result_push_raw(ctx->res, &top);
    }
}

bool abs_run_reset(
    const NromRom *rom,
    uint8_t ram_fill,
    const StepConfig *cfg,
    StepResult *res,
    StepDiag *diag,
    uint32_t *out_premature_nmi_windows
) {
    step_result_clear(res);
    StepCtx ctx;
    ctx_init(&ctx);
    ctx.rom = rom;
    ctx.pad[0] = ab_top();
    ctx.pad[1] = ab_top();
    ctx.keep = NULL;
    ctx.cfg = cfg;
    ctx.res = res;
    ctx.diag = diag;
    ctx.is_reset_mode = true;

    ExecPath init;
    memset(&init, 0, sizeof(init));
    memset(init.st.ram_val.b, ram_fill, RAM_SIZE);
    memset(init.st.ram_mask.b, 0xFF, RAM_SIZE);
    init.st.pc = rom_read16(rom, 0xFFFCu);
    init.st.a = ab_const(0u);
    init.st.x = ab_const(0u);
    init.st.y = ab_const(0u);
    init.st.s = ab_const(0xFDu); /* After 7-cycle reset sequence (0x00 - 3) */
    init.st.p = ab_const(MASK_U | MASK_I);
    init.st.shift[0] = ab_const(0u);
    init.st.shift[1] = ab_const(0u);
    init.st.strobe = AF_0;
    prov_clear(&init.prov);
    ppu_trans_unknown(&init.ppu);

    ctx_push_work(&ctx, &init);
    run_worklist(&ctx);
    if (out_premature_nmi_windows) {
        *out_premature_nmi_windows = ctx.premature_nmi_windows;
    }
    ctx_free(&ctx);
    return !res->gave_up && !res->has_unsafe && res->n_exits > 0;
}

void abs_step_nmi(
    const NromRom *rom,
    const AbsState *in,
    Ab pad0,
    Ab pad1,
    const KeepMask *keep,
    const StepConfig *cfg,
    StepResult *res,
    StepDiag *diag
) {
    step_result_clear(res);
    if (in->is_top) {
        res->gave_up = true;
        res->giveup_reason = GIVEUP_INPUT_TOP;
        if (cfg->goal && cfg->goal->n_clauses > 0u) res->may_hit_goal_mid_step = true;
        AbsState top;
        state_set_top(&top);
        step_result_push_raw(res, &top);
        return;
    }

    if (cfg->goal && goal_may_hold(in, cfg->goal)) {
        res->may_hit_goal_mid_step = true;
    }

    StepCtx ctx;
    ctx_init(&ctx);
    ctx.rom = rom;
    ctx.pad[0] = pad0;
    ctx.pad[1] = pad1;
    ctx.keep = keep;
    ctx.cfg = cfg;
    ctx.res = res;
    ctx.diag = diag;
    ctx.is_reset_mode = false;

    ExecPath init;
    memset(&init, 0, sizeof(init));
    init.st = *in;
    prov_clear(&init.prov);
    ppu_trans_unknown(&init.ppu);
    init.sc.idle_pc = in->pc;

    if (!ab_is_known(in->s)) {
        ctx_giveup(&ctx, GIVEUP_UNK_SP, in->pc, 0, ab_count(in->s),
                   in->s.val, in->s.mask, 0xFFFFu);
        run_worklist(&ctx);
        ctx_free(&ctx);
        return;
    }
    init.sc.entry_s = in->s.val;

    /* R1 safety check on idle-loop entry: PC in $8000..$FFFD and I flag set. */
    if (cfg->strict_side_cond) {
        if (in->pc < 0x8000u || in->pc > 0xFFFDu) {
            ctx_unsafe(&ctx, UNSAFE_PC_OUT_OF_ROM, SC_OK, in->pc, 0,
                       (uint8_t)(in->pc & 0xFFu), (uint8_t)(in->pc >> 8), 0xFFFFu);
            run_worklist(&ctx);
            ctx_free(&ctx);
            return;
        }
        if (get_flag(in, BIT_I) != AF_1) {
            ctx_unsafe(&ctx, UNSAFE_I_FLAG_CLEAR, SC_OK, in->pc, 0,
                       in->p.val, in->p.mask, 0xFFFFu);
            run_worklist(&ctx);
            ctx_free(&ctx);
            return;
        }
    }

    /* NMI entry: push PCH, PCL, P (B=0, U=1), set I=1, jump through [$FFFA]. */
    uint16_t ret_pc = in->pc;
    stack_push(&ctx, &init, ab_const((uint8_t)(ret_pc >> 8)), ret_pc, 0);
    stack_push(&ctx, &init, ab_const((uint8_t)(ret_pc & 0xFFu)), ret_pc, 0);
    Ab pushed_p = { (uint8_t)((in->p.val | MASK_U) & (uint8_t)~MASK_B),
                    (uint8_t)(in->p.mask | MASK_U | MASK_B) };
    stack_push(&ctx, &init, pushed_p, ret_pc, 0);
    set_flag(&init.st, BIT_I, AF_1);
    init.st.pc = rom_read16(rom, 0xFFFAu);

    ctx_push_work(&ctx, &init);
    run_worklist(&ctx);
    ctx_free(&ctx);
}

int abs_exec_single_instr(
    const NromRom *rom,
    const AbsState *in,
    AbsState *out_buf,
    int out_cap
) {
    StepConfig cfg = step_config_default();
    cfg.strict_side_cond = false;
    StepResult res;
    step_result_init(&res);

    StepCtx ctx;
    ctx_init(&ctx);
    ctx.rom = rom;
    ctx.pad[0] = ab_const(0u);
    ctx.pad[1] = ab_const(0u);
    ctx.cfg = &cfg;
    ctx.res = &res;

    ExecPath ep;
    memset(&ep, 0, sizeof(ep));
    ep.st = *in;
    prov_clear(&ep.prov);
    ppu_trans_unknown(&ep.ppu);

    int n = 0;
    exec_one_instr(&ctx, &ep, true, out_buf, &n, out_cap);
    step_result_free(&res);
    ctx_free(&ctx);
    return n;
}
