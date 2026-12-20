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

/* Register provenance: links A/X/Y back to an affine or masked RAM byte. */
enum {
    RSRC_NONE    = 0,
    RSRC_RAM     = 1, /* reg == (RAM[addr] + param) mod 256 */
    RSRC_AND_RAM = 2  /* reg == RAM[addr] & param */
};

typedef struct {
    uint8_t  kind;
    uint8_t  param;   /* add_off for RSRC_RAM, and_mask for RSRC_AND_RAM */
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
    uint64_t reg_set[3][4]; /* exact 256-bit transient value-set for A/X/Y when valid */
    uint8_t  reg_set_valid[3];
    uint64_t zp_set[16][4]; /* exact 256-bit transient value-set for $00..$0F when valid */
    uint16_t zp_set_valid;  /* bit i = 1 iff zp_set[i] is valid */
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

/* Minimum CPU cycles between VBlank/NMI and next VBlank (crates/lift/specs/Machine.antt). */
#define LIFT_MIN_TICK_GAP 20000u
/* Max post-RTI resume instructions after returning to a non-idle premature reset PC. */
#define LIFT_POST_RTI_MAX_INSTRS 64u

/* Side-condition tracking per path (crates/lift/specs/Machine.antt & docs/optimality.md §2). */
typedef struct {
    uint8_t  disabled;         /* NMI has been disabled by a definite $2000.7 = 0 write */
    uint8_t  read_2002;        /* $2002 has been definitely read while disabled */
    uint8_t  enabled;          /* NMI has been enabled by a definite $2000.7 = 1 write */
    uint8_t  nmi_inhibit;      /* 1-instr delay after 0->1 last-cycle $2000.7=1 write */
    uint8_t  post_rti;         /* 1 after RTI returned to a non-idle premature reset PC */
    uint8_t  post_rti_instrs;  /* instructions executed in post_rti mode */
    uint8_t  entry_s;          /* S at entry before NMI push */
    uint16_t idle_pc;          /* PC at entry before NMI push */
    uint32_t pre_disable_instrs;
    uint32_t pre_disable_cycles;
    uint32_t total_cycles;     /* upper-bound cycles since NMI entry (capped at LIFT_MIN_TICK_GAP) */
    uint16_t strobe_count;     /* $4016 writes that latch strobe in this step (audit only) */
} SideCond;

/*
 * Read-only shadow tracker used ONLY when StepConfig.audit != NULL to count how
 * many $2007 reads the legacy CHR-ROM slice would have answered from the image.
 * Never influences execution: in L (Machine.antt MemAgrees), every read of
 * $2000..$3FFF returns an unconstrained oracle byte (ab_top()).
 */
typedef struct {
    uint8_t  render_on;
    uint8_t  w;
    uint8_t  inc32;
    uint8_t  t_hi_known;
    uint8_t  t_hi;
    uint8_t  v_known;
    uint16_t v;
} AuditPpuShadow;

static inline void audit_ppu_unknown(AuditPpuShadow *p) {
    p->render_on = AF_UNK;
    p->w = AF_UNK;
    p->inc32 = AF_UNK;
    p->t_hi_known = 0u;
    p->t_hi = 0u;
    p->v_known = 0u;
    p->v = 0u;
}

static inline void audit_ppu_join(AuditPpuShadow *dst, const AuditPpuShadow *a, const AuditPpuShadow *b) {
    dst->render_on = (uint8_t)(a->render_on | b->render_on);
    dst->w = (uint8_t)(a->w | b->w);
    dst->inc32 = (uint8_t)(a->inc32 | b->inc32);
    if (a->t_hi_known && b->t_hi_known && a->t_hi == b->t_hi) {
        dst->t_hi_known = 1u;
        dst->t_hi = a->t_hi;
    } else {
        dst->t_hi_known = 0u;
        dst->t_hi = 0u;
    }
    if (a->v_known && b->v_known && a->v == b->v) {
        dst->v_known = 1u;
        dst->v = a->v;
    } else {
        dst->v_known = 0u;
        dst->v = 0u;
    }
}

typedef struct {
    AbsState       st;
    Provenance     prov;
    SideCond       sc;
    AuditPpuShadow audit_ppu;
    uint64_t       ret_stack_mask[4]; /* bit k=1 iff $0100+k holds a pushed return address */
    uint32_t       instrs;
    uint32_t       forks_on_path;
    uint16_t       loop_depth;
} ExecPath;

static inline void vset_zero(uint64_t s[4]) {
    s[0] = s[1] = s[2] = s[3] = 0ull;
}

static inline void vset_add_ab(uint64_t s[4], Ab a) {
    uint8_t vs[256];
    uint32_t n = ab_enumerate(a, vs);
    for (uint32_t i = 0; i < n; i++) {
        uint8_t c = vs[i];
        s[c >> 6] |= (1ull << (c & 63u));
    }
}

static inline void vset_clear_bit(uint64_t s[4], uint8_t c) {
    s[c >> 6] &= ~(1ull << (c & 63u));
}

static inline bool vset_filter_ab(uint64_t s[4], Ab a, Ab *out) {
    uint8_t kb_lo = 0xFFu, kb_hi = 0x00u, mn = 0xFFu, mx = 0x00u;
    bool any = false;
    for (int w = 0; w < 4; w++) {
        uint64_t bits = s[w];
        uint64_t kept = 0ull;
        while (bits) {
            int b = __builtin_ctzll(bits);
            bits &= bits - 1ull;
            uint8_t c = (uint8_t)((w << 6) | b);
            if (ab_contains(a, c)) {
                kept |= (1ull << b);
                kb_lo &= c; kb_hi |= c;
                if (c < mn) mn = c;
                if (c > mx) mx = c;
                any = true;
            }
        }
        s[w] = kept;
    }
    if (!any) return false;
    Ab kb = ab_from_lohi(kb_lo, kb_hi);
    if (!ab_reduce(kb.val, kb.mask, mn, mx, out)) *out = kb;
    return true;
}

static inline uint32_t vset_enum_inter(const uint64_t s[4], Ab a, uint8_t out[256]) {
    uint32_t n = 0u;
    for (int w = 0; w < 4; w++) {
        uint64_t bits = s[w];
        while (bits) {
            int b = __builtin_ctzll(bits);
            bits &= bits - 1ull;
            uint8_t c = (uint8_t)((w << 6) | b);
            if (ab_contains(a, c)) out[n++] = c;
        }
    }
    return n;
}

static inline void prov_clear(Provenance *p) {
    memset(p, 0, sizeof(*p));
    p->z_rhs_ram = 0xFFFFu;
    p->c_rhs_ram = 0xFFFFu;
}

static inline bool prov_is_empty(const Provenance *p) {
    if (p->reg_src[0].kind != RSRC_NONE ||
        p->reg_src[1].kind != RSRC_NONE ||
        p->reg_src[2].kind != RSRC_NONE) return false;
    if (p->reg_set_valid[0] || p->reg_set_valid[1] || p->reg_set_valid[2]) return false;
    if (p->zp_set_valid != 0u) return false;
    if (p->z_kind != ZP_NONE || p->n_kind != NP_NONE ||
        p->c_kind != CP_NONE || p->v_kind != VP_NONE) return false;
    return true;
}

static inline Ab *reg_ptr(AbsState *st, int r) {
    if (r == 0) return &st->a;
    if (r == 1) return &st->x;
    return &st->y;
}

static inline void prov_on_write_ram(Provenance *p, uint16_t addr) {
    addr &= 0x7FFu;
    if (addr < 16u) p->zp_set_valid &= (uint16_t)~(1u << addr);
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
    p->zp_set_valid = 0u;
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
    p->reg_set_valid[r] = 0u;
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
        case SC_WEAK_WRITE_2000:        return "weak_write_2000";
        case SC_PRE_DISABLE_CYCLE_LIMIT:return "pre_disable_cycle_limit";
        case SC_POST_RTI_LIMIT:         return "post_rti_limit";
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
static bool try_lossless_one_byte_merge(AbsState *dst, const AbsState *a, const AbsState *b,
                                        const StepJoinKey *jk) {
    if (a->is_top || b->is_top || a->pc != b->pc || a->strobe != b->strobe) return false;
    int diff_kind = -1; /* 0..6 = regs/shifts, >= 8 = ram addr + 8 */
    Ab da = ab_top(), db = ab_top();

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
        uint64_t dv  = a->ram_val.w[w]  ^ b->ram_val.w[w];
        uint64_t dm  = a->ram_mask.w[w] ^ b->ram_mask.w[w];
        uint64_t dlo = a->ram_lo.w[w]   ^ b->ram_lo.w[w];
        uint64_t dhi = a->ram_hi.w[w]   ^ b->ram_hi.w[w];
        uint64_t d = dv | dm | dlo | dhi;
        if (d != 0ull) {
            for (int byte = 0; byte < 8; byte++) {
                if ((d >> (byte * 8)) & 0xFFu) {
                    if (diff_kind != -1) return false;
                    uint32_t addr = w * 8u + (uint32_t)byte;
                    if (jk) {
                        for (uint32_t ki = 0; ki < jk->len; ki++) {
                            if (jk->addr[ki] == addr) return false;
                        }
                    }
                    diff_kind = (int)(addr + 8u);
                    da = state_ram_get(a, (uint16_t)addr);
                    db = state_ram_get(b, (uint16_t)addr);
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
        state_ram_set(dst, (uint16_t)addr, joined);
    }
    return true;
}

/* Insert an exit state into `res` with subsumption & optional lossless 1-byte merging. */
static bool step_result_add_exit(StepResult *res, const AbsState *st_in, const KeepMask *keep,
                                 bool merge_one_byte, const StepJoinKey *jk) {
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
                if (try_lossless_one_byte_merge(&combined, &res->exits[i], &cand, jk)) {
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

/* Step execution context (worklist + seen states at backward branches).
 * Every entry stored in `seen` or `back_ring` represents the full unrefined `st`
 * with EMPTY provenance (provenance is cleared on insertion so pruning is sound). */
typedef struct {
    uint16_t pc;
    uint8_t  sc_bits;
    uint8_t  post_rti_instrs;
    uint32_t pre_disable_cycles;
    int32_t  next; /* next index in bucket chain, -1 if end */
    AbsState st;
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
    bool              step_had_multi_strobe;
    bool              any_seen_prune;
    uint8_t           written_this_step[RAM_SIZE];

    ExecPath         *work;
    uint16_t         *work_pc;
    uint16_t         *work_s;
    uint16_t         *work_ld;
    uint32_t          work_len;
    uint32_t          work_cap;
    uint64_t          work_pc_bits[1024]; /* bitset of PCs currently queued in work */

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
    free(ctx->work_pc);
    free(ctx->work_s);
    free(ctx->work_ld);
    free(ctx->seen);
    free(ctx->back_ring);
}

static inline uint8_t sc_pack(const SideCond *sc) {
    return (uint8_t)((sc->disabled ? 1u : 0u) |
                     (sc->read_2002 ? 2u : 0u) |
                     (sc->enabled ? 4u : 0u) |
                     (sc->nmi_inhibit ? 8u : 0u) |
                     (sc->post_rti ? 16u : 0u));
}

static inline bool is_idle_loop_pc(const NromRom *rom, uint16_t pc) {
    if (pc < 0x8000u || pc > 0xFFFDu) return false;
    return rom_read8(rom, pc) == 0x4Cu && rom_read16(rom, (uint16_t)(pc + 1u)) == pc;
}

/* Pure 6502 ISA straight-line liveness at `pc`: returns bitmask of registers/flags
 * that may be read before being unconditionally overwritten.
 * Bits: MASK_C(0x01), MASK_Z(0x02), LIVE_A(0x04), LIVE_X(0x08), LIVE_Y(0x10),
 *       MASK_V(0x40), MASK_N(0x80). Conservative on branches/returns/indirects. */
#define LIVE_A 0x04u
#define LIVE_X 0x08u
#define LIVE_Y 0x10u
#define LIVE_ALL (MASK_C | MASK_Z | LIVE_A | LIVE_X | LIVE_Y | MASK_V | MASK_N)

static uint8_t pc_live_mask(const NromRom *rom, uint16_t pc) {
    uint8_t live = 0u;
    uint8_t killed = 0u;
    for (int step = 0; step < 12; step++) {
        if (pc < 0x8000u || pc > 0xFFFDu) {
            live |= (uint8_t)(LIVE_ALL & ~killed);
            break;
        }
        uint8_t op = rom_read8(rom, pc);
        DecodedOp d = DECODE_TABLE[op];
        if (d.op == OP_ILL) {
            live |= (uint8_t)(LIVE_ALL & ~killed);
            break;
        }
        uint8_t rd = 0u;
        uint8_t wr = 0u;
        if (d.mode == AM_ZPX || d.mode == AM_ABX || d.mode == AM_IZX) rd |= LIVE_X;
        if (d.mode == AM_ZPY || d.mode == AM_ABY || d.mode == AM_IZY) rd |= LIVE_Y;
        switch (d.op) {
            case OP_LDA: wr = LIVE_A | MASK_N | MASK_Z; break;
            case OP_LDX: wr = LIVE_X | MASK_N | MASK_Z; break;
            case OP_LDY: wr = LIVE_Y | MASK_N | MASK_Z; break;
            case OP_STA: rd |= LIVE_A; break;
            case OP_STX: rd |= LIVE_X; break;
            case OP_STY: rd |= LIVE_Y; break;
            case OP_TAX: rd |= LIVE_A; wr = LIVE_X | MASK_N | MASK_Z; break;
            case OP_TAY: rd |= LIVE_A; wr = LIVE_Y | MASK_N | MASK_Z; break;
            case OP_TXA: rd |= LIVE_X; wr = LIVE_A | MASK_N | MASK_Z; break;
            case OP_TYA: rd |= LIVE_Y; wr = LIVE_A | MASK_N | MASK_Z; break;
            case OP_TSX: wr = LIVE_X | MASK_N | MASK_Z; break;
            case OP_TXS: rd |= LIVE_X; break;
            case OP_PHA: rd |= LIVE_A; break;
            case OP_PLA: wr = LIVE_A | MASK_N | MASK_Z; break;
            case OP_PHP: rd |= MASK_N | MASK_V | MASK_Z | MASK_C; break;
            case OP_PLP: wr = MASK_N | MASK_V | MASK_Z | MASK_C; break;
            case OP_CLC: case OP_SEC: wr = MASK_C; break;
            case OP_CLV: wr = MASK_V; break;
            case OP_CLD: case OP_SED: case OP_CLI: case OP_SEI: case OP_NOP: break;
            case OP_AND: case OP_ORA: case OP_EOR:
                rd |= LIVE_A; wr = LIVE_A | MASK_N | MASK_Z; break;
            case OP_ADC: case OP_SBC:
                rd |= LIVE_A | MASK_C; wr = LIVE_A | MASK_N | MASK_V | MASK_Z | MASK_C; break;
            case OP_CMP: rd |= LIVE_A; wr = MASK_N | MASK_Z | MASK_C; break;
            case OP_CPX: rd |= LIVE_X; wr = MASK_N | MASK_Z | MASK_C; break;
            case OP_CPY: rd |= LIVE_Y; wr = MASK_N | MASK_Z | MASK_C; break;
            case OP_BIT: rd |= LIVE_A; wr = MASK_N | MASK_V | MASK_Z; break;
            case OP_INC: case OP_DEC: wr = MASK_N | MASK_Z; break;
            case OP_INX: case OP_DEX: rd |= LIVE_X; wr = LIVE_X | MASK_N | MASK_Z; break;
            case OP_INY: case OP_DEY: rd |= LIVE_Y; wr = LIVE_Y | MASK_N | MASK_Z; break;
            case OP_ASL: case OP_LSR:
                if (d.mode == AM_ACC) { rd |= LIVE_A; wr = LIVE_A; }
                wr |= MASK_N | MASK_Z | MASK_C;
                break;
            case OP_ROL: case OP_ROR:
                rd |= MASK_C;
                if (d.mode == AM_ACC) { rd |= LIVE_A; wr = LIVE_A; }
                wr |= MASK_N | MASK_Z | MASK_C;
                break;
            case OP_JMP:
                if (d.mode == AM_JMP_ABS) {
                    live |= (uint8_t)(rd & ~killed);
                    pc = rom_read16(rom, (uint16_t)(pc + 1u));
                    continue;
                }
                live |= (uint8_t)(LIVE_ALL & ~killed);
                return live;
            case OP_JSR:
                live |= (uint8_t)(rd & ~killed);
                pc = rom_read16(rom, (uint16_t)(pc + 1u));
                continue;
            case OP_BPL: case OP_BMI:
                rd |= MASK_N;
                live |= (uint8_t)(rd & ~killed);
                live |= (uint8_t)(LIVE_ALL & ~killed);
                return live;
            case OP_BVC: case OP_BVS:
                rd |= MASK_V;
                live |= (uint8_t)(rd & ~killed);
                live |= (uint8_t)(LIVE_ALL & ~killed);
                return live;
            case OP_BCC: case OP_BCS:
                rd |= MASK_C;
                live |= (uint8_t)(rd & ~killed);
                live |= (uint8_t)(LIVE_ALL & ~killed);
                return live;
            case OP_BNE: case OP_BEQ:
                rd |= MASK_Z;
                live |= (uint8_t)(rd & ~killed);
                live |= (uint8_t)(LIVE_ALL & ~killed);
                return live;
            default:
                live |= (uint8_t)(LIVE_ALL & ~killed);
                return live;
        }
        live |= (uint8_t)(rd & ~killed);
        killed |= wr;
        if (killed == LIVE_ALL) break;
        uint16_t ilen = 1u;
        if (d.mode == AM_IMM || d.mode == AM_ZP || d.mode == AM_ZPX || d.mode == AM_ZPY ||
            d.mode == AM_IZX || d.mode == AM_IZY || d.mode == AM_REL) ilen = 2u;
        else if (d.mode == AM_ABS || d.mode == AM_ABX || d.mode == AM_ABY ||
                 d.mode == AM_JMP_ABS || d.mode == AM_JMP_IND || d.mode == AM_JSR) ilen = 3u;
        pc = (uint16_t)(pc + ilen);
    }
    live |= (uint8_t)(LIVE_ALL & ~killed);
    return live;
}

static bool flags_eq_masked(Ab pa, Ab pb, uint8_t keep_bits) {
    uint8_t ma = (uint8_t)(pa.mask & keep_bits);
    uint8_t mb = (uint8_t)(pb.mask & keep_bits);
    if (ma != mb) return false;
    return (uint8_t)(pa.val & ma) == (uint8_t)(pb.val & mb);
}

/* join_mode: 0 = strict (lossless ISA liveness at pc), 1 = RTS relaxed (relax A,Y,ZP0..8;
 * keep live X and live P), 2 = loop back-edge (keep live X,Y,ZP0..8; relax A,P),
 * 3 = heavy loop back-edge (keep live X,Y; relax A,P,ZP0..8). */
static bool exec_path_can_join(const StepCtx *ctx, const ExecPath *a, const ExecPath *b, int join_mode) {
    if (a->st.pc != b->st.pc) return false;
    if (!ab_is_known(a->st.s) || !ab_is_known(b->st.s) || a->st.s.val != b->st.s.val) return false;
    uint8_t live = pc_live_mask(ctx->rom, a->st.pc);

    if ((live & LIVE_X) && !ab_eq(a->st.x, b->st.x)) return false;
    if (join_mode != 2 && join_mode != 3) {
        uint8_t p_keep = (uint8_t)((live & (MASK_N | MASK_V | MASK_Z | MASK_C)) | MASK_I | MASK_D);
        if (!flags_eq_masked(a->st.p, b->st.p, p_keep)) return false;
    }
    if (join_mode == 0) {
        if ((live & LIVE_A) && !ab_eq(a->st.a, b->st.a)) return false;
        if ((live & LIVE_Y) && !ab_eq(a->st.y, b->st.y)) return false;
    } else if (join_mode == 2 || join_mode == 3) {
        if ((live & LIVE_Y) && !ab_eq(a->st.y, b->st.y)) return false;
    }
    if (sc_pack(&a->sc) != sc_pack(&b->sc) ||
        a->sc.entry_s != b->sc.entry_s || a->sc.idle_pc != b->sc.idle_pc) return false;
    /* Keep pushed return addresses on the live stack identical so RTS / RTI never widen PC.
     * Saved data bytes (PHA / PHP) are joined across paths instead of preventing joins. */
    uint32_t sp = a->st.s.val;
    for (uint32_t k = sp + 1u; k <= 0xFFu; k++) {
        uint64_t ba = (a->ret_stack_mask[k >> 6] >> (k & 63u)) & 1ull;
        uint64_t bb = (b->ret_stack_mask[k >> 6] >> (k & 63u)) & 1ull;
        if (ba != bb) return false;
        if (ba) {
            uint16_t addr = (uint16_t)(0x0100u | k);
            if (!ab_eq(state_ram_get(&a->st, addr), state_ram_get(&b->st, addr))) return false;
        }
    }
    if (join_mode == 0 || join_mode == 2) {
        /* Keep low zero-page indirect pointer / scratch slots ($0000..$0008) identical. */
        for (uint16_t zp = 0u; zp <= 8u; zp++) {
            if (!ab_eq(state_ram_get(&a->st, zp), state_ram_get(&b->st, zp))) return false;
        }
    }
    /* Keep join_key RAM bytes separated so mode/exit/overflow-index bytes do not merge mid-step.
     * Exact full-byte keys stay separated by concrete value; non-exact intervals of the same
     * full-byte key are allowed to join to avoid O(N^2) interval proliferation mid-step. */
    const StepJoinKey *jk = &ctx->cfg->join_key;
    for (uint32_t i = 0; i < jk->len; i++) {
        uint16_t addr = jk->addr[i];
        uint8_t km = jk->mask[i];
        uint8_t ma = (uint8_t)(a->st.ram_mask.b[addr] & km);
        uint8_t mb = (uint8_t)(b->st.ram_mask.b[addr] & km);
        if (km == 0xFFu) {
            bool ea = (ma == 0xFFu);
            bool eb = (mb == 0xFFu);
            if (ea != eb) return false;
            if (ea && a->st.ram_val.b[addr] != b->st.ram_val.b[addr]) return false;
        } else {
            if (ma != mb) return false;
            if ((uint8_t)(a->st.ram_val.b[addr] & ma) != (uint8_t)(b->st.ram_val.b[addr] & mb)) return false;
        }
    }
    return true;
}

static void exec_path_join_into(ExecPath *dst, const ExecPath *src) {
    AbsState tmp;
    state_join(&tmp, &dst->st, &src->st);
    dst->st = tmp;
    audit_ppu_join(&dst->audit_ppu, &dst->audit_ppu, &src->audit_ppu);
    if (src->sc.pre_disable_instrs > dst->sc.pre_disable_instrs)
        dst->sc.pre_disable_instrs = src->sc.pre_disable_instrs;
    if (src->sc.pre_disable_cycles > dst->sc.pre_disable_cycles)
        dst->sc.pre_disable_cycles = src->sc.pre_disable_cycles;
    if (src->sc.total_cycles > dst->sc.total_cycles)
        dst->sc.total_cycles = src->sc.total_cycles;
    if (src->sc.strobe_count > dst->sc.strobe_count)
        dst->sc.strobe_count = src->sc.strobe_count;
    if (src->sc.post_rti_instrs > dst->sc.post_rti_instrs)
        dst->sc.post_rti_instrs = src->sc.post_rti_instrs;
    uint64_t rset[3][4];
    uint8_t  rval[3];
    for (int r = 0; r < 3; r++) {
        if (dst->prov.reg_set_valid[r] && src->prov.reg_set_valid[r]) {
            rval[r] = 1u;
            for (int w = 0; w < 4; w++) {
                rset[r][w] = dst->prov.reg_set[r][w] | src->prov.reg_set[r][w];
            }
        } else {
            rval[r] = 0u;
        }
    }
    uint16_t zval = (uint16_t)(dst->prov.zp_set_valid & src->prov.zp_set_valid);
    uint64_t zset[16][4];
    for (int z = 0; z < 16; z++) {
        if ((zval >> z) & 1u) {
            for (int w = 0; w < 4; w++) {
                zset[z][w] = dst->prov.zp_set[z][w] | src->prov.zp_set[z][w];
            }
        }
    }
    prov_clear(&dst->prov);
    for (int r = 0; r < 3; r++) {
        if (rval[r]) {
            dst->prov.reg_set_valid[r] = 1u;
            for (int w = 0; w < 4; w++) dst->prov.reg_set[r][w] = rset[r][w];
        }
    }
    dst->prov.zp_set_valid = zval;
    for (int z = 0; z < 16; z++) {
        if ((zval >> z) & 1u) {
            for (int w = 0; w < 4; w++) dst->prov.zp_set[z][w] = zset[z][w];
        }
    }
    if (src->instrs > dst->instrs) dst->instrs = src->instrs;
    if (src->forks_on_path > dst->forks_on_path) dst->forks_on_path = src->forks_on_path;
    if (src->loop_depth > dst->loop_depth) dst->loop_depth = src->loop_depth;
}

static bool step_join_key_has(const StepJoinKey *jk, uint16_t addr) {
    for (uint32_t i = 0; i < jk->len; i++) {
        if (jk->addr[i] == addr) return true;
    }
    return false;
}

static bool ctx_try_join_work(StepCtx *ctx, const ExecPath *ep, int join_mode) {
    uint16_t pc = ep->st.pc;
    if (((ctx->work_pc_bits[pc >> 6] >> (pc & 63u)) & 1ull) == 0ull) return false;
    uint16_t es = ab_is_known(ep->st.s) ? (uint16_t)ep->st.s.val : 256u;
    if (es >= 256u) return false;
    for (uint32_t i = 0; i < ctx->work_len; i++) {
        if (ctx->work_pc[i] == pc && ctx->work_s[i] == es &&
            exec_path_can_join(ctx, &ctx->work[i], ep, 0)) {
            exec_path_join_into(&ctx->work[i], ep);
            ctx->work_ld[i] = ctx->work[i].loop_depth;
            return true;
        }
    }
    if (join_mode == 3) {
        for (uint32_t i = 0; i < ctx->work_len; i++) {
            if (ctx->work_pc[i] == pc && ctx->work_s[i] == es &&
                exec_path_can_join(ctx, &ctx->work[i], ep, 2)) {
                exec_path_join_into(&ctx->work[i], ep);
                ctx->work_ld[i] = ctx->work[i].loop_depth;
                return true;
            }
        }
    }
    if (join_mode != 0) {
        for (uint32_t i = 0; i < ctx->work_len; i++) {
            if (ctx->work_pc[i] == pc && ctx->work_s[i] == es &&
                exec_path_can_join(ctx, &ctx->work[i], ep, join_mode)) {
                exec_path_join_into(&ctx->work[i], ep);
                ctx->work_ld[i] = ctx->work[i].loop_depth;
                return true;
            }
        }
    }
    return false;
}

static bool ctx_push_work_ex(StepCtx *ctx, const ExecPath *ep, int join_mode) {
    if (ctx->cfg->intra_join && ctx_try_join_work(ctx, ep, join_mode)) {
        return true;
    }
    if (ctx->work_len >= ctx->cfg->max_paths) {
        return false;
    }
    if (ctx->work_len >= ctx->work_cap) {
        uint32_t ncap = ctx->work_cap ? ctx->work_cap * 2u : 64u;
        if (ncap > ctx->cfg->max_paths) ncap = ctx->cfg->max_paths;
        ExecPath *p = (ExecPath *)realloc(ctx->work, (size_t)ncap * sizeof(ExecPath));
        uint16_t *pp = (uint16_t *)realloc(ctx->work_pc, (size_t)ncap * sizeof(uint16_t));
        uint16_t *ps = (uint16_t *)realloc(ctx->work_s, (size_t)ncap * sizeof(uint16_t));
        uint16_t *pl = (uint16_t *)realloc(ctx->work_ld, (size_t)ncap * sizeof(uint16_t));
        if (!p || !pp || !ps || !pl) {
            if (p) ctx->work = p;
            if (pp) ctx->work_pc = pp;
            if (ps) ctx->work_s = ps;
            if (pl) ctx->work_ld = pl;
            return false;
        }
        ctx->work = p;
        ctx->work_pc = pp;
        ctx->work_s = ps;
        ctx->work_ld = pl;
        ctx->work_cap = ncap;
    }
    uint32_t idx = ctx->work_len++;
    ctx->work[idx] = *ep;
    uint16_t pc = ep->st.pc;
    ctx->work_pc[idx] = pc;
    ctx->work_s[idx] = ab_is_known(ep->st.s) ? (uint16_t)ep->st.s.val : 256u;
    ctx->work_ld[idx] = ep->loop_depth;
    ctx->work_pc_bits[pc >> 6] |= (1ull << (pc & 63u));
    return true;
}

static bool ctx_push_work(StepCtx *ctx, const ExecPath *ep) {
    return ctx_push_work_ex(ctx, ep, 0);
}

static ExecPath ctx_pop_work(StepCtx *ctx) {
    uint32_t best = ctx->work_len - 1u;
    if (ctx->cfg->intra_join && ctx->work_len > 1u) {
        /* Priority: deepest call frame (smallest S), then smallest loop_depth, then smallest PC. */
        uint16_t best_s = ctx->work_s[0];
        uint16_t best_ld = ctx->work_ld[0];
        uint16_t best_pc = ctx->work_pc[0];
        best = 0u;
        for (uint32_t i = 1; i < ctx->work_len; i++) {
            uint16_t cs = ctx->work_s[i];
            uint16_t cld = ctx->work_ld[i];
            uint16_t cpc = ctx->work_pc[i];
            if (cs < best_s || (cs == best_s && (cld < best_ld || (cld == best_ld && cpc < best_pc)))) {
                best = i;
                best_s = cs;
                best_ld = cld;
                best_pc = cpc;
            }
        }
    }
    ExecPath ep = ctx->work[best];
    uint32_t last = --ctx->work_len;
    if (best != last) {
        ctx->work[best] = ctx->work[last];
        ctx->work_pc[best] = ctx->work_pc[last];
        ctx->work_s[best] = ctx->work_s[last];
        ctx->work_ld[best] = ctx->work_ld[last];
    }
    /* Update work_pc_bits for ep.st.pc if no other queued entry shares it. */
    if (ctx->cfg->intra_join) {
        uint16_t pc = ep.st.pc;
        bool still = false;
        for (uint32_t i = 0; i < ctx->work_len; i++) {
            if (ctx->work_pc[i] == pc) { still = true; break; }
        }
        if (!still) ctx->work_pc_bits[pc >> 6] &= ~(1ull << (pc & 63u));
    }
    return ep;
}

/* Returns true if (pc, sc, st) is already covered by a previously seen unrefined state.
 * Soundness (Finding 1): every entry inserted into `seen`/`back_ring` clears `ep->prov`
 * before `ep` continues, so the recorded entry explores the full unrefined `st`.
 * On forward edges, non-empty provenance paths are not inserted (preserving precision on
 * chained branches), while backward edges always clear `ep->prov` and record so loops
 * terminate. Pre-disable NMI paths are never pruned so Finding 5b catches pre-disable loops. */
static bool ctx_check_or_add_seen(StepCtx *ctx, ExecPath *ep, bool is_back_edge) {
    if (!ctx->is_reset_mode && !ep->sc.disabled) return false;
    if (ep->sc.post_rti) return false;
    uint16_t pc = ep->st.pc;
    uint8_t scb = sc_pack(&ep->sc);
    if (is_back_edge && ctx->back_ring) {
        for (uint32_t i = 0; i < ctx->back_ring_len; i++) {
            const SeenEntry *be = &ctx->back_ring[i];
            if (be->pc == pc && be->sc_bits == scb &&
                ep->sc.pre_disable_cycles <= be->pre_disable_cycles &&
                ep->sc.post_rti_instrs <= be->post_rti_instrs &&
                state_subset(&ep->st, &be->st)) {
                if (ctx->cfg->audit && !prov_is_empty(&ep->prov)) {
                    ctx->cfg->audit->pruned_with_relation++;
                }
                ctx->any_seen_prune = true;
                return true;
            }
        }
    }
    uint32_t b = (uint32_t)((pc ^ (pc >> 8) ^ ((uint16_t)scb << 4)) & (SEEN_BUCKETS - 1u));
    int scanned = 0;
    for (int32_t idx = ctx->seen_head[b]; idx >= 0 && scanned < 64; idx = ctx->seen[idx].next, scanned++) {
        const SeenEntry *se = &ctx->seen[idx];
        if (se->pc == pc && se->sc_bits == scb &&
            ep->sc.pre_disable_cycles <= se->pre_disable_cycles &&
            ep->sc.post_rti_instrs <= se->post_rti_instrs &&
            state_subset(&ep->st, &se->st)) {
            if (ctx->cfg->audit && !prov_is_empty(&ep->prov)) {
                ctx->cfg->audit->pruned_with_relation++;
            }
            ctx->any_seen_prune = true;
            return true;
        }
    }
    bool has_rel = !prov_is_empty(&ep->prov);
    if (!is_back_edge && has_rel) {
        return false;
    }
    if (has_rel) {
        if (ctx->cfg->audit) ctx->cfg->audit->inserted_with_relation++;
        prov_clear(&ep->prov);
    }
    /* Standard interval widening on repeating intra-step loop back-edges (Cousot & Cousot):
     * if the same (pc, sc, S) back-edge has been visited >= 12 times without subsuming,
     * join all previous visits at that loop head and widen ONLY registers/RAM whose
     * interval strictly exceeds the union of all prior visits. Stable toggling flags
     * (already inside the prior union) keep all their known bits intact! */
    if (is_back_edge && !ctx->is_reset_mode &&
        ep->sc.disabled && !ep->sc.post_rti && ab_is_known(ep->st.s)) {
        uint32_t same_head = 0u;
        const SeenEntry *prev_list[14];
        uint32_t sp = ep->st.s.val;
        for (int32_t idx = ctx->seen_head[b]; idx >= 0 && same_head < 14u; idx = ctx->seen[idx].next) {
            const SeenEntry *se = &ctx->seen[idx];
            if (se->pc != pc || se->sc_bits != scb || !ab_eq(se->st.s, ep->st.s)) continue;
            /* Never merge/widen across distinct call-stack return addresses! */
            bool stack_same = true;
            for (uint32_t k = sp + 1u; k <= 0xFFu; k++) {
                if ((ep->ret_stack_mask[k >> 6] >> (k & 63u)) & 1ull) {
                    uint16_t sa = (uint16_t)(0x0100u | k);
                    if (!ab_eq(state_ram_get(&se->st, sa), state_ram_get(&ep->st, sa))) {
                        stack_same = false;
                        break;
                    }
                }
            }
            if (stack_same) prev_list[same_head++] = se;
        }
        if (same_head >= 12u) {
            AbsState hull = prev_list[0]->st;
            for (uint32_t k = 1u; k < same_head; k++) {
                AbsState tmp;
                state_join(&tmp, &hull, &prev_list[k]->st);
                hull = tmp;
            }
            AbsState *nv = &ep->st;
            #define WIDEN_AB_FIELD(OLD_A, NEW_A) do { \
                Ab _j = ab_join((OLD_A), (NEW_A)); \
                if (!ab_is_known(OLD_A) && !ab_eq(_j, (OLD_A))) { \
                    uint8_t _nl = (_j.lo < (OLD_A).lo) ? 0u : _j.lo; \
                    uint8_t _nh = (_j.hi > (OLD_A).hi) ? 255u : _j.hi; \
                    (NEW_A) = (_nl == _j.lo && _nh == _j.hi) ? _j : ab_from_interval(_nl, _nh); \
                } else { \
                    (NEW_A) = _j; \
                } \
            } while (0)
            WIDEN_AB_FIELD(hull.a, nv->a);
            WIDEN_AB_FIELD(hull.x, nv->x);
            WIDEN_AB_FIELD(hull.y, nv->y);
            nv->p = ab_join(hull.p, nv->p);
            nv->shift[0] = ab_join(hull.shift[0], nv->shift[0]);
            nv->shift[1] = ab_join(hull.shift[1], nv->shift[1]);
            nv->strobe |= hull.strobe;
            for (uint32_t ri = 0; ri < RAM_SIZE; ri++) {
                Ab oa = state_ram_get(&hull, (uint16_t)ri);
                Ab na = state_ram_get(nv, (uint16_t)ri);
                if (!ab_eq(oa, na)) {
                    WIDEN_AB_FIELD(oa, na);
                    state_ram_set(nv, (uint16_t)ri, na);
                }
            }
            #undef WIDEN_AB_FIELD
            prov_clear(&ep->prov);
            ctx->any_seen_prune = true;
            /* Re-check subsumption against seen entries after widening! */
            for (int32_t idx = ctx->seen_head[b], sc2 = 0; idx >= 0 && sc2 < 64; idx = ctx->seen[idx].next, sc2++) {
                const SeenEntry *se = &ctx->seen[idx];
                if (se->pc == pc && se->sc_bits == scb &&
                    ep->sc.pre_disable_cycles <= se->pre_disable_cycles &&
                    ep->sc.post_rti_instrs <= se->post_rti_instrs &&
                    state_subset(&ep->st, &se->st)) {
                    return true;
                }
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
            be->post_rti_instrs = ep->sc.post_rti_instrs;
            be->pre_disable_cycles = ep->sc.pre_disable_cycles;
            be->next = -1;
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
        e->post_rti_instrs = ep->sc.post_rti_instrs;
        e->pre_disable_cycles = ep->sc.pre_disable_cycles;
        e->next = ctx->seen_head[b];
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

/* Concrete single-address read (updates ports, $2002 side cond, RBW tracking).
 * In L (crates/lift/specs/Machine.antt MemAgrees), every read of $2000..$3FFF
 * returns an unconstrained oracle byte (ab_top()). */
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
            if (definite && ep->sc.disabled && !ep->sc.enabled) {
                ep->sc.read_2002 = 1u;
            }
            if (ctx->cfg->audit) {
                if (definite) ep->audit_ppu.w = AF_0;
                else ep->audit_ppu.w |= AF_0;
            }
            return ab_top();
        }
        if (reg == 7u && ctx->cfg->audit) {
            ctx->cfg->audit->ppudata_2007_reads++;
            if (definite && ep->audit_ppu.render_on == AF_0 && ep->audit_ppu.v_known &&
                ep->audit_ppu.inc32 != AF_UNK) {
                uint16_t v = (uint16_t)(ep->audit_ppu.v & 0x3FFFu);
                if (v < 0x2000u && ctx->rom->has_chr_rom) {
                    ctx->cfg->audit->ppudata_2007_from_image++;
                }
                uint16_t step = (ep->audit_ppu.inc32 == AF_1) ? 32u : 1u;
                ep->audit_ppu.v = (uint16_t)((ep->audit_ppu.v + step) & 0x3FFFu);
            } else {
                ep->audit_ppu.v_known = 0u;
            }
        }
        return ab_top();
    }
    if (addr == 0x4016u || addr == 0x4017u) {
        int port = (addr == 0x4017u) ? 1 : 0;
        uint8_t bit0 = AF_EMPTY;
        Ab cur_shift = ep->st.shift[port];
        uint8_t dummy_c = 0u;
        Ab new_shift_if_0 = ab_ror(cur_shift, AF_1, &dummy_c);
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
        Ab ret = ab_from_kb(0x00u, 0x1Eu); /* bits 1..4 known 0, bits 5..7 unknown */
        ret = ab_set_bit(ret, 0, bit0);
        return ret;
    }
    if (addr >= 0x8000u) {
        return ab_const(rom_read8(ctx->rom, addr));
    }
    return ab_top();
}

/* Concrete single-address write (returns false if side-condition/safety violation). */
static bool mem_write_concrete(
    StepCtx *ctx, ExecPath *ep, uint16_t addr, Ab val,
    bool definite, bool is_last_write, uint16_t cur_pc, uint8_t opcode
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
            if (ctx->cfg->audit) {
                uint8_t inc_bit = af_from_bit(val, 2);
                if (definite) ep->audit_ppu.inc32 = inc_bit;
                else ep->audit_ppu.inc32 |= inc_bit;
                if (ep->audit_ppu.t_hi_known && ab_is_known(val)) {
                    ep->audit_ppu.t_hi = (uint8_t)((ep->audit_ppu.t_hi & 0xF3u) | ((val.val & 0x03u) << 2));
                } else {
                    ep->audit_ppu.t_hi_known = 0u;
                }
            }
            /* Finding 6d: a non-definite write that only may hit $2000 cannot be trusted
             * to disable or re-enable NMI on every concrete path. */
            if (!definite) {
                if (ctx->cfg->audit) ctx->cfg->audit->weak_write_2000++;
                if (ctx->cfg->strict_side_cond || ctx->is_reset_mode) {
                    ctx_unsafe(ctx, UNSAFE_SIDE_COND, SC_WEAK_WRITE_2000,
                               cur_pc, opcode, val.val, val.mask, 0xFFFFu);
                    return false;
                }
                return true;
            }
            uint8_t bit7 = af_from_bit(val, 7);
            if (ctx->is_reset_mode) {
                if (bit7 == AF_1) {
                    if (!ep->sc.enabled && is_last_write) {
                        ep->sc.nmi_inhibit = 1u;
                    }
                    ep->sc.enabled = 1u;
                } else if (bit7 == AF_0) {
                    ep->sc.enabled = 0u;
                    ep->sc.nmi_inhibit = 0u;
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
            if (ep->sc.post_rti) {
                ctx_unsafe(ctx, UNSAFE_SIDE_COND, SC_DISABLE_AFTER_ENABLE,
                           cur_pc, opcode, val.val, val.mask, 0xFFFFu);
                return false;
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
                ep->sc.disabled = 1u;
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
                if (!is_last_write) {
                    /* Machine.antt last_enables_nmi is false if $2000 was written earlier
                     * in the same instruction (e.g. RMW), so 1-instr inhibit does not hold. */
                    ctx_unsafe(ctx, UNSAFE_SIDE_COND, SC_INSTR_AFTER_ENABLE,
                               cur_pc, opcode, val.val, val.mask, 0xFFFFu);
                    return false;
                }
                ep->sc.enabled = 1u;
                ep->sc.nmi_inhibit = 1u;
            }
        } else if (ctx->cfg->audit) {
            if (reg == 1u) {
                uint8_t r_on;
                if ((ab_may1(val) & 0x18u) == 0u) r_on = AF_0;
                else if ((ab_must1(val) & 0x18u) != 0u) r_on = AF_1;
                else r_on = AF_UNK;
                if (definite) ep->audit_ppu.render_on = r_on;
                else ep->audit_ppu.render_on |= r_on;
                if (ep->audit_ppu.render_on != AF_0) ep->audit_ppu.v_known = 0u;
            } else if (reg == 5u) {
                if (definite && ep->audit_ppu.w != AF_UNK)
                    ep->audit_ppu.w = (ep->audit_ppu.w == AF_0) ? AF_1 : AF_0;
                else ep->audit_ppu.w = AF_UNK;
                ep->audit_ppu.t_hi_known = 0u;
            } else if (reg == 6u) {
                if (definite && ep->audit_ppu.w == AF_0) {
                    if (ab_is_known(val)) {
                        ep->audit_ppu.t_hi = (uint8_t)(val.val & 0x3Fu);
                        ep->audit_ppu.t_hi_known = 1u;
                    } else ep->audit_ppu.t_hi_known = 0u;
                    ep->audit_ppu.w = AF_1;
                } else if (definite && ep->audit_ppu.w == AF_1) {
                    if (ep->audit_ppu.render_on == AF_0 && ep->audit_ppu.t_hi_known && ab_is_known(val)) {
                        ep->audit_ppu.v = (uint16_t)(((uint16_t)ep->audit_ppu.t_hi << 8) | val.val);
                        ep->audit_ppu.v_known = 1u;
                    } else ep->audit_ppu.v_known = 0u;
                    ep->audit_ppu.w = AF_0;
                } else {
                    ep->audit_ppu.w = AF_UNK;
                    ep->audit_ppu.t_hi_known = 0u;
                    ep->audit_ppu.v_known = 0u;
                }
            } else if (reg == 7u) {
                if (definite && ep->audit_ppu.render_on == AF_0 && ep->audit_ppu.v_known &&
                    ep->audit_ppu.inc32 != AF_UNK) {
                    uint16_t step = (ep->audit_ppu.inc32 == AF_1) ? 32u : 1u;
                    ep->audit_ppu.v = (uint16_t)((ep->audit_ppu.v + step) & 0x3FFFu);
                } else ep->audit_ppu.v_known = 0u;
            }
        }
        return true;
    }
    if (addr == 0x4014u) {
        /* OAM DMA adds 514 cycles to elapsed in Machine.antt (relevant to Finding 5a/5b). */
        if (!ctx->is_reset_mode) {
            uint32_t tc = ep->sc.total_cycles + 514u;
            ep->sc.total_cycles = (tc > LIFT_MIN_TICK_GAP) ? LIFT_MIN_TICK_GAP : tc;
        }
        if (!ctx->is_reset_mode && !ep->sc.disabled && !ep->sc.post_rti) {
            ep->sc.pre_disable_cycles += 514u;
            if (ctx->cfg->audit && ep->sc.pre_disable_cycles > ctx->cfg->audit->max_pre_disable_cycles) {
                ctx->cfg->audit->max_pre_disable_cycles = ep->sc.pre_disable_cycles;
            }
            if (ctx->cfg->strict_side_cond && ep->sc.pre_disable_cycles >= LIFT_MIN_TICK_GAP) {
                ctx_unsafe(ctx, UNSAFE_SIDE_COND, SC_PRE_DISABLE_CYCLE_LIMIT,
                           cur_pc, opcode, 0, 0, 0xFFFFu);
                return false;
            }
        }
        if (ctx->cfg->audit && (val.hi >= 0x20u && val.lo <= 0x3Fu)) {
            audit_ppu_unknown(&ep->audit_ppu);
        }
        return true;
    }
    if (addr == 0x4015u && ctx->cfg->strict_side_cond) {
        /* APU status register ($4015): bit 4 starts the DMC sample channel.
         * Once enabled, dmc_active makes controller reads inexact in L. */
        if ((ab_may1(val) & 0x10u) != 0u) {
            ctx_unsafe(ctx, UNSAFE_DMC_ENABLE, SC_OK,
                       cur_pc, opcode, val.val, val.mask, 0xFFFFu);
            return false;
        }
    }
    if (addr == 0x4016u) {
        uint8_t sbit = af_from_bit(val, 0);
        uint8_t old_strobe = ep->st.strobe;
        if ((sbit & AF_1) != 0u) {
            if (ep->sc.strobe_count < 0xFFFFu) ep->sc.strobe_count++;
            if (ep->sc.strobe_count > 1u) ctx->step_had_multi_strobe = true;
        }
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
#define ADDR_SET_MAX 1024u
typedef struct {
    uint16_t addrs[ADDR_SET_MAX];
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

    uint32_t eff_lim = (limit > ADDR_SET_MAX) ? ADDR_SET_MAX : limit;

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
            uint8_t vals[256];
            uint32_t cnt = ep->prov.reg_set_valid[ridx]
                         ? vset_enum_inter(ep->prov.reg_set[ridx], idx, vals)
                         : ab_enumerate(idx, vals);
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
            uint8_t vals[256];
            uint32_t cnt = ep->prov.reg_set_valid[ridx]
                         ? vset_enum_inter(ep->prov.reg_set[ridx], idx, vals)
                         : ab_enumerate(idx, vals);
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
            uint8_t lvs[256], hvs[256], yvs[256];
            uint32_t lc = (zp < 16u && ((ep->prov.zp_set_valid >> zp) & 1u))
                        ? vset_enum_inter(ep->prov.zp_set[zp], lo, lvs)
                        : ab_enumerate(lo, lvs);
            uint32_t hc = (zp1 < 16u && ((ep->prov.zp_set_valid >> zp1) & 1u))
                        ? vset_enum_inter(ep->prov.zp_set[zp1], hi, hvs)
                        : ab_enumerate(hi, hvs);
            uint32_t yc = ep->prov.reg_set_valid[2]
                        ? vset_enum_inter(ep->prov.reg_set[2], y, yvs)
                        : ab_enumerate(y, yvs);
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
            /* Deduplicate (lo + y) sums in 0..510 before combining with hi to avoid blowup. */
            uint64_t sum_bits[8] = {0};
            uint32_t n_sums = 0u;
            for (uint32_t lo_i = 0; lo_i < lc; lo_i++) {
                for (uint32_t yi = 0; yi < yc; yi++) {
                    uint32_t s = (uint32_t)lvs[lo_i] + (uint32_t)yvs[yi];
                    uint64_t bit = 1ull << (s & 63u);
                    if (!(sum_bits[s >> 6] & bit)) {
                        sum_bits[s >> 6] |= bit;
                        n_sums++;
                    }
                }
            }
            uint32_t est = n_sums * hc;
            out->raw_count = est;
            if (est > eff_lim) {
                out->overflow = true;
                return false;
            }
            uint32_t n = 0;
            for (uint32_t hi_i = 0; hi_i < hc; hi_i++) {
                uint16_t hbase = (uint16_t)((uint16_t)hvs[hi_i] << 8);
                for (uint32_t s = 0; s < 512u; s++) {
                    if ((sum_bits[s >> 6] >> (s & 63u)) & 1ull) {
                        uint16_t a = (uint16_t)(hbase + (uint16_t)s);
                        if (n >= eff_lim) { out->overflow = true; return false; }
                        out->addrs[n++] = a;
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

/*
 * NMOS 6502 indexed dummy read (crates/cpu/specs/Cycles.antt MAbx/MAby/MIzy):
 * on all stores, all RMWs, and page-crossing reads, the CPU performs a dummy read
 * at unfixed = (base & $FF00) | ((base + idx) & $FF). Fast-pathed to a no-op when
 * the unfixed high byte cannot lie in $20..$40 ($2000..$40FF).
 */
static void perform_indexed_dummy_read(
    StepCtx *ctx, ExecPath *ep, uint8_t mode, uint16_t op_addr, bool is_store_or_rmw
) {
    if (mode == AM_ABX || mode == AM_ABY) {
        uint16_t base = rom_read16(ctx->rom, (uint16_t)(op_addr + 1u));
        uint16_t hi = base & 0xFF00u;
        if (hi != 0x4000u && (hi < 0x2000u || hi >= 0x4000u)) return;
        int ridx = (mode == AM_ABX) ? 1 : 2;
        Ab idx = (mode == AM_ABX) ? ep->st.x : ep->st.y;
        uint8_t vals[256];
        uint32_t cnt = ep->prov.reg_set_valid[ridx]
                     ? vset_enum_inter(ep->prov.reg_set[ridx], idx, vals)
                     : ab_enumerate(idx, vals);
        uint16_t base_lo = base & 0xFFu;
        uint16_t addrs[256];
        uint32_t n_u = 0u;
        bool all_need = true;
        for (uint32_t i = 0; i < cnt; i++) {
            bool cross = (base_lo + (uint16_t)vals[i]) >= 0x100u;
            if (!is_store_or_rmw && !cross) {
                all_need = false;
                continue;
            }
            uint16_t u = (uint16_t)(hi | ((base_lo + (uint16_t)vals[i]) & 0xFFu));
            bool dup = false;
            for (uint32_t j = 0; j < n_u; j++) {
                if (addrs[j] == u) { dup = true; break; }
            }
            if (!dup) addrs[n_u++] = u;
        }
        if (n_u == 0u) return;
        bool def = (n_u == 1u && all_need);
        if (ctx->cfg->audit) ctx->cfg->audit->dummy_read_on_register++;
        for (uint32_t j = 0; j < n_u; j++) {
            (void)mem_read_concrete(ctx, ep, addrs[j], def);
        }
        return;
    }
    if (mode == AM_IZY) {
        uint8_t zp = rom_read8(ctx->rom, (uint16_t)(op_addr + 1u));
        uint8_t zp1 = (uint8_t)(zp + 1u);
        Ab hi_ab = state_ram_get(&ep->st, zp1);
        /* Fast exit if hi byte cannot be in $20..$40. */
        if (hi_ab.hi < 0x20u || hi_ab.lo > 0x40u) return;
        Ab lo_ab = state_ram_get(&ep->st, zp);
        Ab y_ab = ep->st.y;
        uint8_t hvs[256], lvs[256], yvs[256];
        uint32_t hc = (zp1 < 16u && ((ep->prov.zp_set_valid >> zp1) & 1u))
                    ? vset_enum_inter(ep->prov.zp_set[zp1], hi_ab, hvs)
                    : ab_enumerate(hi_ab, hvs);
        bool has_io_hi = false;
        bool has_40_hi = false;
        for (uint32_t i = 0; i < hc; i++) {
            if (hvs[i] == 0x40u) { has_io_hi = true; has_40_hi = true; }
            else if (hvs[i] >= 0x20u && hvs[i] < 0x40u) has_io_hi = true;
        }
        if (!has_io_hi) return;
        uint32_t lc = (zp < 16u && ((ep->prov.zp_set_valid >> zp) & 1u))
                    ? vset_enum_inter(ep->prov.zp_set[zp], lo_ab, lvs)
                    : ab_enumerate(lo_ab, lvs);
        uint32_t yc = ep->prov.reg_set_valid[2]
                    ? vset_enum_inter(ep->prov.reg_set[2], y_ab, yvs)
                    : ab_enumerate(y_ab, yvs);
        if (hc * lc * yc > ctx->cfg->read_limit) {
            if (has_40_hi) {
                ep->st.shift[0] = ab_top();
                ep->st.shift[1] = ab_top();
            }
            if (ctx->cfg->audit) ctx->cfg->audit->dummy_read_on_register++;
            return;
        }
        uint16_t addrs[256];
        uint32_t n_u = 0u;
        bool all_need = true;
        bool any_io = false;
        for (uint32_t hi_i = 0; hi_i < hc; hi_i++) {
            uint8_t hv = hvs[hi_i];
            for (uint32_t lo_i = 0; lo_i < lc; lo_i++) {
                for (uint32_t yi = 0; yi < yc; yi++) {
                    bool cross = ((uint16_t)lvs[lo_i] + (uint16_t)yvs[yi]) >= 0x100u;
                    if (!is_store_or_rmw && !cross) {
                        all_need = false;
                        continue;
                    }
                    uint16_t u = (uint16_t)(((uint16_t)hv << 8) |
                                            (((uint16_t)lvs[lo_i] + (uint16_t)yvs[yi]) & 0xFFu));
                    if (u >= 0x2000u && u < 0x8000u) any_io = true;
                    if (u == 0x4016u || u == 0x4017u || (u >= 0x2000u && u < 0x4000u)) {
                        bool dup = false;
                        for (uint32_t j = 0; j < n_u; j++) {
                            if (addrs[j] == u) { dup = true; break; }
                        }
                        if (!dup && n_u < 256u) addrs[n_u++] = u;
                    }
                }
            }
        }
        if (any_io && ctx->cfg->audit) ctx->cfg->audit->dummy_read_on_register++;
        if (n_u == 0u) return;
        bool def = (n_u == 1u && all_need && hc == 1u);
        for (uint32_t j = 0; j < n_u; j++) {
            (void)mem_read_concrete(ctx, ep, addrs[j], def);
        }
    }
}

/* Read operand value via resolved AddrSet, optionally also filling exact 256-bit value-set. */
static Ab read_operand_ex(
    StepCtx *ctx, ExecPath *ep, uint8_t mode, uint16_t op_addr, uint8_t opcode,
    uint16_t *out_ram_addr, uint64_t *out_vset, bool *out_vset_valid
) {
    *out_ram_addr = 0xFFFFu;
    if (out_vset_valid) *out_vset_valid = false;
    if (mode == AM_IMM) {
        Ab c = ab_const(rom_read8(ctx->rom, (uint16_t)(op_addr + 1u)));
        if (out_vset && out_vset_valid) { vset_zero(out_vset); vset_add_ab(out_vset, c); *out_vset_valid = true; }
        return c;
    }
    perform_indexed_dummy_read(ctx, ep, mode, op_addr, false);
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
        Ab v = mem_read_concrete(ctx, ep, a, true);
        if (out_vset && out_vset_valid) {
            if (a < 16u && ((ep->prov.zp_set_valid >> a) & 1u)) {
                memcpy(out_vset, ep->prov.zp_set[a], 4u * sizeof(uint64_t));
            } else {
                vset_zero(out_vset);
                vset_add_ab(out_vset, v);
            }
            *out_vset_valid = true;
        }
        return v;
    }
    if (out_vset) vset_zero(out_vset);
    Ab acc = mem_read_concrete(ctx, ep, as.addrs[0], false);
    if (out_vset) vset_add_ab(out_vset, acc);
    for (uint32_t i = 1; i < as.count; i++) {
        Ab v = mem_read_concrete(ctx, ep, as.addrs[i], false);
        acc = ab_join(acc, v);
        if (out_vset) vset_add_ab(out_vset, v);
        if (!out_vset && acc.mask == 0u && acc.lo == 0u && acc.hi == 0xFFu && i + 1 < as.count) {
            /* Still must conservatively widen shift regs if remaining addrs hit $4016/$4017. */
            for (uint32_t j = i + 1; j < as.count; j++) {
                if (as.addrs[j] == 0x4016u || as.addrs[j] == 0x4017u) {
                    (void)mem_read_concrete(ctx, ep, as.addrs[j], false);
                }
            }
            break;
        }
    }
    if (out_vset && out_vset_valid) *out_vset_valid = true;
    return acc;
}

static Ab read_operand(
    StepCtx *ctx, ExecPath *ep, uint8_t mode, uint16_t op_addr, uint8_t opcode,
    uint16_t *out_ram_addr
) {
    return read_operand_ex(ctx, ep, mode, op_addr, opcode, out_ram_addr, NULL, NULL);
}

static bool write_operand(
    StepCtx *ctx, ExecPath *ep, uint8_t mode, uint16_t op_addr, uint8_t opcode, Ab val,
    uint16_t *out_def_ram_addr
) {
    if (out_def_ram_addr) *out_def_ram_addr = 0xFFFFu;
    perform_indexed_dummy_read(ctx, ep, mode, op_addr, true);
    AddrSet as;
    if (!resolve_addr(ctx, ep, mode, op_addr, ctx->cfg->write_limit, &as)) {
        ctx_giveup(ctx, GIVEUP_WRITE_LIMIT, op_addr, opcode,
                   as.raw_count, as.unk_val, as.unk_mask, as.unk_src_addr);
        return false;
    }
    if (as.count == 1u) {
        if (!mem_write_concrete(ctx, ep, as.addrs[0], val, true, true, op_addr, opcode)) return false;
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
        if (!mem_write_concrete(ctx, ep, as.addrs[i], val, false, false, op_addr, opcode)) {
            return false;
        }
    }
    return true;
}

/* Stack push / pull helpers. Returns false on GIVEUP_UNK_SP. */
static bool stack_push_ex(StepCtx *ctx, ExecPath *ep, Ab val, uint16_t cur_pc, uint8_t opcode, bool is_ret) {
    if (!ab_is_known(ep->st.s)) {
        Ab old_s = ep->st.s;
        uint32_t cnt = ab_count(old_s);
        if (cnt > ctx->cfg->write_limit) {
            ctx_giveup(ctx, GIVEUP_UNK_SP, cur_pc, opcode, cnt,
                       old_s.val, old_s.mask, 0xFFFFu);
            return false;
        }
        uint8_t svals[256];
        uint32_t n = ab_enumerate(old_s, svals);
        for (uint32_t i = 0; i < n; i++) {
            uint16_t idx = (uint16_t)(0x0100u | svals[i]);
            state_ram_join(&ep->st, idx, val);
            ctx_check_goal_write(ctx, &ep->st, idx);
            if (is_ret) ep->ret_stack_mask[svals[i] >> 6] |= (1ull << (svals[i] & 63u));
        }
        prov_on_weak_write_ram(&ep->prov);
        uint8_t dz, dn;
        ep->st.s = ab_dec(old_s, &dz, &dn);
        return true;
    }
    uint8_t sp = ep->st.s.val;
    if (is_ret) ep->ret_stack_mask[sp >> 6] |= (1ull << (sp & 63u));
    else        ep->ret_stack_mask[sp >> 6] &= ~(1ull << (sp & 63u));
    uint16_t sp_addr = (uint16_t)(0x0100u | sp);
    mem_write_concrete(ctx, ep, sp_addr, val, true, false, cur_pc, opcode);
    ep->st.s = ab_const((uint8_t)(sp - 1u));
    return true;
}

static bool stack_push(StepCtx *ctx, ExecPath *ep, Ab val, uint16_t cur_pc, uint8_t opcode) {
    return stack_push_ex(ctx, ep, val, cur_pc, opcode, false);
}

static bool stack_pull(StepCtx *ctx, ExecPath *ep, Ab *out, uint16_t cur_pc, uint8_t opcode) {
    Ab old_s = ep->st.s;
    if (!ab_is_known(old_s)) {
        if (ctx->cfg->audit) ctx->cfg->audit->pull_unknown_sp++;
        uint32_t cnt = ab_count(old_s);
        uint8_t dz, dn;
        ep->st.s = ab_inc(old_s, &dz, &dn);
        if (cnt > ctx->cfg->read_limit) {
            *out = ab_top();
            return true;
        }
        /* Finding 2: enumerate pre-increment `old_s` and read `(s + 1) & 0xFF` for every
         * concrete value so carry widening in `ab_inc` can never drop addresses. */
        uint8_t svals[256];
        uint32_t n = ab_enumerate(old_s, svals);
        Ab acc = state_ram_get(&ep->st, (uint16_t)(0x0100u | (uint8_t)(svals[0] + 1u)));
        for (uint32_t i = 1; i < n; i++) {
            acc = ab_join(acc, state_ram_get(&ep->st, (uint16_t)(0x0100u | (uint8_t)(svals[i] + 1u))));
        }
        *out = acc;
        (void)cur_pc; (void)opcode;
        return true;
    }
    ep->st.s = ab_const((uint8_t)(old_s.val + 1u));
    uint16_t sp_addr = (uint16_t)(0x0100u | ep->st.s.val);
    *out = mem_read_concrete(ctx, ep, sp_addr, true);
    return true;
}

/* Refine register and its RegSrc RAM byte to `refined`. Returns false if contradiction. */
static bool refine_reg_and_src(ExecPath *ep, uint8_t r, Ab refined) {
    Ab *rp = reg_ptr(&ep->st, r);
    Ab m;
    if (!ab_meet(*rp, refined, &m)) return false;
    if (ep->prov.reg_set_valid[r]) {
        Ab tightened;
        if (!vset_filter_ab(ep->prov.reg_set[r], m, &tightened)) return false;
        m = tightened;
    }
    *rp = m;
    RegSrc rs = ep->prov.reg_src[r];
    if (rs.kind == RSRC_RAM) {
        Ab cur = state_ram_get(&ep->st, rs.addr);
        Ab ram_c = (rs.param == 0u) ? m : ab_adc(m, ab_const((uint8_t)(0u - rs.param)), AF_0).res;
        Ab rm;
        if (!ab_meet(cur, ram_c, &rm)) return false;
        state_ram_set(&ep->st, rs.addr, rm);
    } else if (rs.kind == RSRC_AND_RAM) {
        /* RAM[addr] & rs.param == m. */
        if ((m.val & (uint8_t)~rs.param) != 0u) return false;
        uint8_t relevant = (uint8_t)(m.mask & rs.param);
        Ab constraint = ab_from_kb((uint8_t)(m.val & relevant), relevant);
        Ab cur = state_ram_get(&ep->st, rs.addr);
        Ab rm;
        if (!ab_meet(cur, constraint, &rm)) return false;
        state_ram_set(&ep->st, rs.addr, rm);
    }
    return true;
}

static bool refine_ram_ne_zero_masked(ExecPath *ep, uint16_t addr, uint8_t mask) {
    Ab cur = state_ram_get(&ep->st, addr);
    uint8_t poss_ones = (uint8_t)(ab_may1(cur) & mask);
    if (poss_ones == 0u) return false;
    if ((poss_ones & (uint8_t)(poss_ones - 1u)) == 0u) {
        /* Exactly one bit in mask can be 1: it must be 1. */
        Ab c = ab_from_kb(poss_ones, poss_ones);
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
                if (ep->prov.reg_set_valid[r]) {
                    vset_clear_bit(ep->prov.reg_set[r], 0u);
                }
                Ab nr;
                if (!ab_refine_ne(*reg_ptr(&ep->st, r), 0u, &nr)) return false;
                if (!refine_reg_and_src(ep, r, nr)) return false;
                if (pr->reg_src[r].kind == RSRC_AND_RAM) {
                    if (!refine_ram_ne_zero_masked(ep, pr->reg_src[r].addr, pr->reg_src[r].param)) {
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
                    if (ep->prov.reg_set_valid[r]) {
                        vset_clear_bit(ep->prov.reg_set[r], rhs.val);
                    }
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
                Ab c = ab_from_kb(0u, pr->z_bit_mask);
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

/* Conservative upper bound on 6502 CPU cycles for an official instruction (Cycles.antt). */
static uint32_t max_instr_cycles(DecodedOp d) {
    bool is_rmw = (d.op == OP_ASL || d.op == OP_LSR || d.op == OP_ROL ||
                   d.op == OP_ROR || d.op == OP_INC || d.op == OP_DEC) && d.mode != AM_ACC;
    switch (d.mode) {
        case AM_IMP:
            if (d.op == OP_PHA || d.op == OP_PHP) return 3u;
            if (d.op == OP_PLA || d.op == OP_PLP) return 4u;
            return 2u;
        case AM_ACC: case AM_IMM: return 2u;
        case AM_ZP:  return is_rmw ? 5u : 3u;
        case AM_ZPX: case AM_ZPY: return is_rmw ? 6u : 4u;
        case AM_ABS: return is_rmw ? 6u : 4u;
        case AM_ABX: case AM_ABY: return is_rmw ? 7u : 5u;
        case AM_IZX: return is_rmw ? 8u : 6u;
        case AM_IZY: return is_rmw ? 8u : 6u;
        case AM_REL: return 4u;
        case AM_JMP_ABS: return 3u;
        case AM_JMP_IND: return 5u;
        case AM_JSR: case AM_RTS: case AM_RTI: return 6u;
        case AM_BRK: return 7u;
        default: return 7u;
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

    /* Reset mode (Finding 5a): stop at `JMP self` with NMI enabled; at every earlier
     * instruction boundary where NMI is enabled and not inhibited by a 1-instr last-cycle
     * $2000 enable (Machine.antt), emit `ep->st` as an exit so the checker covers an NMI
     * taken at that boundary too. */
    if (ctx->is_reset_mode && !single_instr_mode) {
        if (ep->sc.enabled) {
            if (is_idle_loop_pc(ctx->rom, pc)) {
                if (!step_result_add_exit(ctx->res, &ep->st, ctx->keep, ctx->cfg->merge_one_byte, &ctx->cfg->join_key) ||
                    ctx->res->n_exits > ctx->cfg->max_exits) {
                    ctx_giveup(ctx, GIVEUP_PATH_LIMIT, pc, opcode, ctx->res->n_exits, 0, 0, 0xFFFFu);
                }
                return 0;
            }
            ctx->premature_nmi_windows++;
            if (!ep->sc.nmi_inhibit) {
                if (!step_result_add_exit(ctx->res, &ep->st, ctx->keep, ctx->cfg->merge_one_byte, &ctx->cfg->join_key) ||
                    ctx->res->n_exits > ctx->cfg->max_exits) {
                    ctx_giveup(ctx, GIVEUP_PATH_LIMIT, pc, opcode, ctx->res->n_exits, 0, 0, 0xFFFFu);
                    return 0;
                }
            }
        }
    }

    /* Post-RTI resume mode (Finding 5a): when an NMI entered from a non-idle premature reset
     * boundary returns via RTI, execute post-RTI instructions until reaching `JMP self`.
     * By Machine.antt (nmi_state sets until_tick = MIN_TICK_GAP = 20000 and read $2002 clears
     * vblank), another StepTick/StepNmi cannot fire at a non-idle boundary while
     * total_cycles < LIFT_MIN_TICK_GAP and no loop cycle was pruned/widened. */
    if (!ctx->is_reset_mode && !single_instr_mode && ep->sc.post_rti) {
        if (is_idle_loop_pc(ctx->rom, pc)) {
            if (!step_result_add_exit(ctx->res, &ep->st, ctx->keep, ctx->cfg->merge_one_byte, &ctx->cfg->join_key) ||
                ctx->res->n_exits > ctx->cfg->max_exits) {
                ctx_giveup(ctx, GIVEUP_PATH_LIMIT, pc, opcode, ctx->res->n_exits, 0, 0, 0xFFFFu);
            }
            return 0;
        }
        if (dec.op == OP_RTI) {
            ctx_unsafe(ctx, UNSAFE_SIDE_COND, SC_RTI_WRONG_PC, pc, opcode, 0, 0, 0xFFFFu);
            return 0;
        }
        bool can_tick_now = ctx->any_seen_prune || !ep->sc.read_2002 ||
                            (ep->sc.total_cycles >= LIFT_MIN_TICK_GAP);
        if (can_tick_now) {
            if (!step_result_add_exit(ctx->res, &ep->st, ctx->keep, ctx->cfg->merge_one_byte, &ctx->cfg->join_key) ||
                ctx->res->n_exits > ctx->cfg->max_exits) {
                ctx_giveup(ctx, GIVEUP_PATH_LIMIT, pc, opcode, ctx->res->n_exits, 0, 0, 0xFFFFu);
                return 0;
            }
        }
        if (ep->sc.post_rti_instrs >= LIFT_POST_RTI_MAX_INSTRS) {
            ctx_unsafe(ctx, UNSAFE_SIDE_COND, SC_POST_RTI_LIMIT, pc, opcode,
                       ep->sc.post_rti_instrs, 0xFFu, 0xFFFFu);
            return 0;
        }
        ep->sc.post_rti_instrs++;
    }

    if (!ctx->is_reset_mode && !single_instr_mode) {
        uint32_t tc = ep->sc.total_cycles + max_instr_cycles(dec);
        ep->sc.total_cycles = (tc > LIFT_MIN_TICK_GAP) ? LIFT_MIN_TICK_GAP : tc;
    }

    /* NMI mode side conditions (Finding 5b & sec 2):
     * - After re-enabling NMI, ONLY RTI may execute (1-instr inhibit covers RTI).
     * - Before disabling NMI, total elapsed cycles must stay strictly < MIN_TICK_GAP (20000)
     *   so Machine.antt StepTick cannot fire a nested NMI mid-handler. */
    if (!ctx->is_reset_mode && !single_instr_mode && !ep->sc.post_rti && ctx->cfg->strict_side_cond) {
        if (ep->sc.enabled && dec.op != OP_RTI) {
            ctx_unsafe(ctx, UNSAFE_SIDE_COND, SC_INSTR_AFTER_ENABLE, pc, opcode, 0, 0, 0xFFFFu);
            return 0;
        }
        if (!ep->sc.disabled) {
            ep->sc.pre_disable_instrs++;
            ep->sc.pre_disable_cycles += max_instr_cycles(dec);
            if (ctx->cfg->audit) {
                if (ep->sc.pre_disable_instrs > ctx->cfg->audit->max_pre_disable_instrs)
                    ctx->cfg->audit->max_pre_disable_instrs = ep->sc.pre_disable_instrs;
                if (ep->sc.pre_disable_cycles > ctx->cfg->audit->max_pre_disable_cycles)
                    ctx->cfg->audit->max_pre_disable_cycles = ep->sc.pre_disable_cycles;
            }
            if (ep->sc.pre_disable_cycles >= LIFT_MIN_TICK_GAP) {
                ctx_unsafe(ctx, UNSAFE_SIDE_COND, SC_PRE_DISABLE_CYCLE_LIMIT, pc, opcode, 0, 0, 0xFFFFu);
                return 0;
            }
        }
    }

    /* Clear 1-instruction NMI inhibit before executing this instruction (Machine.antt). */
    ep->sc.nmi_inhibit = 0u;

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
            uint64_t vs[4];
            bool vs_ok = false;
            Ab v = read_operand_ex(ctx, ep, dec.mode, pc, opcode, &ram_addr, vs, &vs_ok);
            uint8_t r = (dec.op == OP_LDA) ? 0u : (dec.op == OP_LDX ? 1u : 2u);
            prov_on_write_reg(&ep->prov, r);
            *reg_ptr(&ep->st, r) = v;
            if (vs_ok) {
                memcpy(ep->prov.reg_set[r], vs, sizeof(vs));
                ep->prov.reg_set_valid[r] = 1u;
            }
            if (ram_addr != 0xFFFFu) {
                ep->prov.reg_src[r].kind = RSRC_RAM;
                ep->prov.reg_src[r].addr = ram_addr;
                ep->prov.reg_src[r].param = 0u;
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
            uint64_t rvs[4];
            bool rvs_ok = (ep->prov.reg_set_valid[r] != 0u);
            if (rvs_ok) memcpy(rvs, ep->prov.reg_set[r], sizeof(rvs));
            uint16_t ram_addr = 0xFFFFu;
            if (!write_operand(ctx, ep, dec.mode, pc, opcode, v, &ram_addr)) return 0;
            if (ram_addr < 16u && rvs_ok) {
                memcpy(ep->prov.zp_set[ram_addr], rvs, sizeof(rvs));
                ep->prov.zp_set_valid |= (uint16_t)(1u << ram_addr);
            }
            if (ram_addr != 0xFFFFu && ep->prov.reg_src[r].kind == RSRC_NONE) {
                ep->prov.reg_src[r].kind = RSRC_RAM;
                ep->prov.reg_src[r].addr = ram_addr;
                ep->prov.reg_src[r].param = 0u;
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
            uint64_t prev_vs[4];
            bool prev_vs_ok = (ep->prov.reg_set_valid[0] != 0u);
            if (prev_vs_ok) memcpy(prev_vs, ep->prov.reg_set[0], sizeof(prev_vs));
            prov_on_write_reg(&ep->prov, 0u);
            ep->st.a = ab_and(ep->st.a, v);
            if (prev_vs_ok && ab_is_known(v)) {
                uint64_t nvs[4] = {0, 0, 0, 0};
                for (int w = 0; w < 4; w++) {
                    uint64_t bits = prev_vs[w];
                    while (bits) {
                        int b = __builtin_ctzll(bits);
                        bits &= bits - 1ull;
                        uint8_t c = (uint8_t)(((w << 6) | b) & v.val);
                        nvs[c >> 6] |= (1ull << (c & 63u));
                    }
                }
                memcpy(ep->prov.reg_set[0], nvs, sizeof(nvs));
                ep->prov.reg_set_valid[0] = 1u;
                Ab tightened;
                if (vset_filter_ab(ep->prov.reg_set[0], ep->st.a, &tightened)) {
                    ep->st.a = tightened;
                }
            }
            if (ab_is_known(v) &&
                (prev_src.kind == RSRC_AND_RAM || (prev_src.kind == RSRC_RAM && prev_src.param == 0u))) {
                uint8_t base_m = (prev_src.kind == RSRC_AND_RAM) ? prev_src.param : 0xFFu;
                ep->prov.reg_src[0].kind = RSRC_AND_RAM;
                ep->prov.reg_src[0].addr = prev_src.addr;
                ep->prov.reg_src[0].param = (uint8_t)(base_m & v.val);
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
            uint64_t v_vs[4];
            bool v_vs_ok = false;
            Ab v = read_operand_ex(ctx, ep, dec.mode, pc, opcode, &ram_addr, v_vs, &v_vs_ok);
            uint8_t cin = get_flag(&ep->st, BIT_C);
            RegSrc prev_src = ep->prov.reg_src[0];
            uint64_t prev_vs[4];
            bool prev_vs_ok = (ep->prov.reg_set_valid[0] != 0u);
            if (prev_vs_ok) memcpy(prev_vs, ep->prov.reg_set[0], sizeof(prev_vs));
            Ab op_b = (dec.op == OP_ADC) ? v : ab_not(v);
            uint16_t c_lo = (cin == AF_1) ? 1u : 0u;
            uint16_t c_hi = (cin != AF_0) ? 1u : 0u;
            uint16_t smin = (uint16_t)((uint16_t)ep->st.a.lo + (uint16_t)op_b.lo + c_lo);
            uint16_t smax = (uint16_t)((uint16_t)ep->st.a.hi + (uint16_t)op_b.hi + c_hi);

            /* If a join_key-backed signed byte straddles 0 (255 -> 0 wrap), split on C_out=0 vs 1
             * so [-k..+m] stays two tight signed intervals instead of widening to [0..255]. */
            if (!single_instr_mode && ctx->cfg->intra_join &&
                prev_src.kind == RSRC_RAM && step_join_key_has(&ctx->cfg->join_key, prev_src.addr) &&
                smin < 256u && smax >= 256u && (smax - smin) < 96u) {
                AbAdcResult r = (dec.op == OP_ADC) ? ab_adc(ep->st.a, v, cin) : ab_sbc(ep->st.a, v, cin);
                Ab lo_part, hi_part;
                bool ok_lo = ab_reduce(r.res.val, r.res.mask, (uint8_t)smin, 255u, &lo_part);
                bool ok_hi = ab_reduce(r.res.val, r.res.mask, 0u, (uint8_t)(smax - 256u), &hi_part);
                if (ok_lo && ok_hi) {
                    ExecPath p_hi = *ep;
                    prov_on_write_reg(&ep->prov, 0u);
                    ep->st.a = lo_part;
                    set_flag(&ep->st, BIT_C, AF_0);
                    set_flag(&ep->st, BIT_V, r.v);
                    set_flag(&ep->st, BIT_Z, ab_flag_z(lo_part));
                    set_flag(&ep->st, BIT_N, ab_flag_n(lo_part));
                    ep->prov.c_kind = CP_NONE; ep->prov.v_kind = VP_NONE;
                    ep->prov.z_kind = ZP_REG; ep->prov.z_reg = 0u;
                    ep->prov.n_kind = NP_REG; ep->prov.n_reg = 0u;
                    ep->st.pc = next_pc;

                    prov_on_write_reg(&p_hi.prov, 0u);
                    p_hi.st.a = hi_part;
                    set_flag(&p_hi.st, BIT_C, AF_1);
                    set_flag(&p_hi.st, BIT_V, r.v);
                    set_flag(&p_hi.st, BIT_Z, ab_flag_z(hi_part));
                    set_flag(&p_hi.st, BIT_N, ab_flag_n(hi_part));
                    p_hi.prov.c_kind = CP_NONE; p_hi.prov.v_kind = VP_NONE;
                    p_hi.prov.z_kind = ZP_REG; p_hi.prov.z_reg = 0u;
                    p_hi.prov.n_kind = NP_REG; p_hi.prov.n_reg = 0u;
                    p_hi.st.pc = next_pc;
                    p_hi.forks_on_path++;
                    ep->forks_on_path++;
                    if (!ctx_push_work(ctx, &p_hi)) {
                        ctx_giveup(ctx, GIVEUP_PATH_LIMIT, pc, opcode,
                                   ctx->work_len, ep->st.a.val, ep->st.a.mask, prev_src.addr);
                        return 0;
                    }
                    break;
                }
            }

            AbAdcResult r = (dec.op == OP_ADC) ? ab_adc(ep->st.a, v, cin) : ab_sbc(ep->st.a, v, cin);
            prov_on_write_reg(&ep->prov, 0u);
            ep->st.a = r.res;
            if (prev_vs_ok && v_vs_ok) {
                uint8_t bvals[256];
                uint32_t bc = vset_enum_inter(v_vs, v, bvals);
                if (bc > 0u && bc <= 16u) {
                    uint64_t nvs[4] = {0, 0, 0, 0};
                    for (uint32_t bi = 0; bi < bc; bi++) {
                        uint8_t bv = bvals[bi];
                        for (uint16_t ci = c_lo; ci <= c_hi; ci++) {
                            uint8_t delta = (dec.op == OP_ADC)
                                ? (uint8_t)(bv + (uint8_t)ci)
                                : (uint8_t)(0u - (uint8_t)(bv + (uint8_t)(1u - ci)));
                            for (int w = 0; w < 4; w++) {
                                uint64_t bits = prev_vs[w];
                                while (bits) {
                                    int b = __builtin_ctzll(bits);
                                    bits &= bits - 1ull;
                                    uint8_t c = (uint8_t)(((w << 6) | b) + delta);
                                    nvs[c >> 6] |= (1ull << (c & 63u));
                                }
                            }
                        }
                    }
                    memcpy(ep->prov.reg_set[0], nvs, sizeof(nvs));
                    ep->prov.reg_set_valid[0] = 1u;
                    Ab tightened;
                    if (vset_filter_ab(ep->prov.reg_set[0], ep->st.a, &tightened)) {
                        ep->st.a = tightened;
                    }
                }
            }
            if (prev_src.kind == RSRC_RAM && ab_is_known(v) && cin != AF_UNK) {
                uint8_t delta = (dec.op == OP_ADC)
                    ? (uint8_t)(v.val + (cin == AF_1 ? 1u : 0u))
                    : (uint8_t)(0u - (uint8_t)(v.val + (cin == AF_0 ? 1u : 0u)));
                ep->prov.reg_src[0].kind = RSRC_RAM;
                ep->prov.reg_src[0].addr = prev_src.addr;
                ep->prov.reg_src[0].param = (uint8_t)(prev_src.param + delta);
            }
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
            if (ep->prov.reg_set_valid[r] && ab_is_known(v)) {
                fc = AF_EMPTY; fz = AF_EMPTY; fn = AF_EMPTY;
                uint8_t rhs = v.val;
                for (int w = 0; w < 4; w++) {
                    uint64_t bits = ep->prov.reg_set[r][w];
                    while (bits) {
                        int b = __builtin_ctzll(bits);
                        bits &= bits - 1ull;
                        uint8_t x = (uint8_t)((w << 6) | b);
                        fc |= (x >= rhs) ? AF_1 : AF_0;
                        fz |= (x == rhs) ? AF_1 : AF_0;
                        fn |= (((uint8_t)(x - rhs)) & 0x80u) ? AF_1 : AF_0;
                    }
                }
            } else {
                ab_cmp(*reg_ptr(&ep->st, r), v, &fc, &fz, &fn);
            }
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
                if ((old_src.kind == RSRC_RAM && old_src.param == 0u) ||
                    (old_src.kind == RSRC_AND_RAM && (old_src.param & (1u << shifted_bit)))) {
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
            /* Memory RMW (Cycles.antt: Read eff :: Write eff old_val :: Write eff new_val) */
            perform_indexed_dummy_read(ctx, ep, dec.mode, pc, true);
            AddrSet as;
            if (!resolve_addr(ctx, ep, dec.mode, pc, ctx->cfg->write_limit, &as)) {
                ctx_giveup(ctx, GIVEUP_WRITE_LIMIT, pc, opcode,
                           as.raw_count, as.unk_val, as.unk_mask, as.unk_src_addr);
                return 0;
            }
            /* R1 safety check: no RMW instruction may write $4016 twice or $4015 (DMC). */
            if (ctx->cfg->strict_side_cond) {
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
                if (ctx->cfg->audit && a >= 0x2000u && a < 0x8000u) {
                    ctx->cfg->audit->rmw_on_register++;
                }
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
                /* Finding 4: dummy write of old_v BEFORE real write of nv (is_last_write=false). */
                if (!mem_write_concrete(ctx, ep, a, old_v, true, false, pc, opcode)) return 0;
                if (!mem_write_concrete(ctx, ep, a, nv, true, false, pc, opcode)) return 0;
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
                Ab old_vals[ADDR_SET_MAX];
                Ab new_vals[ADDR_SET_MAX];
                bool hit_reg = false;
                for (uint32_t i = 0; i < as.count; i++) {
                    if (as.addrs[i] >= 0x2000u && as.addrs[i] < 0x8000u) hit_reg = true;
                    Ab old_v = mem_read_concrete(ctx, ep, as.addrs[i], false);
                    old_vals[i] = old_v;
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
                if (hit_reg && ctx->cfg->audit) ctx->cfg->audit->rmw_on_register++;
                for (uint32_t i = 0; i < as.count; i++) {
                    if (!mem_write_concrete(ctx, ep, as.addrs[i], old_vals[i], false, false, pc, opcode)) return 0;
                    if (!mem_write_concrete(ctx, ep, as.addrs[i], new_vals[i], false, false, pc, opcode)) return 0;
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
            bool is_inc = (dec.op == OP_INX || dec.op == OP_INY);
            RegSrc prev_src = ep->prov.reg_src[r];
            Ab nv = is_inc
                  ? ab_inc(*reg_ptr(&ep->st, r), &fz, &fn)
                  : ab_dec(*reg_ptr(&ep->st, r), &fz, &fn);
            prov_on_write_reg(&ep->prov, r);
            *reg_ptr(&ep->st, r) = nv;
            if (prev_src.kind == RSRC_RAM) {
                ep->prov.reg_src[r].kind = RSRC_RAM;
                ep->prov.reg_src[r].addr = prev_src.addr;
                ep->prov.reg_src[r].param = (uint8_t)(prev_src.param + (is_inc ? 1u : 0xFFu));
            }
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
            uint64_t vs[4];
            bool vs_ok = (ep->prov.reg_set_valid[from] != 0u);
            if (vs_ok) memcpy(vs, ep->prov.reg_set[from], sizeof(vs));
            Ab v = *reg_ptr(&ep->st, from);
            prov_on_write_reg(&ep->prov, to);
            *reg_ptr(&ep->st, to) = v;
            ep->prov.reg_src[to] = src;
            if (vs_ok) {
                memcpy(ep->prov.reg_set[to], vs, sizeof(vs));
                ep->prov.reg_set_valid[to] = 1u;
            }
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
            ep->ret_stack_mask[0] = ~0ull;
            ep->ret_stack_mask[1] = ~0ull;
            ep->ret_stack_mask[2] = ~0ull;
            ep->ret_stack_mask[3] = ~0ull;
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
            Ab pushed = ab_or(ep->st.p, ab_const((uint8_t)(MASK_B | MASK_U)));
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
            ep->st.p = ab_or(ab_and(v, ab_const((uint8_t)~MASK_B)), ab_const(MASK_U));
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
                if (!single_instr_mode && target <= pc) {
                    if (ep->loop_depth < 0xFFFFu) ep->loop_depth++;
                    if (ctx->cfg->intra_join && ctx->work_len > 0u) {
                        if (!ctx_push_work_ex(ctx, ep, (ctx->work_len >= 16u) ? 3 : 2)) {
                            ctx_giveup(ctx, GIVEUP_PATH_LIMIT, pc, opcode,
                                       ctx->work_len, 0u, 0u, 0xFFFFu);
                        }
                        return 0;
                    }
                } else if (!single_instr_mode && target > pc && ctx->cfg->intra_join && ctx->work_len > 0u) {
                    if (!ctx_push_work_ex(ctx, ep, 0)) {
                        ctx_giveup(ctx, GIVEUP_PATH_LIMIT, pc, opcode,
                                   ctx->work_len, 0u, 0u, 0xFFFFu);
                    }
                    return 0;
                }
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
                if (taken.loop_depth < 0xFFFFu) taken.loop_depth++;
                if (ctx->cfg->intra_join && ctx->work_len > 0u) {
                    /* Yield back-edge to join all paths of the current iteration at loop header. */
                    if (!ctx_push_work_ex(ctx, &taken, (ctx->work_len >= 16u) ? 3 : 2)) {
                        uint8_t dv, dm;
                        uint16_t sa = diag_flag_source(ep, flag_bit, &dv, &dm);
                        ctx_giveup(ctx, GIVEUP_PATH_LIMIT, pc, opcode,
                                   ctx->work_len, dv, dm, sa);
                        return 0;
                    }
                    *ep = untaken;
                    break;
                }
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
                if (!single_instr_mode && ctx->cfg->intra_join && ctx->work_len > 0u && target > pc) {
                    if (!ctx_push_work_ex(ctx, ep, 0)) {
                        ctx_giveup(ctx, GIVEUP_PATH_LIMIT, pc, opcode,
                                   ctx->work_len, 0u, 0u, 0xFFFFu);
                    }
                    return 0;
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
            if (!stack_push_ex(ctx, ep, ab_const((uint8_t)(ret >> 8)), pc, opcode, true)) return 0;
            if (!stack_push_ex(ctx, ep, ab_const((uint8_t)(ret & 0xFFu)), pc, opcode, true)) return 0;
            ep->st.pc = target;
            /*
             * Generic 21-byte 6502 return-address jump-table dispatcher detection:
             *   ASL A; TAY; PLA; STA r; PLA; STA r+1; INY; LDA (r),Y; STA d;
             *   INY; LDA (r),Y; STA d+1; JMP (d)
             * When A is multi-valued, split on exact concrete elements of A before
             * entering the dispatcher so (lo, hi) table entries stay paired instead
             * of taking a spurious cross-product in JMP (d).
             */
            if (!single_instr_mode && target >= 0x8000u && target <= 0xFFEAu &&
                !ab_is_known(ep->st.a)) {
                uint8_t b0 = rom_read8(ctx->rom, target);
                uint8_t b1 = rom_read8(ctx->rom, (uint16_t)(target + 1u));
                if (b0 == 0x0Au && b1 == 0xA8u &&
                    rom_read8(ctx->rom, (uint16_t)(target + 2u)) == 0x68u &&
                    rom_read8(ctx->rom, (uint16_t)(target + 3u)) == 0x85u &&
                    rom_read8(ctx->rom, (uint16_t)(target + 5u)) == 0x68u &&
                    rom_read8(ctx->rom, (uint16_t)(target + 6u)) == 0x85u &&
                    rom_read8(ctx->rom, (uint16_t)(target + 8u)) == 0xC8u &&
                    rom_read8(ctx->rom, (uint16_t)(target + 9u)) == 0xB1u &&
                    rom_read8(ctx->rom, (uint16_t)(target + 11u)) == 0x85u &&
                    rom_read8(ctx->rom, (uint16_t)(target + 13u)) == 0xC8u &&
                    rom_read8(ctx->rom, (uint16_t)(target + 14u)) == 0xB1u &&
                    rom_read8(ctx->rom, (uint16_t)(target + 16u)) == 0x85u &&
                    rom_read8(ctx->rom, (uint16_t)(target + 18u)) == 0x6Cu &&
                    rom_read8(ctx->rom, (uint16_t)(target + 20u)) == 0x00u) {
                    uint8_t r = rom_read8(ctx->rom, (uint16_t)(target + 4u));
                    uint8_t d = rom_read8(ctx->rom, (uint16_t)(target + 12u));
                    if (rom_read8(ctx->rom, (uint16_t)(target + 7u)) == (uint8_t)(r + 1u) &&
                        rom_read8(ctx->rom, (uint16_t)(target + 10u)) == r &&
                        rom_read8(ctx->rom, (uint16_t)(target + 15u)) == r &&
                        rom_read8(ctx->rom, (uint16_t)(target + 17u)) == (uint8_t)(d + 1u) &&
                        rom_read8(ctx->rom, (uint16_t)(target + 19u)) == d) {
                        uint8_t avs[256];
                        uint32_t ac = 0u;
                        if (ep->prov.reg_set_valid[0]) {
                            for (int w = 0; w < 4; w++) {
                                uint64_t bits = ep->prov.reg_set[0][w];
                                while (bits) {
                                    int b = __builtin_ctzll(bits);
                                    bits &= bits - 1ull;
                                    uint8_t c = (uint8_t)((w << 6) | b);
                                    if (ab_contains(ep->st.a, c)) avs[ac++] = c;
                                }
                            }
                        } else {
                            ac = ab_enumerate(ep->st.a, avs);
                        }
                        uint16_t sa = (ep->prov.reg_src[0].kind != RSRC_NONE)
                                    ? ep->prov.reg_src[0].addr : 0xFFFFu;
                        if (ac > ctx->cfg->jump_limit) {
                            ctx_giveup(ctx, GIVEUP_JUMP_LIMIT, pc, opcode, ac,
                                       ep->st.a.val, ep->st.a.mask, sa);
                            return 0;
                        }
                        ExecPath base_ep = *ep;
                        base_ep.forks_on_path++;
                        bool first = true;
                        for (uint32_t ai = 0; ai < ac; ai++) {
                            ExecPath br = base_ep;
                            if (!refine_reg_and_src(&br, 0u, ab_const(avs[ai]))) continue;
                            if (first) {
                                *ep = br;
                                first = false;
                            } else if (!ctx_push_work(ctx, &br)) {
                                ctx_giveup(ctx, GIVEUP_PATH_LIMIT, pc, opcode,
                                           ctx->work_len, ep->st.a.val, ep->st.a.mask, sa);
                                return 0;
                            }
                        }
                        if (first) return 0;
                    }
                }
            }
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
                if (!single_instr_mode && ctx->cfg->intra_join && ctx->work_len > 0u) {
                    /* Yield to priority scheduler so deeper siblings finish and join at ret_pc. */
                    if (!ctx_push_work_ex(ctx, ep, (ctx->work_len >= 2u) ? 1 : 0)) {
                        ctx_giveup(ctx, GIVEUP_PATH_LIMIT, pc, opcode,
                                   ctx->work_len, lo.val, lo.mask, 0xFFFFu);
                    }
                    return 0;
                }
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
            ep->st.p = ab_or(ab_and(pv, ab_const((uint8_t)~MASK_B)), ab_const(MASK_U));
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
            /* Finding 5a: if NMI entered at a non-idle premature reset boundary, continue
             * executing post-RTI instructions until `JMP self` (post_rti emits ret_pc if
             * another tick is possible by Machine.antt MIN_TICK_GAP). */
            if (ctx->cfg->strict_side_cond && !is_idle_loop_pc(ctx->rom, ret_pc)) {
                ep->sc.post_rti = 1u;
                ep->sc.post_rti_instrs = 1u;
                ep->sc.nmi_inhibit = 0u;
                break;
            }
            if (!step_result_add_exit(ctx->res, &ep->st, ctx->keep, ctx->cfg->merge_one_byte, &ctx->cfg->join_key)) {
                ctx_giveup(ctx, GIVEUP_PATH_LIMIT, pc, opcode, ctx->res->n_exits, 0, 0, 0xFFFFu);
                return 0;
            }
            if (ctx->res->n_exits > ctx->cfg->max_exits) {
                ctx_giveup(ctx, GIVEUP_PATH_LIMIT, pc, opcode, ctx->res->n_exits, 0, 0, 0xFFFFu);
                return 0;
            }
            return 0; /* Path finished cleanly at idle loop! */
        }
        case OP_BRK: {
            uint16_t ret = (uint16_t)(pc + 2u);
            if (!stack_push_ex(ctx, ep, ab_const((uint8_t)(ret >> 8)), pc, opcode, true)) return 0;
            if (!stack_push_ex(ctx, ep, ab_const((uint8_t)(ret & 0xFFu)), pc, opcode, true)) return 0;
            Ab pushed = ab_or(ep->st.p, ab_const((uint8_t)(MASK_B | MASK_U)));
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
        ExecPath ep = ctx_pop_work(ctx);
        ctx->res->paths_explored++;
        while (!ctx->res->gave_up && !ctx->res->has_unsafe) {
            if (ctx->cfg->intra_join && ctx->work_len > 0u &&
                ctx_try_join_work(ctx, &ep, 0)) {
                break;
            }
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
    state_fill_concrete_ram(&init.st, ram_fill);
    /* Finding 7: check goal on power-on RAM before the first write (Machine.antt run_nil). */
    if (cfg->goal && goal_may_hold(&init.st, cfg->goal)) {
        res->may_hit_goal_mid_step = true;
    }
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
    audit_ppu_unknown(&init.audit_ppu);

    if (!ctx_push_work(&ctx, &init)) {
        ctx_giveup(&ctx, GIVEUP_PATH_LIMIT, init.st.pc, 0, 0, 0, 0, 0xFFFFu);
    }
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
    audit_ppu_unknown(&init.audit_ppu);
    init.sc.idle_pc = in->pc;

    if (!ab_is_known(in->s)) {
        ctx_giveup(&ctx, GIVEUP_UNK_SP, in->pc, 0, ab_count(in->s),
                   in->s.val, in->s.mask, 0xFFFFu);
        run_worklist(&ctx);
        ctx_free(&ctx);
        return;
    }
    init.sc.entry_s = in->s.val;

    /* R1 safety check on entry: PC in $8000..$FFFD and I flag set. */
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
    stack_push_ex(&ctx, &init, ab_const((uint8_t)(ret_pc >> 8)), ret_pc, 0, true);
    stack_push_ex(&ctx, &init, ab_const((uint8_t)(ret_pc & 0xFFu)), ret_pc, 0, true);
    Ab pushed_p = ab_or(ab_and(in->p, ab_const((uint8_t)~MASK_B)), ab_const(MASK_U));
    stack_push(&ctx, &init, pushed_p, ret_pc, 0);
    set_flag(&init.st, BIT_I, AF_1);
    init.st.pc = rom_read16(rom, 0xFFFAu);

    if (!ctx_push_work(&ctx, &init)) {
        ctx_giveup(&ctx, GIVEUP_PATH_LIMIT, init.st.pc, 0, 0, 0, 0, 0xFFFFu);
    }
    run_worklist(&ctx);
    if (cfg->audit && ctx.step_had_multi_strobe) {
        cfg->audit->steps_multi_strobe++;
    }
    ctx_free(&ctx);
}

int abs_exec_single_instr_io(
    const NromRom *rom,
    const AbsState *in,
    Ab pad0,
    Ab pad1,
    bool strict_side_cond,
    AbsState *out_buf,
    int out_cap,
    bool *out_unsafe
) {
    StepConfig cfg = step_config_default();
    cfg.strict_side_cond = strict_side_cond;
    StepResult res;
    step_result_init(&res);

    StepCtx ctx;
    ctx_init(&ctx);
    ctx.rom = rom;
    ctx.pad[0] = pad0;
    ctx.pad[1] = pad1;
    ctx.cfg = &cfg;
    ctx.res = &res;

    ExecPath ep;
    memset(&ep, 0, sizeof(ep));
    ep.st = *in;
    prov_clear(&ep.prov);
    audit_ppu_unknown(&ep.audit_ppu);

    int n = 0;
    exec_one_instr(&ctx, &ep, true, out_buf, &n, out_cap);
    if (out_unsafe) *out_unsafe = res.has_unsafe;
    step_result_free(&res);
    ctx_free(&ctx);
    return n;
}

int abs_exec_single_instr(
    const NromRom *rom,
    const AbsState *in,
    AbsState *out_buf,
    int out_cap
) {
    return abs_exec_single_instr_io(rom, in, ab_const(0u), ab_const(0u), false, out_buf, out_cap, NULL);
}
