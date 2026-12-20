#ifndef LIFT_VSA_ABS_STEP_H
#define LIFT_VSA_ABS_STEP_H

#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include "cpu6502.h"
#include "rom.h"
#include "domain.h"

/*
 * Abstract state and single-instruction abstract transfer function for the
 * lifted NROM machine L (docs/optimality.md).
 *
 * Shared by both the fixpoint analyser (vsa.c) and the standalone certificate
 * checker (check.c). Contains NO fixpoint, worklist, or partitioning logic.
 */

enum {
    REG_NONE = -1,
    REG_A    = 0,
    REG_X    = 1,
    REG_Y    = 2
};

/*
 * Lightweight relational provenance carried within/across blocks to enable
 * branch refinement (CMP/CPX/CPY, LDA+BEQ/BPL, AND#m+BEQ, BIT+BPL/BVS/BEQ,
 * LSR/ASL+BCC/BCS, and indexed-element guards).
 * Every field represents a sound predicate on concrete states; on join,
 * disagreeing predicates drop to NONE (top).
 */
typedef struct {
    int16_t reg_alias[3];     /* concrete RAM addr with reg == (ram[addr] + off) mod 256, or -1 */
    uint8_t reg_alias_off[3]; /* additive offset for reg_alias[r] */
    int8_t  nz_reg;           /* REG_A/X/Y matching N,Z flags, or -1 */
    int16_t nz_ram;           /* concrete RAM addr matching N,Z flags, or -1 */
    int8_t  cmp_reg;          /* REG_A/X/Y from last CMP/CPX/CPY, or -1 */
    int16_t cmp_lhs_ram;      /* concrete RAM addr with cmp_reg == (ram + cmp_lhs_off), or -1 */
    uint8_t cmp_lhs_off;      /* additive offset for cmp_lhs_ram */
    int16_t cmp_rhs_ram;     /* concrete RAM addr of CMP RHS, or -1 */
    Val     cmp_rhs_val;     /* abstract RHS of last CMP/CPX/CPY */
    int16_t and_ram;         /* concrete RAM addr tested by AND #mask, or -1 */
    uint8_t and_mask;        /* immediate mask of AND #mask */
    int16_t bit_ram;         /* concrete RAM addr tested by BIT, or -1 */
    int16_t carry_ram;       /* concrete RAM addr whose bit `carry_bit` == C, or -1 */
    uint8_t carry_bit;       /* 0 (LSR/ROR) or 7 (ASL/ROL) */
    /* Indexed element alias/guard: A/X/Y == ram[(idx_base + idx_reg) & 0x7FF] */
    int8_t  idx_alias_val_reg; /* REG_A/X/Y holding loaded element, or -1 */
    int8_t  idx_alias_reg;     /* REG_X or REG_Y, or -1 */
    uint16_t idx_alias_base;   /* base address (< 0x2000) */
    bool    idx_alias_zp;      /* true if wrap mod 256 (ZP,X / ZP,Y) */
    /* Active guard after branching on an indexed element:
     * ram[guard_base + guard_reg] in guard_val */
    int8_t  idx_guard_reg;     /* REG_X or REG_Y, or -1 */
    uint16_t idx_guard_base;
    bool    idx_guard_zp;
    Val     idx_guard_val;
    /* Indexed ROM read provenance: val_reg == (ROM[base + idx_reg] & rom_mask)
     * Enables backward refinement of idx_reg (and its RAM alias) on branches. */
    int8_t   rom_val_reg;      /* REG_A/X/Y, or -1 */
    int8_t   rom_idx_reg;      /* REG_X or REG_Y, or -1 */
    int16_t  rom_idx_ram;      /* concrete RAM addr with idx_reg == (ram + rom_idx_ram_off), or -1 */
    uint8_t  rom_idx_ram_off;  /* additive offset of rom_idx_ram */
    bool     rom_is_izy;       /* true = ($zp),Y; false = rom_base,X/Y */
    uint8_t  rom_zp;           /* zp if rom_is_izy */
    uint16_t rom_base;         /* base if !rom_is_izy */
    uint8_t  rom_mask;         /* post-shift mask on val_reg */
    int8_t   rom_shift;        /* -7..+7: >0 means <<shift, <0 means >>(-shift) */
    uint8_t  rom_add_off;      /* constant additive offset after shift+mask */
    /* Spilled RAM-to-RAM ROM provenance (survives intermediate register/ROM reads) */
    int16_t  srom_val_ram;     /* -1 if inactive */
    int16_t  srom_idx_ram;
    uint8_t  srom_idx_ram_off;
    bool     srom_is_izy;
    uint8_t  srom_zp;
    uint16_t srom_base;
    uint8_t  srom_mask;
    int8_t   srom_shift;
    uint8_t  srom_add_off;
    /* ADC/SBC/Shift carry-split provenance: exact A values when C=0 vs C=1 */
    bool     has_c_split;
    Val      c_split_0;        /* exact possible A values when C == 0 */
    Val      c_split_1;        /* exact possible A values when C == 1 */
    /* CMP/CPX/CPY against indexed ROM table (ROM[base + idx_reg]) */
    int8_t   cmp_rhs_rom_idx_reg; /* REG_X or REG_Y, or -1 */
    int16_t  cmp_rhs_rom_idx_ram; /* RAM alias of cmp_rhs_rom_idx_reg, or -1 */
    uint16_t cmp_rhs_rom_base;    /* ROM base >= $8000 */
    /* Indirect ($zp),Y RAM element alias & guard (for RelBudget conservation) */
    int8_t   izy_alias_reg;       /* REG_A/X/Y, or -1 */
    uint8_t  izy_alias_zp;
    uint16_t izy_alias_lo;
    uint16_t izy_alias_hi;
    int16_t  izy_alias_y_ram;     /* concrete RAM holding Y at load time, or -1 */
    int16_t  izy_guard_zp;        /* >= 0 when guarded, -1 otherwise */
    uint16_t izy_guard_lo;
    uint16_t izy_guard_hi;
    int16_t  izy_guard_y_ram;
    bool     izy_guard_y_live;
    Val      izy_guard_val;
} Provenance;

/* Paired 16-bit pointer set for zero-page indirect addressing ($zp),Y. */
#define MAX_PTR16_SLOTS 8
#define MAX_PTR16_VALS  64

/* Minimal generic relational extensions (obstacles #2 and #3):
 *  - RelDiff:   (ram[a] - ram[b]) mod 256 in rel_diff[i]  (2-byte modular difference)
 *  - RelBudget: ram[ctr] + count_{k in [lo..hi]}(ram[k] in {w1,w2}) <= rel_bud_sum[i]
 */
#define MAX_REL_DIFF   4
#define MAX_REL_BUDGET 2

typedef struct {
    uint8_t  zp;                     /* zero-page address (ptr is zp, zp+1) */
    uint8_t  count;                  /* 0 = inactive/top; 1..MAX_PTR16_VALS = exact set */
    uint16_t addrs[MAX_PTR16_VALS];  /* sorted unique 16-bit base addresses */
} Ptr16Slot;

#define GHOST_PRE_START 0u
#define GHOST_NONE      0xFFFFu

typedef struct {
    Val      a, x, y, s;
    uint8_t  p_can0, p_can1;
    Val      ram[2048];
    /* Machine L NMI / $2002 side-condition tracking (docs/optimality.md sec 2):
     *   nmi_en:       bit 0 = can be disabled, bit 1 = can be enabled
     *   nmi_disabled: 1 iff EVERY path has disabled NMI in this handler
     *   vbl_cleared:  1 iff EVERY path read $2002 while NMI was disabled
     *                 since the last time NMI could have been enabled
     *   in_reset:     1 during reset routine, 0 inside NMI handler / idle loop
     */
    uint8_t  nmi_en;
    uint8_t  nmi_disabled;
    uint8_t  vbl_cleared;
    uint8_t  in_reset;
    uint8_t  nmi_inhibit;     /* 1 iff 1-instruction NMI inhibit holds on the NEXT instruction */
    uint8_t  reset_nmi_ever;  /* 1 iff NMI could ever have been enabled during reset */
    /* Controller port shift-register tracking (NESdev / crates/nes/specs/Ports.antt):
     *   port_strobe:  0 = strobe low, 1 = strobe high, 2 = unknown (top)
     *   port_bit[p]:  0..7 = exact next serial bit index (0=A,1=B,2=Select,3=Start,..),
     *                 8 = post-8th read, 255 = unknown (top)
     *   start_mode:   0 = Start NOT held on either port during this handler,
     *                 1 = arbitrary controller input (top)
     *   ghost_tick:   GHOST_NONE (0xFFFF) when unbounded,
     *                 GHOST_PRE_START (0) before first Start-held step,
     *                 1..N = lower bound on elapsed ticks since first Start-held step
     *                 (concretization: concrete_tick >= ghost_tick).
     */
    uint8_t  port_strobe;
    uint8_t  port_bit[2];
    uint8_t  start_mode;
    uint16_t ghost_tick;
    Provenance prov;
    /* Optional paired 16-bit pointer tracking for selected ZP pairs */
    uint8_t   ptr16_n;
    Ptr16Slot ptr16[MAX_PTR16_SLOTS];
    /* Optional generic 2-byte modular difference invariants: (ram[a] - ram[b]) mod 256 */
    uint8_t   rel_diff_n;
    uint16_t  rel_diff_a[MAX_REL_DIFF];
    uint16_t  rel_diff_b[MAX_REL_DIFF];
    Val       rel_diff[MAX_REL_DIFF];
    /* Optional generic linear resource conservation: ram[ctr] + count([lo..hi] in {w1,w2}) <= sum */
    uint8_t   rel_bud_n;
    uint16_t  rel_bud_ctr[MAX_REL_BUDGET];
    uint16_t  rel_bud_lo[MAX_REL_BUDGET];
    uint16_t  rel_bud_hi[MAX_REL_BUDGET];
    uint8_t   rel_bud_w1[MAX_REL_BUDGET];
    uint8_t   rel_bud_w2[MAX_REL_BUDGET];
    uint8_t   rel_bud_sum[MAX_REL_BUDGET]; /* 255 = top / unconstrained */
} AbsState;

/* Diagnostic / instrumentation flags emitted by a single abstract step. */
typedef struct {
    bool     illegal_op;
    bool     out_of_rom;
    bool     side_cond_fail;
    bool     unbounded_write;
    bool     stack_corrupt;
    bool     indirect_jmp;
    bool     unbounded_rts;
    bool     r1_pc_range;      /* R1: pc not in $8000..$FFFD */
    bool     r1_irq_clear;     /* R1: I flag (bit 2 of P) may be clear */
    bool     r1_brk;           /* R1: instruction is BRK */
    bool     r1_rmw_4016;      /* R1: memory RMW with effective address $4016 */
    bool     r1_dmc_enable;    /* DmcSilentAt: write to $4015 with bit 4 ($10) possibly set */
    bool     oam_dma_write;    /* Write to $4014 (adds 514 cycles to MIN_TICK_GAP budget) */
    bool     multi_s_stack;    /* Push or pull with non-constant stack pointer S */
    bool     dummy_read_reg;   /* Indexed dummy read landing on hardware register $2000..$7FFF */
    bool     rmw_on_reg;       /* Memory RMW targeting hardware register $2000..$7FFF */
    bool     nmi_enable_write; /* Clean single write enabling $2000 bit 7 = 1 */
    int      dispatch_targets; /* Number of targets emitted by table dispatch */
    bool     oracle_read;
    uint16_t oracle_addr;
    bool     ram_written;
    uint16_t write_min;
    uint16_t write_max;
    int      write_count;
    bool     ram_read;
    uint16_t read_min;
    uint16_t read_max;
    int      read_count;
    bool     nmi_re_enabled;
    bool     is_rti;
} StepDiag;

static inline bool abs_diag_has_error(const StepDiag *d) {
    return d->illegal_op || d->out_of_rom || d->side_cond_fail ||
           d->stack_corrupt || d->unbounded_write || d->unbounded_rts ||
           d->indirect_jmp || d->r1_pc_range || d->r1_irq_clear ||
           d->r1_brk || d->r1_rmw_4016 || d->r1_dmc_enable;
}

static inline void abs_diag_merge(StepDiag *dst, const StepDiag *src, bool copy_indirect_jmp) {
    if (!dst || !src) return;
    dst->illegal_op       |= src->illegal_op;
    dst->out_of_rom       |= src->out_of_rom;
    dst->side_cond_fail   |= src->side_cond_fail;
    dst->unbounded_write  |= src->unbounded_write;
    dst->stack_corrupt    |= src->stack_corrupt;
    if (copy_indirect_jmp) dst->indirect_jmp |= src->indirect_jmp;
    dst->unbounded_rts    |= src->unbounded_rts;
    dst->r1_pc_range      |= src->r1_pc_range;
    dst->r1_irq_clear     |= src->r1_irq_clear;
    dst->r1_brk           |= src->r1_brk;
    dst->r1_rmw_4016      |= src->r1_rmw_4016;
    dst->r1_dmc_enable    |= src->r1_dmc_enable;
    dst->oam_dma_write    |= src->oam_dma_write;
    dst->multi_s_stack    |= src->multi_s_stack;
    dst->dummy_read_reg   |= src->dummy_read_reg;
    dst->rmw_on_reg       |= src->rmw_on_reg;
    dst->nmi_enable_write |= src->nmi_enable_write;
    dst->oracle_read      |= src->oracle_read;
    if (src->oracle_read) dst->oracle_addr = src->oracle_addr;
    dst->nmi_re_enabled   |= src->nmi_re_enabled;
    dst->is_rti           |= src->is_rti;
}

static inline void prov_clear(Provenance *p) {
    p->reg_alias[0] = p->reg_alias[1] = p->reg_alias[2] = -1;
    p->reg_alias_off[0] = p->reg_alias_off[1] = p->reg_alias_off[2] = 0;
    p->nz_reg = -1;
    p->nz_ram = -1;
    p->cmp_reg = -1;
    p->cmp_lhs_ram = -1;
    p->cmp_lhs_off = 0;
    p->cmp_rhs_ram = -1;
    p->cmp_rhs_val = val_bot();
    p->and_ram = -1;
    p->and_mask = 0;
    p->bit_ram = -1;
    p->carry_ram = -1;
    p->carry_bit = 0;
    p->idx_alias_val_reg = -1;
    p->idx_alias_reg = -1;
    p->idx_alias_base = 0;
    p->idx_alias_zp = false;
    p->idx_guard_reg = -1;
    p->idx_guard_base = 0;
    p->idx_guard_zp = false;
    p->idx_guard_val = val_top();
    p->rom_val_reg = -1;
    p->rom_idx_reg = -1;
    p->rom_idx_ram = -1;
    p->rom_idx_ram_off = 0;
    p->rom_is_izy = false;
    p->rom_zp = 0;
    p->rom_base = 0;
    p->rom_mask = 0xFFu;
    p->rom_shift = 0;
    p->rom_add_off = 0;
    p->srom_val_ram = -1;
    p->srom_idx_ram = -1;
    p->srom_idx_ram_off = 0;
    p->srom_is_izy = false;
    p->srom_zp = 0;
    p->srom_base = 0;
    p->srom_mask = 0xFFu;
    p->srom_shift = 0;
    p->srom_add_off = 0;
    p->has_c_split = false;
    p->c_split_0 = val_bot();
    p->c_split_1 = val_bot();
    p->cmp_rhs_rom_idx_reg = -1;
    p->cmp_rhs_rom_idx_ram = -1;
    p->cmp_rhs_rom_base = 0;
    p->izy_alias_reg = -1;
    p->izy_alias_zp = 0;
    p->izy_alias_lo = 0;
    p->izy_alias_hi = 0;
    p->izy_alias_y_ram = -1;
    p->izy_guard_zp = -1;
    p->izy_guard_lo = 0;
    p->izy_guard_hi = 0;
    p->izy_guard_y_ram = -1;
    p->izy_guard_y_live = false;
    p->izy_guard_val = val_top();
}

static inline void abs_init_bot(AbsState *st) {
    memset(st, 0, sizeof(*st));
    st->nmi_disabled = 1;
    st->vbl_cleared = 1;
    st->port_strobe = 2;
    st->port_bit[0] = 255;
    st->port_bit[1] = 255;
    st->start_mode = 1;
    st->ghost_tick = GHOST_NONE;
    prov_clear(&st->prov);
}

static inline void abs_init_power_on(AbsState *st) {
    memset(st, 0, sizeof(*st));
    st->a = val_const(0);
    st->x = val_const(0);
    st->y = val_const(0);
    st->s = val_const(0xFDu);
    uint8_t p0 = FLAG_I | FLAG_U;
    st->p_can1 = p0;
    st->p_can0 = (uint8_t)~p0;
    for (int i = 0; i < 2048; i++) st->ram[i] = val_const(0);
    st->nmi_en = 1; /* disabled at power-on */
    st->nmi_disabled = 0;
    st->vbl_cleared = 0;
    st->in_reset = 1;
    st->nmi_inhibit = 0;
    st->reset_nmi_ever = 0;
    st->port_strobe = 2;
    st->port_bit[0] = 255;
    st->port_bit[1] = 255;
    st->start_mode = 1;
    st->ghost_tick = GHOST_NONE;
    prov_clear(&st->prov);
}

static inline bool abs_is_bot(const AbsState *st) {
    return val_is_bot(st->a);
}

/* Ptr16 helpers */
static inline void ptr16_invalidate_zp(AbsState *st, uint8_t zp) {
    for (int i = 0; i < st->ptr16_n; i++) {
        uint8_t p = st->ptr16[i].zp;
        if (zp == p || zp == (uint8_t)(p + 1u)) {
            st->ptr16[i] = st->ptr16[st->ptr16_n - 1];
            st->ptr16_n--;
            i--;
        }
    }
}

static inline Ptr16Slot *ptr16_find(AbsState *st, uint8_t zp) {
    for (int i = 0; i < st->ptr16_n; i++) {
        if (st->ptr16[i].zp == zp) return &st->ptr16[i];
    }
    return NULL;
}

static inline const Ptr16Slot *ptr16_find_const(const AbsState *st, uint8_t zp) {
    for (int i = 0; i < st->ptr16_n; i++) {
        if (st->ptr16[i].zp == zp) return &st->ptr16[i];
    }
    return NULL;
}

static inline bool ptr16_slot_add(Ptr16Slot *sl, uint16_t addr) {
    for (int i = 0; i < sl->count; i++) {
        if (sl->addrs[i] == addr) return true;
        if (sl->addrs[i] > addr) {
            if (sl->count >= MAX_PTR16_VALS) return false;
            memmove(&sl->addrs[i + 1], &sl->addrs[i], (size_t)(sl->count - i) * sizeof(uint16_t));
            sl->addrs[i] = addr;
            sl->count++;
            return true;
        }
    }
    if (sl->count >= MAX_PTR16_VALS) return false;
    sl->addrs[sl->count++] = addr;
    return true;
}

static inline void ptr16_set_const(AbsState *st, uint8_t zp, uint16_t addr) {
    Ptr16Slot *sl = ptr16_find(st, zp);
    if (!sl) {
        if (st->ptr16_n >= MAX_PTR16_SLOTS) return;
        sl = &st->ptr16[st->ptr16_n++];
        sl->zp = zp;
    }
    sl->count = 1;
    sl->addrs[0] = addr;
}

static inline bool ptr16_join_slots(Ptr16Slot *dst, const Ptr16Slot *src) {
    for (int i = 0; i < src->count; i++) {
        if (!ptr16_slot_add(dst, src->addrs[i])) return false;
    }
    return true;
}

static inline bool ptr16_slot_subset(const Ptr16Slot *a, const Ptr16Slot *b) {
    int j = 0;
    for (int i = 0; i < a->count; i++) {
        while (j < b->count && b->addrs[j] < a->addrs[i]) j++;
        if (j >= b->count || b->addrs[j] != a->addrs[i]) return false;
    }
    return true;
}

static inline void prov_join(Provenance *dst, const Provenance *src) {
    for (int r = 0; r < 3; r++) {
        if (dst->reg_alias[r] != src->reg_alias[r] ||
            (dst->reg_alias[r] != -1 && dst->reg_alias_off[r] != src->reg_alias_off[r])) {
            dst->reg_alias[r] = -1;
            dst->reg_alias_off[r] = 0;
        }
    }
    if (dst->nz_reg != src->nz_reg) dst->nz_reg = -1;
    if (dst->nz_ram != src->nz_ram) dst->nz_ram = -1;
    if (dst->cmp_reg != src->cmp_reg) {
        dst->cmp_reg = -1;
        dst->cmp_lhs_ram = -1;
        dst->cmp_lhs_off = 0;
        dst->cmp_rhs_ram = -1;
        dst->cmp_rhs_val = val_bot();
    } else if (dst->cmp_reg != -1) {
        if (dst->cmp_lhs_ram != src->cmp_lhs_ram ||
            (dst->cmp_lhs_ram != -1 && dst->cmp_lhs_off != src->cmp_lhs_off)) {
            dst->cmp_lhs_ram = -1;
            dst->cmp_lhs_off = 0;
        }
        if (dst->cmp_rhs_ram != src->cmp_rhs_ram) dst->cmp_rhs_ram = -1;
        dst->cmp_rhs_val = val_join(dst->cmp_rhs_val, src->cmp_rhs_val);
    }
    if (dst->and_ram != src->and_ram || dst->and_mask != src->and_mask) {
        dst->and_ram = -1;
        dst->and_mask = 0;
    }
    if (dst->bit_ram != src->bit_ram) dst->bit_ram = -1;
    if (dst->carry_ram != src->carry_ram || dst->carry_bit != src->carry_bit) {
        dst->carry_ram = -1;
        dst->carry_bit = 0;
    }
    if (dst->idx_alias_val_reg != src->idx_alias_val_reg ||
        dst->idx_alias_reg != src->idx_alias_reg ||
        dst->idx_alias_base != src->idx_alias_base ||
        dst->idx_alias_zp != src->idx_alias_zp) {
        dst->idx_alias_val_reg = -1;
        dst->idx_alias_reg = -1;
    }
    if (dst->idx_guard_reg != src->idx_guard_reg ||
        dst->idx_guard_base != src->idx_guard_base ||
        dst->idx_guard_zp != src->idx_guard_zp) {
        dst->idx_guard_reg = -1;
    } else if (dst->idx_guard_reg != -1) {
        dst->idx_guard_val = val_join(dst->idx_guard_val, src->idx_guard_val);
    }
    if (dst->rom_val_reg != src->rom_val_reg ||
        dst->rom_is_izy != src->rom_is_izy ||
        dst->rom_zp != src->rom_zp ||
        dst->rom_base != src->rom_base ||
        dst->rom_mask != src->rom_mask ||
        dst->rom_shift != src->rom_shift ||
        dst->rom_add_off != src->rom_add_off) {
        dst->rom_val_reg = -1;
        dst->rom_idx_reg = -1;
        dst->rom_idx_ram = -1;
        dst->rom_idx_ram_off = 0;
    } else {
        if (dst->rom_idx_reg != src->rom_idx_reg) dst->rom_idx_reg = -1;
        if (dst->rom_idx_ram != src->rom_idx_ram ||
            (dst->rom_idx_ram != -1 && dst->rom_idx_ram_off != src->rom_idx_ram_off)) {
            dst->rom_idx_ram = -1;
            dst->rom_idx_ram_off = 0;
        }
        if (dst->rom_idx_reg == -1 && dst->rom_idx_ram == -1) dst->rom_val_reg = -1;
    }
    if (dst->srom_val_ram != src->srom_val_ram ||
        dst->srom_idx_ram != src->srom_idx_ram ||
        dst->srom_idx_ram_off != src->srom_idx_ram_off ||
        dst->srom_is_izy != src->srom_is_izy ||
        dst->srom_zp != src->srom_zp ||
        dst->srom_base != src->srom_base ||
        dst->srom_mask != src->srom_mask ||
        dst->srom_shift != src->srom_shift ||
        dst->srom_add_off != src->srom_add_off) {
        dst->srom_val_ram = -1;
        dst->srom_idx_ram = -1;
        dst->srom_idx_ram_off = 0;
    }
    if (!dst->has_c_split || !src->has_c_split) {
        dst->has_c_split = false;
        dst->c_split_0 = val_bot();
        dst->c_split_1 = val_bot();
    } else {
        dst->c_split_0 = val_join(dst->c_split_0, src->c_split_0);
        dst->c_split_1 = val_join(dst->c_split_1, src->c_split_1);
    }
    if (dst->cmp_rhs_rom_idx_reg != src->cmp_rhs_rom_idx_reg ||
        dst->cmp_rhs_rom_base != src->cmp_rhs_rom_base) {
        dst->cmp_rhs_rom_idx_reg = -1;
        dst->cmp_rhs_rom_idx_ram = -1;
    } else if (dst->cmp_rhs_rom_idx_ram != src->cmp_rhs_rom_idx_ram) {
        dst->cmp_rhs_rom_idx_ram = -1;
    }
    if (dst->izy_alias_reg != src->izy_alias_reg ||
        dst->izy_alias_zp != src->izy_alias_zp ||
        dst->izy_alias_lo != src->izy_alias_lo ||
        dst->izy_alias_hi != src->izy_alias_hi ||
        dst->izy_alias_y_ram != src->izy_alias_y_ram) {
        dst->izy_alias_reg = -1;
    }
    if (dst->izy_guard_zp != src->izy_guard_zp ||
        dst->izy_guard_lo != src->izy_guard_lo ||
        dst->izy_guard_hi != src->izy_guard_hi ||
        dst->izy_guard_y_live != src->izy_guard_y_live) {
        dst->izy_guard_zp = -1;
        dst->izy_guard_y_live = false;
    } else if (dst->izy_guard_zp >= 0) {
        dst->izy_guard_val = val_join(dst->izy_guard_val, src->izy_guard_val);
        if (dst->izy_guard_y_ram != src->izy_guard_y_ram) dst->izy_guard_y_ram = -1;
    }
}

static inline bool prov_subset(const Provenance *a, const Provenance *b) {
    for (int r = 0; r < 3; r++) {
        if (b->reg_alias[r] != -1 &&
            (a->reg_alias[r] != b->reg_alias[r] || a->reg_alias_off[r] != b->reg_alias_off[r]))
            return false;
    }
    if (b->nz_reg != -1 && a->nz_reg != b->nz_reg) return false;
    if (b->nz_ram != -1 && a->nz_ram != b->nz_ram) return false;
    if (b->cmp_reg != -1) {
        if (a->cmp_reg != b->cmp_reg) return false;
        if (b->cmp_lhs_ram != -1 &&
            (a->cmp_lhs_ram != b->cmp_lhs_ram || a->cmp_lhs_off != b->cmp_lhs_off))
            return false;
        if (b->cmp_rhs_ram != -1 && a->cmp_rhs_ram != b->cmp_rhs_ram) return false;
        if (!val_subset(a->cmp_rhs_val, b->cmp_rhs_val)) return false;
    }
    if (b->and_ram != -1 && (a->and_ram != b->and_ram || a->and_mask != b->and_mask)) return false;
    if (b->bit_ram != -1 && a->bit_ram != b->bit_ram) return false;
    if (b->carry_ram != -1 && (a->carry_ram != b->carry_ram || a->carry_bit != b->carry_bit)) return false;
    if (b->idx_alias_val_reg != -1) {
        if (a->idx_alias_val_reg != b->idx_alias_val_reg ||
            a->idx_alias_reg != b->idx_alias_reg ||
            a->idx_alias_base != b->idx_alias_base ||
            a->idx_alias_zp != b->idx_alias_zp) return false;
    }
    if (b->idx_guard_reg != -1) {
        if (a->idx_guard_reg != b->idx_guard_reg ||
            a->idx_guard_base != b->idx_guard_base ||
            a->idx_guard_zp != b->idx_guard_zp ||
            !val_subset(a->idx_guard_val, b->idx_guard_val)) return false;
    }
    if (b->rom_val_reg != -1) {
        if (a->rom_val_reg != b->rom_val_reg ||
            a->rom_is_izy != b->rom_is_izy ||
            a->rom_zp != b->rom_zp ||
            a->rom_base != b->rom_base ||
            a->rom_mask != b->rom_mask ||
            a->rom_shift != b->rom_shift ||
            a->rom_add_off != b->rom_add_off) return false;
        if (b->rom_idx_reg != -1 && a->rom_idx_reg != b->rom_idx_reg) return false;
        if (b->rom_idx_ram != -1 &&
            (a->rom_idx_ram != b->rom_idx_ram || a->rom_idx_ram_off != b->rom_idx_ram_off))
            return false;
    }
    if (b->srom_val_ram != -1) {
        if (a->srom_val_ram != b->srom_val_ram ||
            a->srom_idx_ram != b->srom_idx_ram ||
            a->srom_idx_ram_off != b->srom_idx_ram_off ||
            a->srom_is_izy != b->srom_is_izy ||
            a->srom_zp != b->srom_zp ||
            a->srom_base != b->srom_base ||
            a->srom_mask != b->srom_mask ||
            a->srom_shift != b->srom_shift ||
            a->srom_add_off != b->srom_add_off) return false;
    }
    if (b->has_c_split) {
        if (!a->has_c_split ||
            !val_subset(a->c_split_0, b->c_split_0) ||
            !val_subset(a->c_split_1, b->c_split_1)) return false;
    }
    if (b->cmp_rhs_rom_idx_reg != -1) {
        if (a->cmp_rhs_rom_idx_reg != b->cmp_rhs_rom_idx_reg ||
            a->cmp_rhs_rom_base != b->cmp_rhs_rom_base) return false;
        if (b->cmp_rhs_rom_idx_ram != -1 && a->cmp_rhs_rom_idx_ram != b->cmp_rhs_rom_idx_ram)
            return false;
    }
    if (b->izy_alias_reg != -1) {
        if (a->izy_alias_reg != b->izy_alias_reg ||
            a->izy_alias_zp != b->izy_alias_zp ||
            a->izy_alias_lo != b->izy_alias_lo ||
            a->izy_alias_hi != b->izy_alias_hi ||
            a->izy_alias_y_ram != b->izy_alias_y_ram) return false;
    }
    if (b->izy_guard_zp >= 0) {
        if (a->izy_guard_zp != b->izy_guard_zp ||
            a->izy_guard_lo != b->izy_guard_lo ||
            a->izy_guard_hi != b->izy_guard_hi ||
            a->izy_guard_y_live != b->izy_guard_y_live ||
            !val_subset(a->izy_guard_val, b->izy_guard_val)) return false;
        if (b->izy_guard_y_ram != -1 && a->izy_guard_y_ram != b->izy_guard_y_ram) return false;
    }
    return true;
}

/* Returns true iff dst changed. */
static inline bool abs_join(AbsState *dst, const AbsState *src) {
    if (abs_is_bot(src)) return false;
    if (abs_is_bot(dst)) {
        *dst = *src;
        return true;
    }
    bool changed = false;
    Val na = val_join(dst->a, src->a); if (!val_eq(na, dst->a)) { dst->a = na; changed = true; }
    Val nx = val_join(dst->x, src->x); if (!val_eq(nx, dst->x)) { dst->x = nx; changed = true; }
    Val ny = val_join(dst->y, src->y); if (!val_eq(ny, dst->y)) { dst->y = ny; changed = true; }
    Val ns = val_join(dst->s, src->s); if (!val_eq(ns, dst->s)) { dst->s = ns; changed = true; }
    uint8_t nc0 = (uint8_t)(dst->p_can0 | src->p_can0);
    uint8_t nc1 = (uint8_t)(dst->p_can1 | src->p_can1);
    if (nc0 != dst->p_can0 || nc1 != dst->p_can1) {
        dst->p_can0 = nc0; dst->p_can1 = nc1; changed = true;
    }
    for (int i = 0; i < 2048; i++) {
        uint64_t w0 = dst->ram[i].w[0] | src->ram[i].w[0];
        uint64_t w1 = dst->ram[i].w[1] | src->ram[i].w[1];
        uint64_t w2 = dst->ram[i].w[2] | src->ram[i].w[2];
        uint64_t w3 = dst->ram[i].w[3] | src->ram[i].w[3];
        if (w0 != dst->ram[i].w[0] || w1 != dst->ram[i].w[1] ||
            w2 != dst->ram[i].w[2] || w3 != dst->ram[i].w[3]) {
            dst->ram[i].w[0] = w0;
            dst->ram[i].w[1] = w1;
            dst->ram[i].w[2] = w2;
            dst->ram[i].w[3] = w3;
            changed = true;
        }
    }
    uint8_t nen = (uint8_t)(dst->nmi_en | src->nmi_en);
    uint8_t ndis = (uint8_t)(dst->nmi_disabled & src->nmi_disabled);
    uint8_t vclr = (uint8_t)(dst->vbl_cleared & src->vbl_cleared);
    uint8_t inr  = (uint8_t)(dst->in_reset | src->in_reset);
    uint8_t ninh = (uint8_t)(dst->nmi_inhibit & src->nmi_inhibit);
    uint8_t rnev = (uint8_t)(dst->reset_nmi_ever | src->reset_nmi_ever);
    uint8_t nstr = (dst->port_strobe == src->port_strobe) ? dst->port_strobe : 2u;
    uint8_t npb0 = (dst->port_bit[0] == src->port_bit[0]) ? dst->port_bit[0] : 255u;
    uint8_t npb1 = (dst->port_bit[1] == src->port_bit[1]) ? dst->port_bit[1] : 255u;
    uint8_t nsm  = (uint8_t)(dst->start_mode | src->start_mode);
    uint16_t ngh = dst->ghost_tick;
    if (dst->ghost_tick != src->ghost_tick) {
        if (dst->ghost_tick == GHOST_NONE || src->ghost_tick == GHOST_NONE)
            ngh = GHOST_NONE;
        else
            ngh = (dst->ghost_tick < src->ghost_tick) ? dst->ghost_tick : src->ghost_tick;
    }
    if (nen != dst->nmi_en || ndis != dst->nmi_disabled ||
        vclr != dst->vbl_cleared || inr != dst->in_reset ||
        ninh != dst->nmi_inhibit || rnev != dst->reset_nmi_ever ||
        nstr != dst->port_strobe || npb0 != dst->port_bit[0] ||
        npb1 != dst->port_bit[1] || nsm != dst->start_mode ||
        ngh != dst->ghost_tick) {
        dst->nmi_en = nen; dst->nmi_disabled = ndis;
        dst->vbl_cleared = vclr; dst->in_reset = inr;
        dst->nmi_inhibit = ninh; dst->reset_nmi_ever = rnev;
        dst->port_strobe = nstr;
        dst->port_bit[0] = npb0; dst->port_bit[1] = npb1;
        dst->start_mode = nsm; dst->ghost_tick = ngh;
        changed = true;
    }
    Provenance old_prov = dst->prov;
    prov_join(&dst->prov, &src->prov);
    if (memcmp(&old_prov, &dst->prov, sizeof(Provenance)) != 0) changed = true;

    /* Join ptr16 slots: keep only zp slots present in BOTH and whose union fits */
    for (int i = 0; i < dst->ptr16_n; i++) {
        const Ptr16Slot *ss = ptr16_find_const(src, dst->ptr16[i].zp);
        if (!ss) {
            dst->ptr16[i] = dst->ptr16[dst->ptr16_n - 1];
            dst->ptr16_n--;
            i--;
            changed = true;
        } else {
            uint8_t old_cnt = dst->ptr16[i].count;
            if (!ptr16_join_slots(&dst->ptr16[i], ss)) {
                dst->ptr16[i] = dst->ptr16[dst->ptr16_n - 1];
                dst->ptr16_n--;
                i--;
                changed = true;
            } else if (dst->ptr16[i].count != old_cnt) {
                changed = true;
            }
        }
    }
    /* Join RelDiff & RelBudget */
    if (dst->rel_diff_n == src->rel_diff_n) {
        for (int i = 0; i < dst->rel_diff_n; i++) {
            if (dst->rel_diff_a[i] == src->rel_diff_a[i] &&
                dst->rel_diff_b[i] == src->rel_diff_b[i]) {
                Val nd = val_join(dst->rel_diff[i], src->rel_diff[i]);
                if (!val_eq(nd, dst->rel_diff[i])) { dst->rel_diff[i] = nd; changed = true; }
            } else if (!val_is_top(dst->rel_diff[i])) {
                dst->rel_diff[i] = val_top(); changed = true;
            }
        }
    } else if (dst->rel_diff_n != 0) {
        dst->rel_diff_n = 0; changed = true;
    }
    if (dst->rel_bud_n == src->rel_bud_n) {
        for (int i = 0; i < dst->rel_bud_n; i++) {
            if (dst->rel_bud_ctr[i] == src->rel_bud_ctr[i] &&
                dst->rel_bud_lo[i] == src->rel_bud_lo[i] &&
                dst->rel_bud_hi[i] == src->rel_bud_hi[i] &&
                dst->rel_bud_w1[i] == src->rel_bud_w1[i] &&
                dst->rel_bud_w2[i] == src->rel_bud_w2[i]) {
                uint8_t ns = (dst->rel_bud_sum[i] > src->rel_bud_sum[i])
                             ? dst->rel_bud_sum[i] : src->rel_bud_sum[i];
                if (ns != dst->rel_bud_sum[i]) { dst->rel_bud_sum[i] = ns; changed = true; }
            } else if (dst->rel_bud_sum[i] != 255u) {
                dst->rel_bud_sum[i] = 255u; changed = true;
            }
        }
    } else if (dst->rel_bud_n != 0) {
        dst->rel_bud_n = 0; changed = true;
    }
    return changed;
}

static inline bool abs_subset(const AbsState *a, const AbsState *b) {
    if (abs_is_bot(a)) return true;
    if (abs_is_bot(b)) return false;
    if (!val_subset(a->a, b->a) || !val_subset(a->x, b->x) ||
        !val_subset(a->y, b->y) || !val_subset(a->s, b->s)) return false;
    if ((a->p_can0 & (uint8_t)~b->p_can0) != 0 ||
        (a->p_can1 & (uint8_t)~b->p_can1) != 0) return false;
    for (int i = 0; i < 2048; i++) {
        if (!val_subset(a->ram[i], b->ram[i])) return false;
    }
    if ((a->nmi_en & (uint8_t)~b->nmi_en) != 0) return false;
    if (b->nmi_disabled && !a->nmi_disabled) return false;
    if (b->vbl_cleared && !a->vbl_cleared) return false;
    if (a->in_reset && !b->in_reset) return false;
    if (b->nmi_inhibit && !a->nmi_inhibit) return false;
    if (a->reset_nmi_ever && !b->reset_nmi_ever) return false;
    if (b->port_strobe != 2u && a->port_strobe != b->port_strobe) return false;
    if (b->port_bit[0] != 255u && a->port_bit[0] != b->port_bit[0]) return false;
    if (b->port_bit[1] != 255u && a->port_bit[1] != b->port_bit[1]) return false;
    if (a->start_mode && !b->start_mode) return false;
    if (a->ghost_tick == GHOST_NONE || b->ghost_tick == GHOST_NONE) {
        if (a->ghost_tick != b->ghost_tick) return false;
    } else {
        /* γ(g) = {concrete >= g}: γ(a.g) ⊆ γ(b.g) iff a.g >= b.g */
        if (a->ghost_tick < b->ghost_tick) return false;
    }
    if (!prov_subset(&a->prov, &b->prov)) return false;
    for (int i = 0; i < b->ptr16_n; i++) {
        const Ptr16Slot *sa = ptr16_find_const(a, b->ptr16[i].zp);
        if (!sa || !ptr16_slot_subset(sa, &b->ptr16[i])) return false;
    }
    for (int i = 0; i < b->rel_diff_n; i++) {
        if (val_is_top(b->rel_diff[i])) continue;
        if (i >= a->rel_diff_n ||
            a->rel_diff_a[i] != b->rel_diff_a[i] ||
            a->rel_diff_b[i] != b->rel_diff_b[i] ||
            !val_subset(a->rel_diff[i], b->rel_diff[i])) return false;
    }
    for (int i = 0; i < b->rel_bud_n; i++) {
        if (b->rel_bud_sum[i] == 255u) continue;
        if (i >= a->rel_bud_n ||
            a->rel_bud_ctr[i] != b->rel_bud_ctr[i] ||
            a->rel_bud_lo[i] != b->rel_bud_lo[i] ||
            a->rel_bud_hi[i] != b->rel_bud_hi[i] ||
            a->rel_bud_w1[i] != b->rel_bud_w1[i] ||
            a->rel_bud_w2[i] != b->rel_bud_w2[i] ||
            a->rel_bud_sum[i] > b->rel_bud_sum[i]) return false;
    }
    return true;
}

/* Provenance invalidation helpers */
static inline void prov_kill_reg(Provenance *p, int reg) {
    if (reg >= 0 && reg < 3) { p->reg_alias[reg] = -1; p->reg_alias_off[reg] = 0; }
    if (p->nz_reg == reg) p->nz_reg = -1;
    if (p->cmp_reg == reg) { p->cmp_reg = -1; p->cmp_lhs_ram = -1; p->cmp_rhs_ram = -1; }
    if (p->idx_alias_val_reg == reg || p->idx_alias_reg == reg) {
        p->idx_alias_val_reg = -1;
        p->idx_alias_reg = -1;
    }
    if (p->idx_guard_reg == reg) {
        p->idx_guard_reg = -1;
    }
    if (p->rom_val_reg == reg) p->rom_val_reg = -1;
    if (p->rom_idx_reg == reg) p->rom_idx_reg = -1;
    if (p->rom_val_reg == -1 || (p->rom_idx_reg == -1 && p->rom_idx_ram == -1)) {
        p->rom_val_reg = -1;
        p->rom_idx_reg = -1;
        p->rom_idx_ram = -1;
        p->rom_idx_ram_off = 0;
    }
    if (reg == REG_A) p->has_c_split = false;
    if (p->cmp_rhs_rom_idx_reg == reg) {
        p->cmp_rhs_rom_idx_reg = -1;
        p->cmp_rhs_rom_idx_ram = -1;
    }
    if (p->izy_alias_reg == reg || reg == REG_Y) {
        p->izy_alias_reg = -1;
    }
    if (reg == REG_Y && p->izy_guard_zp >= 0) {
        p->izy_guard_y_live = false;
        if (p->izy_guard_y_ram == -1) p->izy_guard_zp = -1;
    }
}

static inline void prov_kill_ram(Provenance *p, uint16_t ram_addr) {
    int16_t a = (int16_t)(ram_addr & 0x07FFu);
    for (int r = 0; r < 3; r++) if (p->reg_alias[r] == a) { p->reg_alias[r] = -1; p->reg_alias_off[r] = 0; }
    if (p->nz_ram == a) p->nz_ram = -1;
    if (p->cmp_lhs_ram == a) p->cmp_lhs_ram = -1;
    if (p->cmp_rhs_ram == a) p->cmp_rhs_ram = -1;
    if (p->and_ram == a) p->and_ram = -1;
    if (p->bit_ram == a) p->bit_ram = -1;
    if (p->carry_ram == a) p->carry_ram = -1;
    if (p->rom_idx_ram == a) { p->rom_idx_ram = -1; p->rom_idx_ram_off = 0; }
    if (p->cmp_rhs_rom_idx_ram == a) p->cmp_rhs_rom_idx_ram = -1;
    if (p->rom_val_reg != -1 &&
        ((p->rom_is_izy && (a == p->rom_zp || a == (uint8_t)(p->rom_zp + 1u))) ||
         (p->rom_idx_reg == -1 && p->rom_idx_ram == -1))) {
        p->rom_val_reg = -1;
        p->rom_idx_reg = -1;
        p->rom_idx_ram = -1;
        p->rom_idx_ram_off = 0;
    }
    if (p->srom_val_ram != -1 &&
        (a == p->srom_val_ram || a == p->srom_idx_ram ||
         (p->srom_is_izy && (a == p->srom_zp || a == (uint8_t)(p->srom_zp + 1u))))) {
        p->srom_val_ram = -1;
        p->srom_idx_ram = -1;
        p->srom_idx_ram_off = 0;
    }
    if (p->idx_alias_val_reg != -1) {
        /* Soundly invalidate if write could overlap indexed array */
        uint16_t b = p->idx_alias_base;
        if (p->idx_alias_zp ? (a < 256) : (((uint16_t)a - (b & 0x07FFu)) & 0x07FFu) < 256u) {
            p->idx_alias_val_reg = -1;
            p->idx_alias_reg = -1;
        }
    }
    if (p->idx_guard_reg != -1) {
        uint16_t b = p->idx_guard_base;
        if (p->idx_guard_zp ? (a < 256) : (((uint16_t)a - (b & 0x07FFu)) & 0x07FFu) < 256u) {
            p->idx_guard_reg = -1;
        }
    }
    if (p->izy_alias_reg != -1) {
        uint16_t u = (uint16_t)a;
        if (u == p->izy_alias_zp || u == (uint8_t)(p->izy_alias_zp + 1u) ||
            a == p->izy_alias_y_ram ||
            (u >= p->izy_alias_lo && u <= p->izy_alias_hi)) {
            p->izy_alias_reg = -1;
        }
    }
    if (p->izy_guard_zp >= 0) {
        uint16_t u = (uint16_t)a;
        if (u == (uint16_t)p->izy_guard_zp || u == (uint8_t)(p->izy_guard_zp + 1u) ||
            (u >= p->izy_guard_lo && u <= p->izy_guard_hi)) {
            p->izy_guard_zp = -1;
            p->izy_guard_y_live = false;
        } else if (a == p->izy_guard_y_ram) {
            p->izy_guard_y_ram = -1;
            if (!p->izy_guard_y_live) p->izy_guard_zp = -1;
        }
    }
}

static inline void prov_kill_flags_nz(Provenance *p) {
    p->nz_reg = -1;
    p->nz_ram = -1;
    p->cmp_reg = -1;
    p->cmp_lhs_ram = -1;
    p->cmp_rhs_ram = -1;
    p->and_ram = -1;
    p->bit_ram = -1;
    p->cmp_rhs_rom_idx_reg = -1;
    p->cmp_rhs_rom_idx_ram = -1;
}

static inline void prov_kill_flag_c(Provenance *p) {
    p->cmp_reg = -1;
    p->cmp_lhs_ram = -1;
    p->cmp_rhs_ram = -1;
    p->carry_ram = -1;
    p->has_c_split = false;
    p->cmp_rhs_rom_idx_reg = -1;
    p->cmp_rhs_rom_idx_ram = -1;
}

static inline void prov_kill_flag_v(Provenance *p) {
    p->bit_ram = -1;
}

/* Flag helpers */
static inline void abs_set_flag(AbsState *st, uint8_t mask, bool can0, bool can1) {
    if (can0) st->p_can0 |= mask; else st->p_can0 &= (uint8_t)~mask;
    if (can1) st->p_can1 |= mask; else st->p_can1 &= (uint8_t)~mask;
}

static inline void abs_set_nz(AbsState *st, Val v) {
    bool z1 = val_has(v, 0);
    bool z0 = !val_is_bot(v) && !(v.w[0] == 1ULL && (v.w[1] | v.w[2] | v.w[3]) == 0);
    bool n0 = (v.w[0] | v.w[1]) != 0;
    bool n1 = (v.w[2] | v.w[3]) != 0;
    abs_set_flag(st, FLAG_Z, z0, z1);
    abs_set_flag(st, FLAG_N, n0, n1);
}

static inline Val *abs_reg_ptr(AbsState *st, int reg) {
    if (reg == REG_A) return &st->a;
    if (reg == REG_X) return &st->x;
    return &st->y;
}

/* Standard NES controller byte sets (https://www.nesdev.org/wiki/Standard_controller,
 * matching crates/nes/specs/MemoryMap.antt read_joy_val):
 * bits 5..7 = open bus (arbitrary), bits 1..4 = 0, bit 0 = serial pad bit. */
static inline Val val_joy_bit0_0(void) {
    Val v = { { 0x0000000100000001ULL, 0x0000000100000001ULL,
                0x0000000100000001ULL, 0x0000000100000001ULL } };
    return v;
}

static inline Val val_joy_bit0_any(void) {
    Val v = { { 0x0000000300000003ULL, 0x0000000300000003ULL,
                0x0000000300000003ULL, 0x0000000300000003ULL } };
    return v;
}

/* Concrete single-address read in L */
static inline Val abs_read_addr(AbsState *st, const NromRom *rom, uint16_t addr,
                                bool is_single_addr, StepDiag *diag) {
    if (addr < 0x2000u) {
        uint16_t r = addr & 0x07FFu;
        if (diag) {
            if (!diag->ram_read) { diag->ram_read = true; diag->read_min = diag->read_max = r; }
            else { if (r < diag->read_min) diag->read_min = r; if (r > diag->read_max) diag->read_max = r; }
            diag->read_count++;
        }
        return st->ram[r];
    }
    if (addr >= 0x8000u) {
        return val_const(nrom_read(rom, addr));
    }
    if (addr >= 0x2000u && addr < 0x4000u && (addr & 7u) == 2u) {
        /* $2002 read: clears VBL if MUST-read while NMI is MUST-disabled */
        if (is_single_addr && st->nmi_en == 1) {
            st->vbl_cleared = 1;
        }
    }
    if (diag) {
        diag->oracle_read = true;
        diag->oracle_addr = addr;
    }
    if (addr == 0x4016u || addr == 0x4017u) {
        int p = (int)(addr - 0x4016u);
        uint8_t cur_bit = 255u;
        if (st->port_strobe == 1u) {
            st->port_bit[p] = 0u;
            cur_bit = 0u;
        } else if (st->port_strobe == 0u && is_single_addr) {
            cur_bit = st->port_bit[p];
            if (cur_bit < 8u) st->port_bit[p] = (uint8_t)(cur_bit + 1u);
        } else {
            st->port_bit[p] = 255u;
            cur_bit = 255u;
        }
        if (st->start_mode == 0u) {
            /* Start (bit 3 in serial order: A=0,B=1,Select=2,Start=3) MUST be 0 */
            if (st->port_strobe == 0u && is_single_addr && cur_bit == 3u) {
                return val_joy_bit0_0();
            }
            return val_joy_bit0_any();
        }
        return val_top();
    }
    /* Non-RAM/ROM reads (PPU, APU, open bus) return arbitrary byte */
    return val_top();
}

/* Unfixed dummy read emitted by indexed modes (MAbx/MAby/MIzy in cpu-Bus.antt).
 * Only hardware register addresses ($2000..$7FFF) have bus side effects. */
static inline void abs_dummy_read_addr(AbsState *st, const NromRom *rom, uint16_t addr,
                                       bool is_single_addr, StepDiag *diag) {
    if (addr >= 0x2000u && addr < 0x8000u) {
        if (diag) diag->dummy_read_reg = true;
        (void)abs_read_addr(st, rom, addr, is_single_addr, diag);
    }
}

/* Compute exact [lo..hi] RAM bounds for ($zp),Y if all possible targets lie in RAM (< $2000). */
static inline bool abs_izy_ram_bounds(const AbsState *st, uint8_t zp,
                                      uint16_t *lo_out, uint16_t *hi_out) {
    Val yv = st->y;
    if (val_is_bot(yv)) return false;
    uint16_t lo = 0xFFFFu, hi = 0;
    const Ptr16Slot *ps = ptr16_find_const(st, zp);
    if (ps && ps->count > 0) {
        for (int pi = 0; pi < ps->count; pi++) {
            uint16_t base = ps->addrs[pi];
            for (int iy = 0; iy < 4; iy++) {
                uint64_t my = yv.w[iy];
                while (my) {
                    int by = __builtin_ctzll(my); my &= my - 1;
                    uint16_t a = (uint16_t)(base + (uint8_t)((iy << 6) | by));
                    if (a >= 0x2000u) return false;
                    uint16_t r = a & 0x07FFu;
                    if (r < lo) lo = r;
                    if (r > hi) hi = r;
                }
            }
        }
        *lo_out = lo; *hi_out = hi;
        return lo <= hi;
    }
    Val vlo = st->ram[zp], vhi = st->ram[(uint8_t)(zp + 1u)];
    if (val_is_bot(vlo) || val_is_bot(vhi)) return false;
    if (val_max(vhi) >= 0x1Fu) return false; /* hi+carry could reach >= $2000 */
    uint8_t ymin = val_min(yv), ymax = val_max(yv);
    uint8_t lmin = val_min(vlo), lmax = val_max(vlo);
    for (int ih = 0; ih < 4; ih++) {
        uint64_t mh = vhi.w[ih];
        while (mh) {
            int bh = __builtin_ctzll(mh); mh &= mh - 1;
            uint16_t h = (uint16_t)((ih << 6) | bh);
            uint16_t a_min = (uint16_t)((h << 8) + lmin + ymin);
            uint16_t a_max = (uint16_t)((h << 8) + lmax + ymax);
            if (a_max >= 0x2000u) return false;
            /* Conservative exact range within 2 KiB RAM mirror */
            if ((a_min & 0xF800u) != (a_max & 0xF800u)) {
                lo = 0; hi = 0x07FFu;
            } else {
                uint16_t r0 = a_min & 0x07FFu, r1 = a_max & 0x07FFu;
                if (r0 < lo) lo = r0;
                if (r1 > hi) hi = r1;
            }
        }
    }
    *lo_out = lo; *hi_out = hi;
    return lo <= hi;
}

static inline Val abs_rel_watch_mask(uint8_t w1, uint8_t w2) {
    Val m = val_bot();
    val_set(&m, w1);
    val_set(&m, w2);
    return m;
}

/* Initialize RelDiff and RelBudget values soundly from current st->ram. */
static inline void abs_rel_init_values(AbsState *st) {
    for (int i = 0; i < st->rel_diff_n; i++) {
        uint16_t a = st->rel_diff_a[i] & 0x07FFu;
        uint16_t b = st->rel_diff_b[i] & 0x07FFu;
        st->rel_diff_a[i] = a;
        st->rel_diff_b[i] = b;
        st->rel_diff[i] = val_sub_mod(st->ram[a], st->ram[b]);
    }
    for (int i = 0; i < st->rel_bud_n; i++) {
        uint16_t ctr = st->rel_bud_ctr[i] & 0x07FFu;
        uint16_t lo  = st->rel_bud_lo[i] & 0x07FFu;
        uint16_t hi  = st->rel_bud_hi[i] & 0x07FFu;
        st->rel_bud_ctr[i] = ctr;
        st->rel_bud_lo[i] = lo;
        st->rel_bud_hi[i] = hi;
        if (val_is_bot(st->ram[ctr]) || lo > hi || (ctr >= lo && ctr <= hi)) {
            st->rel_bud_sum[i] = 255u;
            continue;
        }
        int sum = (int)val_max(st->ram[ctr]);
        uint8_t w1 = st->rel_bud_w1[i], w2 = st->rel_bud_w2[i];
        for (uint16_t k = lo; k <= hi && sum < 255; k++) {
            if (val_has(st->ram[k], w1) || val_has(st->ram[k], w2)) sum++;
        }
        st->rel_bud_sum[i] = (sum < 255) ? (uint8_t)sum : 255u;
    }
}

/* Sound reduction of RAM and relational invariants; returns false iff state becomes bottom. */
static inline bool abs_reduce_rel(AbsState *st) {
    for (int i = 0; i < st->rel_diff_n; i++) {
        uint16_t a = st->rel_diff_a[i], b = st->rel_diff_b[i];
        Val ra = st->ram[a], rb = st->ram[b], rd = st->rel_diff[i];
        Val na = val_meet(ra, val_add_mod(rb, rd));
        if (val_is_bot(na)) return false;
        Val nb = val_meet(rb, val_sub_mod(na, rd));
        if (val_is_bot(nb)) return false;
        Val nd = val_meet(rd, val_sub_mod(na, nb));
        if (val_is_bot(nd)) return false;
        st->ram[a] = na;
        st->ram[b] = nb;
        st->rel_diff[i] = nd;
        /* Keep any register aliased to a or b tightened too */
        for (int r = 0; r < 3; r++) {
            if (st->prov.reg_alias[r] == (int16_t)a) {
                Val *rp = abs_reg_ptr(st, r);
                *rp = val_meet(*rp, val_rotl(na, st->prov.reg_alias_off[r]));
                if (val_is_bot(*rp)) return false;
            } else if (st->prov.reg_alias[r] == (int16_t)b) {
                Val *rp = abs_reg_ptr(st, r);
                *rp = val_meet(*rp, val_rotl(nb, st->prov.reg_alias_off[r]));
                if (val_is_bot(*rp)) return false;
            }
        }
    }
    for (int i = 0; i < st->rel_bud_n; i++) {
        uint8_t sum = st->rel_bud_sum[i];
        if (sum >= 255u) continue;
        uint16_t ctr = st->rel_bud_ctr[i];
        uint16_t lo  = st->rel_bud_lo[i], hi = st->rel_bud_hi[i];
        Val wmask = abs_rel_watch_mask(st->rel_bud_w1[i], st->rel_bud_w2[i]);
        /* Count concrete cells guaranteed to hold a watched value */
        int must_cnt = 0;
        if (st->prov.izy_guard_zp >= 0 && st->prov.izy_guard_y_live &&
            st->prov.izy_guard_lo >= lo && st->prov.izy_guard_hi <= hi &&
            !val_is_bot(st->prov.izy_guard_val) &&
            val_subset(st->prov.izy_guard_val, wmask)) {
            must_cnt = 1;
        }
        if (must_cnt == 0 && st->prov.idx_guard_reg != -1 &&
            !val_is_bot(st->prov.idx_guard_val) &&
            val_subset(st->prov.idx_guard_val, wmask)) {
            Val idxv = *abs_reg_ptr(st, st->prov.idx_guard_reg);
            if (!val_is_bot(idxv)) {
                bool all_in = true;
                for (int w = 0; w < 4 && all_in; w++) {
                    uint64_t m = idxv.w[w];
                    while (m) {
                        int b = __builtin_ctzll(m); m &= m - 1;
                        uint8_t iv = (uint8_t)((w << 6) | b);
                        uint16_t a = st->prov.idx_guard_zp
                                     ? (uint8_t)(st->prov.idx_guard_base + iv)
                                     : (uint16_t)(st->prov.idx_guard_base + iv);
                        if (a >= 0x2000u || (a & 0x07FFu) < lo || (a & 0x07FFu) > hi) {
                            all_in = false; break;
                        }
                    }
                }
                if (all_in) must_cnt = 1;
            }
        }
        if (must_cnt == 0) {
            /* Also check concrete cells refined by nz_ram / cmp_lhs_ram / reg_alias */
            int16_t cands[5] = {
                st->prov.nz_ram, st->prov.cmp_lhs_ram,
                st->prov.reg_alias[0], st->prov.reg_alias[1], st->prov.reg_alias[2]
            };
            for (int c = 0; c < 5; c++) {
                if (cands[c] >= (int16_t)lo && cands[c] <= (int16_t)hi &&
                    !val_is_bot(st->ram[cands[c]]) &&
                    val_subset(st->ram[cands[c]], wmask)) {
                    must_cnt = 1; break;
                }
            }
        }
        if (must_cnt > (int)sum) return false;
        uint8_t max_ctr = (uint8_t)((int)sum - must_cnt);
        st->ram[ctr] = val_meet(st->ram[ctr], val_range(0, max_ctr));
        if (val_is_bot(st->ram[ctr])) return false;
        for (int r = 0; r < 3; r++) {
            if (st->prov.reg_alias[r] == (int16_t)ctr) {
                Val *rp = abs_reg_ptr(st, r);
                *rp = val_meet(*rp, val_rotl(st->ram[ctr], st->prov.reg_alias_off[r]));
                if (val_is_bot(*rp)) return false;
            }
        }
    }
    return true;
}

/* Sound per-instruction RelBudget update after a multi-address weak write. */
static inline void abs_rel_budget_after_weak(AbsState *st,
                                             const bool touched_ctr[MAX_REL_BUDGET],
                                             const bool touched_reg[MAX_REL_BUDGET],
                                             const bool all_in_reg[MAX_REL_BUDGET],
                                             const bool used_guard[MAX_REL_BUDGET],
                                             Val v,
                                             const Val old_ctr[MAX_REL_BUDGET]) {
    for (int i = 0; i < st->rel_bud_n; i++) {
        if (st->rel_bud_sum[i] >= 255u) continue;
        bool new_can_w = val_has(v, st->rel_bud_w1[i]) || val_has(v, st->rel_bud_w2[i]);
        if (touched_ctr[i]) {
            if (val_is_bot(v) || val_is_bot(old_ctr[i])) {
                st->rel_bud_sum[i] = 255u;
            } else {
                int delta = (int)val_max(v) - (int)val_min(old_ctr[i]);
                if (delta < 0) delta = 0;
                int extra = (touched_reg[i] && new_can_w) ? 1 : 0;
                int ns = (int)st->rel_bud_sum[i] + delta + extra;
                st->rel_bud_sum[i] = (ns < 255) ? (uint8_t)ns : 255u;
            }
        } else if (touched_reg[i]) {
            if (all_in_reg[i] && used_guard[i] && !new_can_w) {
                if (st->rel_bud_sum[i] > 0u) st->rel_bud_sum[i]--;
            } else if (new_can_w) {
                if (st->rel_bud_sum[i] < 254u) st->rel_bud_sum[i]++;
                else st->rel_bud_sum[i] = 255u;
            }
        }
    }
}

static inline void abs_rel_weak_track(const AbsState *st, uint16_t addr,
                                      bool touched_ctr[MAX_REL_BUDGET],
                                      bool touched_reg[MAX_REL_BUDGET],
                                      bool all_in_reg[MAX_REL_BUDGET]) {
    if (st->rel_bud_n == 0) return;
    if (addr >= 0x2000u) {
        for (int i = 0; i < st->rel_bud_n; i++) all_in_reg[i] = false;
        return;
    }
    uint16_t r = addr & 0x07FFu;
    for (int i = 0; i < st->rel_bud_n; i++) {
        if (r == st->rel_bud_ctr[i]) { touched_ctr[i] = true; all_in_reg[i] = false; }
        if (r >= st->rel_bud_lo[i] && r <= st->rel_bud_hi[i]) touched_reg[i] = true;
        else all_in_reg[i] = false;
    }
}

/* Concrete single-address write in L (rel_delta: +1 for concrete INC, -1 for DEC, 0 otherwise) */
static inline void abs_write_addr_ex(AbsState *st, uint16_t addr, Val v,
                                     bool strong, int rel_delta, bool allow_inhibit,
                                     StepDiag *diag) {
    if (addr < 0x2000u) {
        uint16_t r = addr & 0x07FFu;
        Val old_r = st->ram[r];
        if (diag) {
            if (!diag->ram_written) { diag->ram_written = true; diag->write_min = diag->write_max = r; }
            else { if (r < diag->write_min) diag->write_min = r; if (r > diag->write_max) diag->write_max = r; }
            diag->write_count++;
        }
        if (strong) {
            st->ram[r] = v;
        } else {
            st->ram[r] = val_join(st->ram[r], v);
        }
        /* Update RelDiff invariants */
        for (int i = 0; i < st->rel_diff_n; i++) {
            uint16_t a = st->rel_diff_a[i], b = st->rel_diff_b[i];
            if (r != a && r != b) continue;
            if (strong && rel_delta != 0 && a != b) {
                if (r == a) {
                    st->rel_diff[i] = (rel_delta > 0) ? val_rotl(st->rel_diff[i], 1)
                                                      : val_rotr(st->rel_diff[i], 1);
                } else {
                    st->rel_diff[i] = (rel_delta > 0) ? val_rotr(st->rel_diff[i], 1)
                                                      : val_rotl(st->rel_diff[i], 1);
                }
            } else if (strong) {
                st->rel_diff[i] = val_sub_mod(st->ram[a], st->ram[b]);
            } else {
                st->rel_diff[i] = val_join(st->rel_diff[i], val_sub_mod(st->ram[a], st->ram[b]));
            }
        }
        /* Update RelBudget invariants for concrete strong writes (weak writes handled once per instr) */
        if (strong) {
            for (int i = 0; i < st->rel_bud_n; i++) {
                if (st->rel_bud_sum[i] >= 255u) continue;
                uint16_t ctr = st->rel_bud_ctr[i];
                uint16_t lo = st->rel_bud_lo[i], hi = st->rel_bud_hi[i];
                if (r == ctr) {
                    if (rel_delta > 0) {
                        if (!val_has(old_r, 255u) && st->rel_bud_sum[i] < 254u) st->rel_bud_sum[i]++;
                        else st->rel_bud_sum[i] = 255u;
                    } else if (rel_delta < 0) {
                        if (!val_has(old_r, 0u) && st->rel_bud_sum[i] > 0u) st->rel_bud_sum[i]--;
                        else if (val_has(old_r, 0u)) st->rel_bud_sum[i] = 255u;
                    } else {
                        if (val_is_bot(v) || val_is_bot(old_r)) {
                            st->rel_bud_sum[i] = 255u;
                        } else {
                            int delta = (int)val_max(v) - (int)val_min(old_r);
                            if (delta > 0) {
                                int ns = (int)st->rel_bud_sum[i] + delta;
                                st->rel_bud_sum[i] = (ns < 255) ? (uint8_t)ns : 255u;
                            }
                        }
                    }
                } else if (r >= lo && r <= hi) {
                    Val wmask = abs_rel_watch_mask(st->rel_bud_w1[i], st->rel_bud_w2[i]);
                    bool old_in_w = !val_is_bot(old_r) && val_subset(old_r, wmask);
                    bool new_can_w = val_has(v, st->rel_bud_w1[i]) || val_has(v, st->rel_bud_w2[i]);
                    if (old_in_w && !new_can_w) {
                        if (st->rel_bud_sum[i] > 0u) st->rel_bud_sum[i]--;
                    } else if (new_can_w && !old_in_w) {
                        if (st->rel_bud_sum[i] < 254u) st->rel_bud_sum[i]++;
                        else st->rel_bud_sum[i] = 255u;
                    }
                }
            }
        }
        prov_kill_ram(&st->prov, r);
        if (r < 256u) {
            ptr16_invalidate_zp(st, (uint8_t)r);
            /* If both zp and zp+1 are now singletons, or zp-1 and zp are singletons,
               we don't even need ptr16 for singletons, only for multi-valued sets. */
        }
        return;
    }
    if (addr == 0x4014u) {
        /* $4014 OAM DMA: consumes 514 cycles in lift-Machine.antt */
        if (diag) diag->oam_dma_write = true;
        return;
    }
    if (addr == 0x4015u) {
        /* DmcSilentAt (lift-Safety.antt): forbid any write to $4015 with bit 4 ($10) set */
        bool bit4_can1 = false;
        for (int w = 0; w < 4; w++) {
            if ((v.w[w] & 0xFFFF0000FFFF0000ULL) != 0) { bit4_can1 = true; break; }
        }
        if (bit4_can1 && diag) diag->r1_dmc_enable = true;
        return;
    }
    if (addr == 0x4016u) {
        /* $4016 controller strobe write: bit 0 controls latch/shift */
        bool b0_can0 = (((v.w[0] | v.w[1] | v.w[2] | v.w[3]) & 0x5555555555555555ULL) != 0);
        bool b0_can1 = (((v.w[0] | v.w[1] | v.w[2] | v.w[3]) & 0xAAAAAAAAAAAAAAAAULL) != 0);
        if (strong) {
            if (b0_can1 && !b0_can0) {
                st->port_strobe = 1u;
                st->port_bit[0] = 0u;
                st->port_bit[1] = 0u;
            } else if (b0_can0 && !b0_can1) {
                if (st->port_strobe == 1u) {
                    st->port_bit[0] = 0u;
                    st->port_bit[1] = 0u;
                } else if (st->port_strobe == 2u) {
                    if (st->port_bit[0] != 0u) st->port_bit[0] = 255u;
                    if (st->port_bit[1] != 0u) st->port_bit[1] = 255u;
                }
                st->port_strobe = 0u;
            } else {
                st->port_strobe = 2u;
                st->port_bit[0] = 255u;
                st->port_bit[1] = 255u;
            }
        } else {
            st->port_strobe = 2u;
            st->port_bit[0] = 255u;
            st->port_bit[1] = 255u;
        }
        return;
    }
    if (addr >= 0x2000u && addr < 0x4000u && (addr & 7u) == 0u) {
        /* $2000 PPUCTRL write: bit 7 enables/disables NMI */
        bool bit7_can0 = (v.w[0] | v.w[1]) != 0;
        bool bit7_can1 = (v.w[2] | v.w[3]) != 0;
        uint8_t prev_en = st->nmi_en;
        uint8_t prev_rnev = st->reset_nmi_ever;
        if (strong) {
            if (bit7_can1) {
                if (!st->in_reset) {
                    if (!st->nmi_disabled || !st->vbl_cleared) {
                        if (diag) diag->side_cond_fail = true;
                    }
                    if (diag) diag->nmi_re_enabled = true;
                } else {
                    st->reset_nmi_ever = 1;
                }
            }
            if (bit7_can0 && !bit7_can1) {
                if (st->nmi_en & 2u) st->vbl_cleared = 0;
                st->nmi_en = 1;
                st->nmi_disabled = 1;
                st->nmi_inhibit = 0;
            } else if (bit7_can1 && !bit7_can0) {
                st->nmi_en = 2;
                /* 1-instruction nmi_inhibit (lift-Machine.antt:411): holds iff
                 * single non-RMW last-cycle enable from guaranteed nmi_enabled==false
                 * and guaranteed nmi_pending==false. */
                if (allow_inhibit && prev_en == 1u &&
                    (!st->in_reset || !prev_rnev)) {
                    st->nmi_inhibit = 1;
                    if (diag) diag->nmi_enable_write = true;
                } else {
                    st->nmi_inhibit = 0;
                }
            } else if (bit7_can0 && bit7_can1) {
                if (st->nmi_en & 2u) st->vbl_cleared = 0;
                st->nmi_en = 3;
                st->nmi_inhibit = 0;
            }
        } else {
            st->nmi_inhibit = 0;
            if (bit7_can0) {
                if (st->nmi_en & 2u) st->vbl_cleared = 0;
                st->nmi_en |= 1u;
            }
            if (bit7_can1) {
                if (!st->in_reset && (!st->nmi_disabled || !st->vbl_cleared)) {
                    if (diag) diag->side_cond_fail = true;
                }
                if (st->in_reset) st->reset_nmi_ever = 1;
                st->nmi_en |= 2u;
                if (diag && !st->in_reset) diag->nmi_re_enabled = true;
            }
        }
    }
}

static inline void abs_write_addr(AbsState *st, uint16_t addr, Val v,
                                  bool strong, StepDiag *diag) {
    abs_write_addr_ex(st, addr, v, strong, 0, true, diag);
}

/* Stack push / pull */
static inline void abs_push(AbsState *st, Val v, StepDiag *diag) {
    uint8_t sc;
    if (val_is_const(st->s, &sc)) {
        abs_write_addr(st, (uint16_t)(0x0100u | sc), v, true, diag);
        st->s = val_const((uint8_t)(sc - 1u));
    } else {
        if (diag) diag->multi_s_stack = true;
        bool touched_ctr[MAX_REL_BUDGET] = { false, false };
        bool touched_reg[MAX_REL_BUDGET] = { false, false };
        bool all_in_reg[MAX_REL_BUDGET]  = { true, true };
        bool used_guard[MAX_REL_BUDGET]  = { false, false };
        Val  old_ctr[MAX_REL_BUDGET];
        for (int bi = 0; bi < st->rel_bud_n; bi++) {
            old_ctr[bi] = st->ram[st->rel_bud_ctr[bi]];
        }
        for (int i = 0; i < 4; i++) {
            uint64_t m = st->s.w[i];
            while (m) {
                int b = __builtin_ctzll(m); m &= m - 1;
                uint8_t sv = (uint8_t)((i << 6) | b);
                uint16_t a = (uint16_t)(0x0100u | sv);
                abs_rel_weak_track(st, a, touched_ctr, touched_reg, all_in_reg);
                abs_write_addr(st, a, v, false, diag);
            }
        }
        if (st->rel_bud_n > 0) {
            abs_rel_budget_after_weak(st, touched_ctr, touched_reg, all_in_reg, used_guard, v, old_ctr);
        }
        st->s = val_rotr(st->s, 1);
    }
}

static inline Val abs_pull(AbsState *st, const NromRom *rom, StepDiag *diag) {
    st->s = val_rotl(st->s, 1);
    uint8_t sc;
    if (val_is_const(st->s, &sc)) {
        return abs_read_addr(st, rom, (uint16_t)(0x0100u | sc), true, diag);
    }
    if (diag) diag->multi_s_stack = true;
    Val r = val_bot();
    for (int i = 0; i < 4; i++) {
        uint64_t m = st->s.w[i];
        while (m) {
            int b = __builtin_ctzll(m); m &= m - 1;
            uint8_t sv = (uint8_t)((i << 6) | b);
            r = val_join(r, abs_read_addr(st, rom, (uint16_t)(0x0100u | sv), false, diag));
        }
    }
    return r;
}

/* NMI entry transition from idle_pc or preemptable pc to nmi_vec state */
static inline void abs_nmi_entry(const AbsState *in, uint16_t idle_pc, AbsState *out, StepDiag *diag) {
    *out = *in;
    out->in_reset = 0;
    out->nmi_inhibit = 0;
    out->reset_nmi_ever = 0;
    /* Require NMI enabled at idle_pc */
    if ((out->nmi_en & 1u) != 0) {
        if (diag) diag->side_cond_fail = true;
    }
    out->nmi_en = 2; /* enabled upon entry */
    out->nmi_disabled = 0;
    out->vbl_cleared = 0;
    /* Push PC hi, PC lo, P (with U=1, B=0) */
    abs_push(out, val_const((uint8_t)(idle_pc >> 8)), diag);
    abs_push(out, val_const((uint8_t)(idle_pc & 0xFFu)), diag);
    Val pv = val_bot();
    /* Enumerate all P bytes consistent with (p_can0, p_can1) with U=1, B=0 */
    uint8_t must1 = (uint8_t)((out->p_can1 & (uint8_t)~out->p_can0) | FLAG_U);
    must1 &= (uint8_t)~FLAG_B;
    uint8_t free_bits = (uint8_t)((out->p_can0 & out->p_can1) & (uint8_t)~(FLAG_U | FLAG_B));
    for (int p = 0; p < 256; p++) {
        if (((p & (uint8_t)~free_bits) == must1)) {
            val_set(&pv, (uint8_t)p);
        }
    }
    abs_push(out, pv, diag);
    abs_set_flag(out, FLAG_I, false, true);
    prov_clear(&out->prov);
}

static inline void abs_nmi_entry_ghost(const AbsState *in, uint16_t idle_pc,
                                       uint8_t start_mode, uint16_t next_ghost,
                                       AbsState *out, StepDiag *diag) {
    abs_nmi_entry(in, idle_pc, out, diag);
    out->port_strobe = 2u;
    out->port_bit[0] = 255u;
    out->port_bit[1] = 255u;
    out->start_mode = start_mode;
    out->ghost_tick = next_ghost;
}

static inline void abs_normalize_idle(AbsState *st) {
    st->in_reset = 0;
    st->nmi_inhibit = 0;
    st->reset_nmi_ever = 0;
    st->port_strobe = 2u;
    st->port_bit[0] = 255u;
    st->port_bit[1] = 255u;
    st->start_mode = 1u;
    prov_clear(&st->prov);
}

/* Normalize a preemptable node (in_reset==1 with NMI enabled & uninhibited, or
 * returned to by RTI at pc != idle_pc): retains in_reset=1 and reset_nmi_ever=1
 * so its body edge can finish toward idle_pc while still enforcing stack checks. */
static inline void abs_normalize_preempt(AbsState *st) {
    st->in_reset = 1;
    st->nmi_inhibit = 0;
    st->reset_nmi_ever = 1;
    st->port_strobe = 2u;
    st->port_bit[0] = 255u;
    st->port_bit[1] = 255u;
    st->start_mode = 1u;
    prov_clear(&st->prov);
}

static inline uint8_t rom_apply_transform(uint8_t b, int8_t shift, uint8_t mask) {
    if (shift > 0) b = (uint8_t)(b << shift);
    else if (shift < 0) b = (uint8_t)(b >> (-shift));
    return (uint8_t)(b & mask);
}

/* Backward inverse refinement of an index register/RAM from a refined indexed ROM read. */
static inline bool abs_refine_rom_idx(AbsState *st, const NromRom *rom, Val refined_val) {
    Provenance *p = &st->prov;
    if (p->rom_val_reg == -1 || (p->rom_idx_reg == -1 && p->rom_idx_ram == -1)) return true;
    Val cur_idx;
    if (p->rom_idx_reg != -1) {
        cur_idx = *abs_reg_ptr(st, p->rom_idx_reg);
        if (p->rom_idx_ram != -1) {
            cur_idx = val_meet(cur_idx, val_rotl(st->ram[p->rom_idx_ram], p->rom_idx_ram_off));
        }
    } else {
        cur_idx = val_rotl(st->ram[p->rom_idx_ram], p->rom_idx_ram_off);
    }
    Val new_idx = val_bot();
    uint8_t mask = p->rom_mask;
    int8_t shift = p->rom_shift;
    uint8_t add_off = p->rom_add_off;

    if (p->rom_is_izy) {
        const Ptr16Slot *ps = ptr16_find_const(st, p->rom_zp);
        if (ps && ps->count > 0) {
            /* Check all bases are in ROM ($8000-$FFFF) */
            for (int i = 0; i < ps->count; i++) {
                if (ps->addrs[i] < 0x8000u) return true;
            }
            for (int w = 0; w < 4; w++) {
                uint64_t m = cur_idx.w[w];
                while (m) {
                    int b = __builtin_ctzll(m); m &= m - 1;
                    uint8_t iv = (uint8_t)((w << 6) | b);
                    for (int pi = 0; pi < ps->count; pi++) {
                        uint16_t a = (uint16_t)(ps->addrs[pi] + iv);
                        uint8_t tv = (uint8_t)(rom_apply_transform(nrom_read(rom, a), shift, mask) + add_off);
                        if (a < 0x8000u || val_has(refined_val, tv)) {
                            val_set(&new_idx, iv);
                            break;
                        }
                    }
                }
            }
        } else {
            Val lo = st->ram[p->rom_zp];
            Val hi = st->ram[(uint8_t)(p->rom_zp + 1u)];
            /* Only refine if all high bytes are ROM (>= 0x80) and set is small */
            if ((hi.w[0] | hi.w[1]) != 0) return true;
            if (val_count(lo) * val_count(hi) > 64) return true;
            for (int w = 0; w < 4; w++) {
                uint64_t m = cur_idx.w[w];
                while (m) {
                    int b = __builtin_ctzll(m); m &= m - 1;
                    uint8_t iv = (uint8_t)((w << 6) | b);
                    bool ok = false;
                    for (int ih = 2; ih < 4 && !ok; ih++) {
                        uint64_t mh = hi.w[ih];
                        while (mh && !ok) {
                            int bh = __builtin_ctzll(mh); mh &= mh - 1;
                            uint8_t h = (uint8_t)((ih << 6) | bh);
                            for (int il = 0; il < 4 && !ok; il++) {
                                uint64_t ml = lo.w[il];
                                while (ml) {
                                    int bl = __builtin_ctzll(ml); ml &= ml - 1;
                                    uint8_t l = (uint8_t)((il << 6) | bl);
                                    uint16_t a = (uint16_t)((uint16_t)(l | ((uint16_t)h << 8)) + iv);
                                    uint8_t tv = (uint8_t)(rom_apply_transform(nrom_read(rom, a), shift, mask) + add_off);
                                    if (a < 0x8000u || val_has(refined_val, tv)) {
                                        ok = true;
                                        break;
                                    }
                                }
                            }
                        }
                    }
                    if (ok) val_set(&new_idx, iv);
                }
            }
        }
    } else {
        if (p->rom_base < 0x8000u) return true;
        for (int w = 0; w < 4; w++) {
            uint64_t m = cur_idx.w[w];
            while (m) {
                int b = __builtin_ctzll(m); m &= m - 1;
                uint8_t iv = (uint8_t)((w << 6) | b);
                uint16_t a = (uint16_t)(p->rom_base + iv);
                uint8_t tv = (uint8_t)(rom_apply_transform(nrom_read(rom, a), shift, mask) + add_off);
                if (a < 0x8000u || val_has(refined_val, tv)) {
                    val_set(&new_idx, iv);
                }
            }
        }
    }
    if (val_is_bot(new_idx)) return false;
    if (p->rom_idx_reg != -1) *abs_reg_ptr(st, p->rom_idx_reg) = new_idx;
    if (p->rom_idx_ram != -1) {
        st->ram[p->rom_idx_ram] = val_meet(st->ram[p->rom_idx_ram], val_rotr(new_idx, p->rom_idx_ram_off));
        if (val_is_bot(st->ram[p->rom_idx_ram])) return false;
    }
    return true;
}

/* Refine state on a branch condition (taken vs not-taken). Returns false if unreachable (bot). */
static inline bool abs_refine_branch(AbsState *st, const NromRom *rom, OpKind br_op, bool taken) {
    uint8_t flag = 0;
    bool want1 = false;
    switch (br_op) {
        case OP_BPL: flag = FLAG_N; want1 = !taken; break;
        case OP_BMI: flag = FLAG_N; want1 =  taken; break;
        case OP_BVC: flag = FLAG_V; want1 = !taken; break;
        case OP_BVS: flag = FLAG_V; want1 =  taken; break;
        case OP_BCC: flag = FLAG_C; want1 = !taken; break;
        case OP_BCS: flag = FLAG_C; want1 =  taken; break;
        case OP_BNE: flag = FLAG_Z; want1 = !taken; break;
        case OP_BEQ: flag = FLAG_Z; want1 =  taken; break;
        default: return true;
    }
    /* Check if the branch direction is feasible */
    if (want1 && !(st->p_can1 & flag)) return false;
    if (!want1 && !(st->p_can0 & flag)) return false;
    abs_set_flag(st, flag, !want1, want1);

    Provenance *p = &st->prov;

    /* 1. Refinement from CMP / CPX / CPY */
    if (p->cmp_reg != -1 && (flag == FLAG_C || flag == FLAG_Z || flag == FLAG_N)) {
        Val *lhs = abs_reg_ptr(st, p->cmp_reg);
        Val rhs = (p->cmp_rhs_ram != -1) ? st->ram[p->cmp_rhs_ram] : p->cmp_rhs_val;
        if (val_is_bot(*lhs) || val_is_bot(rhs)) return false;
        Val new_lhs = val_bot();
        Val new_rhs = val_bot();
        for (int i = 0; i < 4; i++) {
            uint64_t ml = lhs->w[i];
            while (ml) {
                int bl = __builtin_ctzll(ml); ml &= ml - 1;
                uint8_t lv = (uint8_t)((i << 6) | bl);
                bool ok = false;
                if (flag == FLAG_C) {
                    /* C=1 iff lv >= rv; C=0 iff lv < rv */
                    if (want1) ok = (lv >= val_min(rhs));
                    else       ok = (lv <  val_max(rhs));
                } else if (flag == FLAG_Z) {
                    if (want1) ok = val_has(rhs, lv);
                    else {
                        uint8_t rc;
                        ok = !(val_is_const(rhs, &rc) && rc == lv);
                    }
                } else if (flag == FLAG_N) {
                    /* ((lv - rv) & 0x80) == (want1 ? 0x80 : 0) */
                    for (int j = 0; j < 4 && !ok; j++) {
                        uint64_t mr = rhs.w[j];
                        while (mr) {
                            int br = __builtin_ctzll(mr); mr &= mr - 1;
                            uint8_t rv = (uint8_t)((j << 6) | br);
                            bool neg = (((uint8_t)(lv - rv)) & 0x80u) != 0;
                            if (neg == want1) { ok = true; break; }
                        }
                    }
                }
                if (ok) val_set(&new_lhs, lv);
            }
        }
        if (val_is_bot(new_lhs)) return false;
        *lhs = new_lhs;
        if (p->cmp_lhs_ram != -1) {
            st->ram[p->cmp_lhs_ram] = val_meet(st->ram[p->cmp_lhs_ram], val_rotr(new_lhs, p->cmp_lhs_off));
            if (val_is_bot(st->ram[p->cmp_lhs_ram])) return false;
        }
        if (p->rom_val_reg == p->cmp_reg) {
            if (!abs_refine_rom_idx(st, rom, new_lhs)) return false;
        }
        if (p->idx_alias_val_reg == p->cmp_reg && p->idx_alias_reg != -1) {
            if (p->idx_guard_reg == p->idx_alias_reg &&
                p->idx_guard_base == p->idx_alias_base &&
                p->idx_guard_zp == p->idx_alias_zp) {
                p->idx_guard_val = val_meet(p->idx_guard_val, new_lhs);
            } else {
                p->idx_guard_reg = p->idx_alias_reg;
                p->idx_guard_base = p->idx_alias_base;
                p->idx_guard_zp = p->idx_alias_zp;
                p->idx_guard_val = new_lhs;
            }
        }
        if (p->izy_alias_reg == p->cmp_reg) {
            if (p->izy_guard_zp == (int16_t)p->izy_alias_zp && p->izy_guard_y_live) {
                p->izy_guard_val = val_meet(p->izy_guard_val, new_lhs);
            } else {
                p->izy_guard_zp = (int16_t)p->izy_alias_zp;
                p->izy_guard_lo = p->izy_alias_lo;
                p->izy_guard_hi = p->izy_alias_hi;
                p->izy_guard_y_ram = p->izy_alias_y_ram;
                p->izy_guard_y_live = true;
                p->izy_guard_val = new_lhs;
            }
        }
        if (p->cmp_rhs_ram != -1) {
            for (int j = 0; j < 4; j++) {
                uint64_t mr = rhs.w[j];
                while (mr) {
                    int br = __builtin_ctzll(mr); mr &= mr - 1;
                    uint8_t rv = (uint8_t)((j << 6) | br);
                    bool ok = false;
                    if (flag == FLAG_C) {
                        if (want1) ok = (val_max(new_lhs) >= rv);
                        else       ok = (val_min(new_lhs) <  rv);
                    } else if (flag == FLAG_Z) {
                        if (want1) ok = val_has(new_lhs, rv);
                        else {
                            uint8_t lc;
                            ok = !(val_is_const(new_lhs, &lc) && lc == rv);
                        }
                    } else {
                        ok = true;
                    }
                    if (ok) val_set(&new_rhs, rv);
                }
            }
            if (val_is_bot(new_rhs)) return false;
            st->ram[p->cmp_rhs_ram] = new_rhs;
            p->cmp_rhs_val = new_rhs;
        }
        /* Backward ROM-table index refinement for `CMP rom_table,X/Y; BEQ/BNE/BCC/BCS` */
        if (p->cmp_rhs_rom_idx_reg != -1) {
            Val *idx_ptr = abs_reg_ptr(st, p->cmp_rhs_rom_idx_reg);
            Val old_idx = *idx_ptr;
            Val new_idx = val_bot();
            Val refined_rhs = val_bot();
            uint8_t lc = 0;
            bool lhs_const = val_is_const(new_lhs, &lc);
            uint8_t lmin = val_min(new_lhs), lmax = val_max(new_lhs);
            for (int j = 0; j < 4; j++) {
                uint64_t mi = old_idx.w[j];
                while (mi) {
                    int bi = __builtin_ctzll(mi); mi &= mi - 1;
                    uint8_t iv = (uint8_t)((j << 6) | bi);
                    uint16_t eff = (uint16_t)(p->cmp_rhs_rom_base + iv);
                    if (eff < 0x8000u) {
                        /* Wrapped 16-bit past $FFFF into RAM/I/O: cannot read ROM */
                        val_set(&new_idx, iv);
                        refined_rhs = val_top();
                        continue;
                    }
                    uint8_t rv = nrom_read(rom, eff);
                    bool ok = false;
                    if (flag == FLAG_C) {
                        ok = want1 ? (lmax >= rv) : (lmin < rv);
                    } else if (flag == FLAG_Z) {
                        ok = want1 ? val_has(new_lhs, rv) : !(lhs_const && lc == rv);
                    } else if (flag == FLAG_N) {
                        for (int k = 0; k < 4 && !ok; k++) {
                            uint64_t ml = new_lhs.w[k];
                            while (ml) {
                                int bl = __builtin_ctzll(ml); ml &= ml - 1;
                                uint8_t lv = (uint8_t)((k << 6) | bl);
                                if ((((uint8_t)(lv - rv)) & 0x80u) != 0 ? want1 : !want1) {
                                    ok = true; break;
                                }
                            }
                        }
                    } else {
                        ok = true;
                    }
                    if (ok) {
                        val_set(&new_idx, iv);
                        val_set(&refined_rhs, rv);
                    }
                }
            }
            if (val_is_bot(new_idx)) return false;
            *idx_ptr = new_idx;
            if (p->cmp_rhs_rom_idx_ram != -1) {
                st->ram[p->cmp_rhs_rom_idx_ram] = val_meet(st->ram[p->cmp_rhs_rom_idx_ram], new_idx);
                if (val_is_bot(st->ram[p->cmp_rhs_rom_idx_ram])) return false;
            }
            p->cmp_rhs_val = val_meet(p->cmp_rhs_val, refined_rhs);
        }
        /* Re-tighten C/Z/N flags from refined (new_lhs, rhs) for chained branches */
        {
            Val cur_rhs = (p->cmp_rhs_ram != -1) ? st->ram[p->cmp_rhs_ram] : p->cmp_rhs_val;
            bool c0, c1, z0, z1, n0, n1;
            val_cmp(new_lhs, cur_rhs, &c0, &c1, &z0, &z1, &n0, &n1);
            abs_set_flag(st, FLAG_C, (st->p_can0 & FLAG_C) && c0, (st->p_can1 & FLAG_C) && c1);
            abs_set_flag(st, FLAG_Z, (st->p_can0 & FLAG_Z) && z0, (st->p_can1 & FLAG_Z) && z1);
            abs_set_flag(st, FLAG_N, (st->p_can0 & FLAG_N) && n0, (st->p_can1 & FLAG_N) && n1);
        }
        return abs_reduce_rel(st);
    }

    /* 2. Refinement from N/Z reflecting a register or concrete RAM byte */
    if ((flag == FLAG_Z || flag == FLAG_N) && (p->nz_reg != -1 || p->nz_ram != -1)) {
        Val mask;
        if (flag == FLAG_Z) {
            mask = want1 ? val_const(0) : val_range(1, 255);
        } else {
            mask = want1 ? val_range(128, 255) : val_range(0, 127);
        }
        if (p->nz_reg != -1) {
            Val *r = abs_reg_ptr(st, p->nz_reg);
            *r = val_meet(*r, mask);
            if (val_is_bot(*r)) return false;
            if (p->reg_alias[p->nz_reg] != -1) {
                st->ram[p->reg_alias[p->nz_reg]] = val_meet(st->ram[p->reg_alias[p->nz_reg]],
                                                            val_rotr(*r, p->reg_alias_off[p->nz_reg]));
                if (val_is_bot(st->ram[p->reg_alias[p->nz_reg]])) return false;
            }
            if (p->rom_val_reg == p->nz_reg) {
                if (!abs_refine_rom_idx(st, rom, *r)) return false;
            }
            if (p->idx_alias_val_reg == p->nz_reg && p->idx_alias_reg != -1) {
                if (p->idx_guard_reg == p->idx_alias_reg &&
                    p->idx_guard_base == p->idx_alias_base &&
                    p->idx_guard_zp == p->idx_alias_zp) {
                    p->idx_guard_val = val_meet(p->idx_guard_val, *r);
                } else {
                    p->idx_guard_reg = p->idx_alias_reg;
                    p->idx_guard_base = p->idx_alias_base;
                    p->idx_guard_zp = p->idx_alias_zp;
                    p->idx_guard_val = *r;
                }
            }
            if (p->izy_alias_reg == p->nz_reg) {
                if (p->izy_guard_zp == (int16_t)p->izy_alias_zp && p->izy_guard_y_live) {
                    p->izy_guard_val = val_meet(p->izy_guard_val, *r);
                } else {
                    p->izy_guard_zp = (int16_t)p->izy_alias_zp;
                    p->izy_guard_lo = p->izy_alias_lo;
                    p->izy_guard_hi = p->izy_alias_hi;
                    p->izy_guard_y_ram = p->izy_alias_y_ram;
                    p->izy_guard_y_live = true;
                    p->izy_guard_val = *r;
                }
            }
        }
        if (p->nz_ram != -1) {
            st->ram[p->nz_ram] = val_meet(st->ram[p->nz_ram], mask);
            if (val_is_bot(st->ram[p->nz_ram])) return false;
        }
    }

    /* 3. Refinement from LDA ram; AND #mask; BEQ/BNE/BPL/BMI */
    if (p->and_ram != -1 && (flag == FLAG_Z || flag == FLAG_N)) {
        Val orig = st->ram[p->and_ram];
        Val nr = val_bot();
        uint8_t m = p->and_mask;
        for (int i = 0; i < 4; i++) {
            uint64_t w = orig.w[i];
            while (w) {
                int b = __builtin_ctzll(w); w &= w - 1;
                uint8_t v = (uint8_t)((i << 6) | b);
                uint8_t mv = (uint8_t)(v & m);
                bool ok = (flag == FLAG_Z) ? ((mv == 0) == want1) : (((mv & 0x80u) != 0) == want1);
                if (ok) val_set(&nr, v);
            }
        }
        if (val_is_bot(nr)) return false;
        st->ram[p->and_ram] = nr;
    }

    /* 4. Refinement from BIT ram */
    if (p->bit_ram != -1) {
        Val orig = st->ram[p->bit_ram];
        Val nr = val_bot();
        if (flag == FLAG_N) {
            nr = val_meet(orig, want1 ? val_range(128, 255) : val_range(0, 127));
        } else if (flag == FLAG_V) {
            Val vmask = want1 ? (Val){{0, ~0ULL, 0, ~0ULL}} : (Val){{~0ULL, 0, ~0ULL, 0}};
            nr = val_meet(orig, vmask);
        } else if (flag == FLAG_Z) {
            uint8_t ac;
            if (val_is_const(st->a, &ac)) {
                for (int i = 0; i < 4; i++) {
                    uint64_t w = orig.w[i];
                    while (w) {
                        int b = __builtin_ctzll(w); w &= w - 1;
                        uint8_t v = (uint8_t)((i << 6) | b);
                        if ((((uint8_t)(v & ac)) == 0) == want1) val_set(&nr, v);
                    }
                }
            } else {
                nr = orig;
            }
        } else {
            nr = orig;
        }
        if (val_is_bot(nr)) return false;
        st->ram[p->bit_ram] = nr;
    }

    /* 5. Refinement from LDA ram; LSR/ASL A; BCC/BCS */
    if (p->carry_ram != -1 && flag == FLAG_C) {
        Val orig = st->ram[p->carry_ram];
        Val nr = val_bot();
        uint8_t bitmask = (uint8_t)(1u << p->carry_bit);
        for (int i = 0; i < 4; i++) {
            uint64_t w = orig.w[i];
            while (w) {
                int b = __builtin_ctzll(w); w &= w - 1;
                uint8_t v = (uint8_t)((i << 6) | b);
                if ((((v & bitmask) != 0)) == want1) val_set(&nr, v);
            }
        }
        if (val_is_bot(nr)) return false;
        st->ram[p->carry_ram] = nr;
    }

    /* 6. Refinement from ADC/SBC/Shift carry-split (e.g. ADC x; BCC no_wrap) */
    if (p->has_c_split && flag == FLAG_C) {
        Val split_mask = want1 ? p->c_split_1 : p->c_split_0;
        st->a = val_meet(st->a, split_mask);
        if (val_is_bot(st->a)) return false;
        if (p->reg_alias[REG_A] != -1) {
            st->ram[p->reg_alias[REG_A]] = val_meet(st->ram[p->reg_alias[REG_A]],
                                                    val_rotr(st->a, p->reg_alias_off[REG_A]));
            if (val_is_bot(st->ram[p->reg_alias[REG_A]])) return false;
        }
    }

    return abs_reduce_rel(st);
}

typedef void (*StepEmitFn)(uint16_t next_pc, const AbsState *next_st, void *ctx);

/*
 * Address set resolution for memory operands.
 * Collects exact set of target addresses or signals unboundedness.
 */
typedef struct {
    bool     is_single;
    uint16_t single_addr;
    bool     is_ram_only;
    /* For small concrete address sets (e.g. ZP,X / ABS,X / (ZP),Y) */
    bool     all_ram; /* fallback if indirect pointer spans arbitrary RAM */
    bool     all_io_or_rom;
} AddrSetInfo;

/* Read operand for any non-immediate memory addressing mode */
static inline Val abs_mem_read(AbsState *st, const NromRom *rom, AddrMode mode,
                               uint8_t b1, uint8_t b2, StepDiag *diag,
                               int16_t *concrete_ram_out,
                               bool *is_idx_ram_out, int8_t *idx_reg_out,
                               uint16_t *idx_base_out, bool *idx_zp_out) {
    if (concrete_ram_out) *concrete_ram_out = -1;
    if (is_idx_ram_out) *is_idx_ram_out = false;
    switch (mode) {
        case AM_IMM:
            return val_const(b1);
        case AM_ZP:
            if (concrete_ram_out) *concrete_ram_out = b1;
            return abs_read_addr(st, rom, b1, true, diag);
        case AM_ABS: {
            uint16_t a = (uint16_t)(b1 | ((uint16_t)b2 << 8));
            if (a < 0x2000u && concrete_ram_out) *concrete_ram_out = (int16_t)(a & 0x07FFu);
            return abs_read_addr(st, rom, a, true, diag);
        }
        case AM_ZPX: case AM_ZPY: {
            int ireg = (mode == AM_ZPX) ? REG_X : REG_Y;
            Val idx = (mode == AM_ZPX) ? st->x : st->y;
            uint8_t ic;
            if (val_is_const(idx, &ic)) {
                uint8_t a = (uint8_t)(b1 + ic);
                if (concrete_ram_out) *concrete_ram_out = a;
                return abs_read_addr(st, rom, a, true, diag);
            }
            if (is_idx_ram_out) {
                *is_idx_ram_out = true; *idx_reg_out = (int8_t)ireg;
                *idx_base_out = b1; *idx_zp_out = true;
            }
            bool use_guard = (st->prov.idx_guard_reg == ireg &&
                              st->prov.idx_guard_zp &&
                              st->prov.idx_guard_base == b1);
            Val r = val_bot();
            for (int i = 0; i < 4; i++) {
                uint64_t m = idx.w[i];
                while (m) {
                    int b = __builtin_ctzll(m); m &= m - 1;
                    uint8_t a = (uint8_t)(b1 + (uint8_t)((i << 6) | b));
                    Val v = abs_read_addr(st, rom, a, false, diag);
                    if (use_guard) v = val_meet(v, st->prov.idx_guard_val);
                    r = val_join(r, v);
                }
            }
            return r;
        }
        case AM_ABX: case AM_ABY: {
            int ireg = (mode == AM_ABX) ? REG_X : REG_Y;
            Val idx = (mode == AM_ABX) ? st->x : st->y;
            uint16_t base = (uint16_t)(b1 | ((uint16_t)b2 << 8));
            uint8_t ic;
            if (val_is_const(idx, &ic)) {
                uint16_t a = (uint16_t)(base + ic);
                if (((base & 0xFFu) + (uint16_t)ic) >= 0x100u) {
                    uint16_t unfixed = (uint16_t)((base & 0xFF00u) | (uint8_t)(base + ic));
                    abs_dummy_read_addr(st, rom, unfixed, true, diag);
                }
                if (a < 0x2000u && concrete_ram_out) *concrete_ram_out = (int16_t)(a & 0x07FFu);
                return abs_read_addr(st, rom, a, true, diag);
            }
            if (base < 0x2000u && (uint32_t)base + 255u < 0x2000u && is_idx_ram_out) {
                *is_idx_ram_out = true; *idx_reg_out = (int8_t)ireg;
                *idx_base_out = base; *idx_zp_out = false;
            }
            bool use_guard = (st->prov.idx_guard_reg == ireg &&
                              !st->prov.idx_guard_zp &&
                              st->prov.idx_guard_base == base);
            Val r = val_bot();
            for (int i = 0; i < 4; i++) {
                uint64_t m = idx.w[i];
                while (m) {
                    int b = __builtin_ctzll(m); m &= m - 1;
                    uint8_t iv = (uint8_t)((i << 6) | b);
                    if (((base & 0xFFu) + (uint16_t)iv) >= 0x100u) {
                        uint16_t unfixed = (uint16_t)((base & 0xFF00u) | (uint8_t)(base + iv));
                        abs_dummy_read_addr(st, rom, unfixed, false, diag);
                    }
                    uint16_t a = (uint16_t)(base + iv);
                    Val v = abs_read_addr(st, rom, a, false, diag);
                    if (use_guard) v = val_meet(v, st->prov.idx_guard_val);
                    r = val_join(r, v);
                    if (val_is_top(r) && !diag) {
                        if ((base <= 0x4017u && (uint32_t)base + 255u >= 0x4016u) ||
                            ((base & 0xFF00u) == 0x4000u)) {
                            st->port_bit[0] = 255u; st->port_bit[1] = 255u;
                        }
                        return r;
                    }
                }
            }
            return r;
        }
        case AM_IZY: {
            const Ptr16Slot *ps = ptr16_find_const(st, b1);
            Val yv = st->y;
            uint8_t yc;
            if (ps && ps->count > 0) {
                if (ps->count == 1 && val_is_const(yv, &yc)) {
                    uint16_t base = ps->addrs[0];
                    if (((base & 0xFFu) + (uint16_t)yc) >= 0x100u) {
                        uint16_t unfixed = (uint16_t)((base & 0xFF00u) | (uint8_t)(base + yc));
                        abs_dummy_read_addr(st, rom, unfixed, true, diag);
                    }
                    uint16_t a = (uint16_t)(base + yc);
                    if (a < 0x2000u && concrete_ram_out) *concrete_ram_out = (int16_t)(a & 0x07FFu);
                    return abs_read_addr(st, rom, a, true, diag);
                }
                Val r = val_bot();
                for (int pi = 0; pi < ps->count; pi++) {
                    uint16_t base = ps->addrs[pi];
                    for (int iy = 0; iy < 4; iy++) {
                        uint64_t my = yv.w[iy];
                        while (my) {
                            int by = __builtin_ctzll(my); my &= my - 1;
                            uint8_t y = (uint8_t)((iy << 6) | by);
                            if (((base & 0xFFu) + (uint16_t)y) >= 0x100u) {
                                uint16_t unfixed = (uint16_t)((base & 0xFF00u) | (uint8_t)(base + y));
                                abs_dummy_read_addr(st, rom, unfixed, false, diag);
                            }
                            uint16_t a = (uint16_t)(base + y);
                            r = val_join(r, abs_read_addr(st, rom, a, false, diag));
                            if (val_is_top(r) && !diag) {
                                st->port_bit[0] = 255u; st->port_bit[1] = 255u;
                                return r;
                            }
                        }
                    }
                }
                return r;
            }
            Val lo = st->ram[b1];
            Val hi = st->ram[(uint8_t)(b1 + 1u)];
            uint8_t lc, hc;
            if (val_is_const(lo, &lc) && val_is_const(hi, &hc) && val_is_const(yv, &yc)) {
                if (((uint16_t)lc + (uint16_t)yc) >= 0x100u) {
                    uint16_t unfixed = (uint16_t)(((uint16_t)hc << 8) | (uint8_t)(lc + yc));
                    abs_dummy_read_addr(st, rom, unfixed, true, diag);
                }
                uint16_t a = (uint16_t)((uint16_t)(lc | ((uint16_t)hc << 8)) + yc);
                if (a < 0x2000u && concrete_ram_out) *concrete_ram_out = (int16_t)(a & 0x07FFu);
                return abs_read_addr(st, rom, a, true, diag);
            }
            /* Compute set of possible (lo + y) and carry into hi */
            Val r = val_bot();
            /* Collect unique 16-bit target pages to stay fast even when lo/hi/y are large */
            uint32_t lo_count = (uint32_t)val_count(lo);
            uint32_t hi_count = (uint32_t)val_count(hi);
            uint32_t y_count  = (uint32_t)val_count(yv);
            if (lo_count * hi_count * y_count <= 16u) {
                for (int ih = 0; ih < 4; ih++) {
                    uint64_t mh = hi.w[ih];
                    while (mh) {
                        int bh = __builtin_ctzll(mh); mh &= mh - 1;
                        uint8_t h = (uint8_t)((ih << 6) | bh);
                        for (int il = 0; il < 4; il++) {
                            uint64_t ml = lo.w[il];
                            while (ml) {
                                int bl = __builtin_ctzll(ml); ml &= ml - 1;
                                uint8_t l = (uint8_t)((il << 6) | bl);
                                uint16_t base = (uint16_t)(l | ((uint16_t)h << 8));
                                for (int iy = 0; iy < 4; iy++) {
                                    uint64_t my = yv.w[iy];
                                    while (my) {
                                        int by = __builtin_ctzll(my); my &= my - 1;
                                        uint8_t y = (uint8_t)((iy << 6) | by);
                                        if (((uint16_t)l + (uint16_t)y) >= 0x100u) {
                                            uint16_t unfixed = (uint16_t)(((uint16_t)h << 8) | (uint8_t)(l + y));
                                            abs_dummy_read_addr(st, rom, unfixed, false, diag);
                                        }
                                        uint16_t a = (uint16_t)(base + y);
                                        r = val_join(r, abs_read_addr(st, rom, a, false, diag));
                                    }
                                }
                            }
                        }
                    }
                }
                return r;
            }
            /* Exact split of (lo + y) into no-carry (l+y < 256) and carry (l+y >= 256) */
            Val sum_noc = val_bot(), sum_car = val_bot();
            Val sm = (y_count <= lo_count) ? yv : lo;
            Val bg = (y_count <= lo_count) ? lo : yv;
            for (int iy = 0; iy < 4; iy++) {
                uint64_t my = sm.w[iy];
                while (my) {
                    int by = __builtin_ctzll(my); my &= my - 1;
                    uint8_t y = (uint8_t)((iy << 6) | by);
                    if (y == 0) {
                        sum_noc = val_join(sum_noc, bg);
                    } else {
                        Val bg_noc = val_meet(bg, val_range(0, (uint8_t)(255u - y)));
                        Val bg_car = val_meet(bg, val_range((uint8_t)(256u - y), 255u));
                        if (!val_is_bot(bg_noc)) sum_noc = val_join(sum_noc, val_rotl(bg_noc, y));
                        if (!val_is_bot(bg_car)) sum_car = val_join(sum_car, val_rotl(bg_car, y));
                    }
                }
            }
            if (!val_is_bot(sum_car)) {
                /* Page cross possible: unfixed dummy read at (h << 8) | sum_car */
                for (int ih = 0; ih < 4; ih++) {
                    uint64_t mh = hi.w[ih];
                    while (mh) {
                        int bh = __builtin_ctzll(mh); mh &= mh - 1;
                        uint8_t h = (uint8_t)((ih << 6) | bh);
                        if (h >= 0x20u && h < 0x80u) {
                            if (diag) { diag->dummy_read_reg = true; diag->oracle_read = true; diag->oracle_addr = (uint16_t)((uint16_t)h << 8); }
                            if (h == 0x40u) { st->port_bit[0] = 255u; st->port_bit[1] = 255u; }
                        }
                    }
                }
            }
            for (int ih = 0; ih < 4; ih++) {
                uint64_t mh = hi.w[ih];
                while (mh) {
                    int bh = __builtin_ctzll(mh); mh &= mh - 1;
                    uint8_t h = (uint8_t)((ih << 6) | bh);
                    for (int c = 0; c < 2; c++) {
                        Val slo = (c == 0) ? sum_noc : sum_car;
                        if (val_is_bot(slo)) continue;
                        uint8_t hp = (uint8_t)(h + c);
                        if (hp >= 0x20u && hp < 0x80u) {
                            /* Soundly invalidate controller ports before early return (Finding 7) */
                            st->port_bit[0] = 255u; st->port_bit[1] = 255u;
                            if (diag) { diag->oracle_read = true; diag->oracle_addr = (uint16_t)((uint16_t)hp << 8); }
                            return val_top();
                        }
                        for (int il = 0; il < 4; il++) {
                            uint64_t ml = slo.w[il];
                            while (ml) {
                                int bl = __builtin_ctzll(ml); ml &= ml - 1;
                                uint16_t a = (uint16_t)(((uint16_t)hp << 8) | (uint8_t)((il << 6) | bl));
                                r = val_join(r, abs_read_addr(st, rom, a, false, diag));
                                if (val_is_top(r) && !diag) {
                                    st->port_bit[0] = 255u; st->port_bit[1] = 255u;
                                    return r;
                                }
                            }
                        }
                    }
                }
            }
            return r;
        }
        case AM_IZX: {
            Val xv = st->x;
            Val r = val_bot();
            for (int ix = 0; ix < 4; ix++) {
                uint64_t mx = xv.w[ix];
                while (mx) {
                    int bx = __builtin_ctzll(mx); mx &= mx - 1;
                    uint8_t p = (uint8_t)(b1 + (uint8_t)((ix << 6) | bx));
                    Val lo = st->ram[p];
                    Val hi = st->ram[(uint8_t)(p + 1u)];
                    bool single = val_count(xv) == 1 && val_count(lo) == 1 && val_count(hi) == 1;
                    if (single) {
                        uint16_t a = (uint16_t)(val_min(lo) | ((uint16_t)val_min(hi) << 8));
                        if (a < 0x2000u && concrete_ram_out) *concrete_ram_out = (int16_t)(a & 0x07FFu);
                        return abs_read_addr(st, rom, a, true, diag);
                    }
                    for (int ih = 0; ih < 4; ih++) {
                        uint64_t mh = hi.w[ih];
                        while (mh) {
                            int bh = __builtin_ctzll(mh); mh &= mh - 1;
                            uint8_t h = (uint8_t)((ih << 6) | bh);
                            if (h >= 0x20u && h < 0x80u) {
                                /* Soundly invalidate controller ports before early return (Finding 7) */
                                st->port_bit[0] = 255u; st->port_bit[1] = 255u;
                                if (diag) { diag->oracle_read = true; diag->oracle_addr = (uint16_t)((uint16_t)h << 8); }
                                return val_top();
                            }
                            for (int il = 0; il < 4; il++) {
                                uint64_t ml = lo.w[il];
                                while (ml) {
                                    int bl = __builtin_ctzll(ml); ml &= ml - 1;
                                    uint16_t a = (uint16_t)(((uint16_t)h << 8) | (uint8_t)((il << 6) | bl));
                                    r = val_join(r, abs_read_addr(st, rom, a, false, diag));
                                    if (val_is_top(r) && !diag) {
                                        st->port_bit[0] = 255u; st->port_bit[1] = 255u;
                                        return r;
                                    }
                                }
                            }
                        }
                    }
                }
            }
            return r;
        }
        default:
            return val_top();
    }
}

/* Check if writing to RAM address r could overwrite the active stack ($0100+S+1 .. $01FF). */
static inline void check_stack_write(const AbsState *st, uint16_t addr, StepDiag *diag) {
    if (!diag || (st->in_reset && !st->reset_nmi_ever)) return;
    if (addr >= 0x2000u) return;
    uint16_t r = addr & 0x07FFu;
    if (r >= 0x0100u && r < 0x0200u) {
        uint8_t off = (uint8_t)(r & 0xFFu);
        if (off > val_min(st->s)) {
            diag->stack_corrupt = true;
        }
    }
}

/* Update provenance after a concrete store of src_reg into RAM address `r` (< 0x800) */
static inline void abs_after_concrete_store(AbsState *st, uint16_t ram_addr, int src_reg,
                                            const Provenance *before) {
    if (src_reg < 0) return;
    int16_t r = (int16_t)(ram_addr & 0x07FFu);
    st->prov.reg_alias[src_reg] = r;
    st->prov.reg_alias_off[src_reg] = 0;
    /* Spill active rom_val_reg to concrete RAM: e.g., `STA zp` before a table dispatch */
    if (before->rom_val_reg == src_reg && before->rom_idx_ram != -1 &&
        !(before->rom_is_izy && (r == before->rom_zp || r == (uint8_t)(before->rom_zp + 1u))) &&
        r != before->rom_idx_ram) {
        st->prov.srom_val_ram     = r;
        st->prov.srom_idx_ram     = before->rom_idx_ram;
        st->prov.srom_idx_ram_off = before->rom_idx_ram_off;
        st->prov.srom_is_izy      = before->rom_is_izy;
        st->prov.srom_zp          = before->rom_zp;
        st->prov.srom_base        = before->rom_base;
        st->prov.srom_mask        = before->rom_mask;
        st->prov.srom_shift       = before->rom_shift;
        st->prov.srom_add_off     = before->rom_add_off;
    }
    /* Copy spilled rom index RAM to another RAM slot across an indexed load/store */
    if (before->srom_val_ram != -1 &&
        before->reg_alias[src_reg] == before->srom_idx_ram &&
        before->reg_alias_off[src_reg] == 0 &&
        !(before->srom_is_izy && (r == before->srom_zp || r == (uint8_t)(before->srom_zp + 1u))) &&
        r != before->srom_val_ram) {
        st->prov.srom_val_ram     = before->srom_val_ram;
        st->prov.srom_idx_ram     = r;
        st->prov.srom_idx_ram_off = before->srom_idx_ram_off;
        st->prov.srom_is_izy      = before->srom_is_izy;
        st->prov.srom_zp          = before->srom_zp;
        st->prov.srom_base        = before->srom_base;
        st->prov.srom_mask        = before->srom_mask;
        st->prov.srom_shift       = before->srom_shift;
        st->prov.srom_add_off     = before->srom_add_off;
    }
}

/* Write to memory for STA/STX/STY */
static inline void abs_mem_write(AbsState *st, const NromRom *rom, AddrMode mode,
                                 uint8_t b1, uint8_t b2,
                                 Val v, int src_reg, StepDiag *diag) {
    Provenance before = st->prov;
    bool touched_ctr[MAX_REL_BUDGET] = { false, false };
    bool touched_reg[MAX_REL_BUDGET] = { false, false };
    bool all_in_reg[MAX_REL_BUDGET]  = { true, true };
    bool used_guard[MAX_REL_BUDGET]  = { false, false };
    Val  old_ctr[MAX_REL_BUDGET];
    bool did_weak = false;
    for (int i = 0; i < st->rel_bud_n; i++) {
        old_ctr[i] = st->ram[st->rel_bud_ctr[i]];
        Val wmask = abs_rel_watch_mask(st->rel_bud_w1[i], st->rel_bud_w2[i]);
        if (mode == AM_IZY && before.izy_guard_zp == (int16_t)b1 &&
            before.izy_guard_y_live && !val_is_bot(before.izy_guard_val) &&
            val_subset(before.izy_guard_val, wmask) &&
            before.izy_guard_lo >= st->rel_bud_lo[i] &&
            before.izy_guard_hi <= st->rel_bud_hi[i]) {
            used_guard[i] = true;
        } else if ((mode == AM_ZPX || mode == AM_ZPY || mode == AM_ABX || mode == AM_ABY) &&
                   before.idx_guard_reg == ((mode == AM_ZPX || mode == AM_ABX) ? REG_X : REG_Y) &&
                   before.idx_guard_zp == (mode == AM_ZPX || mode == AM_ZPY) &&
                   before.idx_guard_base == ((mode == AM_ZPX || mode == AM_ZPY) ? b1 : (uint16_t)(b1 | ((uint16_t)b2 << 8))) &&
                   !val_is_bot(before.idx_guard_val) &&
                   val_subset(before.idx_guard_val, wmask)) {
            used_guard[i] = true;
        }
    }
    switch (mode) {
        case AM_ZP:
            check_stack_write(st, b1, diag);
            {
                Val saved_rd[MAX_REL_DIFF];
                bool keep_rd = (src_reg >= 0 && before.reg_alias[src_reg] == (int16_t)b1);
                if (keep_rd) {
                    for (int i = 0; i < st->rel_diff_n; i++) saved_rd[i] = st->rel_diff[i];
                }
                abs_write_addr(st, b1, v, true, diag);
                if (keep_rd) {
                    uint8_t off = before.reg_alias_off[src_reg];
                    for (int i = 0; i < st->rel_diff_n; i++) {
                        uint16_t ra = st->rel_diff_a[i], rb = st->rel_diff_b[i];
                        if (ra == rb) continue;
                        if (b1 == ra) st->rel_diff[i] = val_meet(st->rel_diff[i], val_rotl(saved_rd[i], off));
                        else if (b1 == rb) st->rel_diff[i] = val_meet(st->rel_diff[i], val_rotr(saved_rd[i], off));
                    }
                }
            }
            abs_after_concrete_store(st, b1, src_reg, &before);
            break;
        case AM_ABS: {
            uint16_t a = (uint16_t)(b1 | ((uint16_t)b2 << 8));
            check_stack_write(st, a, diag);
            {
                uint16_t r = a & 0x07FFu;
                Val saved_rd[MAX_REL_DIFF];
                bool keep_rd = (a < 0x2000u && src_reg >= 0 && before.reg_alias[src_reg] == (int16_t)r);
                if (keep_rd) {
                    for (int i = 0; i < st->rel_diff_n; i++) saved_rd[i] = st->rel_diff[i];
                }
                abs_write_addr(st, a, v, true, diag);
                if (keep_rd) {
                    uint8_t off = before.reg_alias_off[src_reg];
                    for (int i = 0; i < st->rel_diff_n; i++) {
                        uint16_t ra = st->rel_diff_a[i], rb = st->rel_diff_b[i];
                        if (ra == rb) continue;
                        if (r == ra) st->rel_diff[i] = val_meet(st->rel_diff[i], val_rotl(saved_rd[i], off));
                        else if (r == rb) st->rel_diff[i] = val_meet(st->rel_diff[i], val_rotr(saved_rd[i], off));
                    }
                }
            }
            if (a < 0x2000u) abs_after_concrete_store(st, a, src_reg, &before);
            break;
        }
        case AM_ZPX: case AM_ZPY: {
            Val idx = (mode == AM_ZPX) ? st->x : st->y;
            uint8_t ic;
            if (val_is_const(idx, &ic)) {
                uint8_t a = (uint8_t)(b1 + ic);
                abs_write_addr(st, a, v, true, diag);
                abs_after_concrete_store(st, a, src_reg, &before);
            } else {
                did_weak = true;
                if (val_count(idx) == 256 && diag && !st->in_reset) diag->unbounded_write = true;
                for (int i = 0; i < 4; i++) {
                    uint64_t m = idx.w[i];
                    while (m) {
                        int b = __builtin_ctzll(m); m &= m - 1;
                        uint8_t a = (uint8_t)(b1 + (uint8_t)((i << 6) | b));
                        abs_rel_weak_track(st, a, touched_ctr, touched_reg, all_in_reg);
                        abs_write_addr(st, a, v, false, diag);
                    }
                }
            }
            break;
        }
        case AM_ABX: case AM_ABY: {
            Val idx = (mode == AM_ABX) ? st->x : st->y;
            uint16_t base = (uint16_t)(b1 | ((uint16_t)b2 << 8));
            uint8_t ic;
            if (val_is_const(idx, &ic)) {
                uint16_t unfixed = (uint16_t)((base & 0xFF00u) | (uint8_t)(base + ic));
                abs_dummy_read_addr(st, rom, unfixed, true, diag);
                uint16_t a = (uint16_t)(base + ic);
                check_stack_write(st, a, diag);
                abs_write_addr(st, a, v, true, diag);
                if (a < 0x2000u) abs_after_concrete_store(st, a, src_reg, &before);
            } else {
                did_weak = true;
                for (int i = 0; i < 4; i++) {
                    uint64_t m = idx.w[i];
                    while (m) {
                        int b = __builtin_ctzll(m); m &= m - 1;
                        uint8_t iv = (uint8_t)((i << 6) | b);
                        uint16_t unfixed = (uint16_t)((base & 0xFF00u) | (uint8_t)(base + iv));
                        abs_dummy_read_addr(st, rom, unfixed, false, diag);
                        uint16_t a = (uint16_t)(base + iv);
                        check_stack_write(st, a, diag);
                        abs_rel_weak_track(st, a, touched_ctr, touched_reg, all_in_reg);
                        abs_write_addr(st, a, v, false, diag);
                    }
                }
            }
            break;
        }
        case AM_IZY: {
            const Ptr16Slot *ps = ptr16_find_const(st, b1);
            Val yv = st->y;
            uint8_t yc;
            if (ps && ps->count > 0) {
                if (ps->count == 1 && val_is_const(yv, &yc)) {
                    uint16_t base = ps->addrs[0];
                    uint16_t unfixed = (uint16_t)((base & 0xFF00u) | (uint8_t)(base + yc));
                    abs_dummy_read_addr(st, rom, unfixed, true, diag);
                    uint16_t a = (uint16_t)(base + yc);
                    check_stack_write(st, a, diag);
                    abs_write_addr(st, a, v, true, diag);
                    if (a < 0x2000u && src_reg >= 0) {
                        st->prov.reg_alias[src_reg] = (int16_t)(a & 0x07FFu);
                        st->prov.reg_alias_off[src_reg] = 0;
                    }
                    break;
                }
                did_weak = true;
                for (int pi = 0; pi < ps->count; pi++) {
                    uint16_t base = ps->addrs[pi];
                    for (int iy = 0; iy < 4; iy++) {
                        uint64_t my = yv.w[iy];
                        while (my) {
                            int by = __builtin_ctzll(my); my &= my - 1;
                            uint8_t y = (uint8_t)((iy << 6) | by);
                            uint16_t unfixed = (uint16_t)((base & 0xFF00u) | (uint8_t)(base + y));
                            abs_dummy_read_addr(st, rom, unfixed, false, diag);
                            uint16_t a = (uint16_t)(base + y);
                            check_stack_write(st, a, diag);
                            abs_rel_weak_track(st, a, touched_ctr, touched_reg, all_in_reg);
                            abs_write_addr(st, a, v, false, diag);
                        }
                    }
                }
                break;
            }
            Val lo = st->ram[b1];
            Val hi = st->ram[(uint8_t)(b1 + 1u)];
            uint8_t lc, hc;
            if (val_is_const(lo, &lc) && val_is_const(hi, &hc) && val_is_const(yv, &yc)) {
                uint16_t unfixed = (uint16_t)(((uint16_t)hc << 8) | (uint8_t)(lc + yc));
                abs_dummy_read_addr(st, rom, unfixed, true, diag);
                uint16_t a = (uint16_t)((uint16_t)(lc | ((uint16_t)hc << 8)) + yc);
                check_stack_write(st, a, diag);
                abs_write_addr(st, a, v, true, diag);
                if (a < 0x2000u && src_reg >= 0) {
                    st->prov.reg_alias[src_reg] = (int16_t)(a & 0x07FFu);
                    st->prov.reg_alias_off[src_reg] = 0;
                }
                break;
            }
            did_weak = true;
            if (val_count(hi) > 4 && diag && !st->in_reset) {
                diag->unbounded_write = true;
            }
            /* Exact split of (lo + y) into no-carry and carry halves */
            Val sum_noc = val_bot(), sum_car = val_bot();
            for (int iy = 0; iy < 4; iy++) {
                uint64_t my = yv.w[iy];
                while (my) {
                    int by = __builtin_ctzll(my); my &= my - 1;
                    uint8_t y = (uint8_t)((iy << 6) | by);
                    if (y == 0) {
                        sum_noc = val_join(sum_noc, lo);
                    } else {
                        Val lo_noc = val_meet(lo, val_range(0, (uint8_t)(255u - y)));
                        Val lo_car = val_meet(lo, val_range((uint8_t)(256u - y), 255u));
                        if (!val_is_bot(lo_noc)) sum_noc = val_join(sum_noc, val_rotl(lo_noc, y));
                        if (!val_is_bot(lo_car)) sum_car = val_join(sum_car, val_rotl(lo_car, y));
                    }
                }
            }
            /* Unconditional unfixed dummy read for MIzy store at (h << 8) | (sum_noc | sum_car) */
            for (int ih = 0; ih < 4; ih++) {
                uint64_t mh = hi.w[ih];
                while (mh) {
                    int bh = __builtin_ctzll(mh); mh &= mh - 1;
                    uint8_t h = (uint8_t)((ih << 6) | bh);
                    if (h >= 0x20u && h < 0x80u) {
                        if (diag) { diag->dummy_read_reg = true; diag->oracle_read = true; diag->oracle_addr = (uint16_t)((uint16_t)h << 8); }
                        if (h == 0x40u) { st->port_bit[0] = 255u; st->port_bit[1] = 255u; }
                    }
                }
            }
            for (int ih = 0; ih < 4; ih++) {
                uint64_t mh = hi.w[ih];
                while (mh) {
                    int bh = __builtin_ctzll(mh); mh &= mh - 1;
                    uint8_t h = (uint8_t)((ih << 6) | bh);
                    for (int c = 0; c < 2; c++) {
                        Val slo = (c == 0) ? sum_noc : sum_car;
                        if (val_is_bot(slo)) continue;
                        uint8_t hp = (uint8_t)(h + c);
                        if (hp == 0x40u) {
                            if (val_has(slo, 0x14u)) abs_write_addr(st, 0x4014u, v, false, diag);
                            if (val_has(slo, 0x15u)) abs_write_addr(st, 0x4015u, v, false, diag);
                            if (val_has(slo, 0x16u)) { st->port_strobe = 2u; st->port_bit[0] = 255u; st->port_bit[1] = 255u; }
                        }
                        if (hp >= 0x40u) continue;
                        for (int il = 0; il < 4; il++) {
                            uint64_t ml = slo.w[il];
                            while (ml) {
                                int bl = __builtin_ctzll(ml); ml &= ml - 1;
                                uint16_t a = (uint16_t)(((uint16_t)hp << 8) | (uint8_t)((il << 6) | bl));
                                check_stack_write(st, a, diag);
                                abs_rel_weak_track(st, a, touched_ctr, touched_reg, all_in_reg);
                                abs_write_addr(st, a, v, false, diag);
                            }
                        }
                    }
                }
            }
            break;
        }
        case AM_IZX: {
            Val xv = st->x;
            for (int ix = 0; ix < 4; ix++) {
                uint64_t mx = xv.w[ix];
                while (mx) {
                    int bx = __builtin_ctzll(mx); mx &= mx - 1;
                    uint8_t p = (uint8_t)(b1 + (uint8_t)((ix << 6) | bx));
                    Val lo = st->ram[p];
                    Val hi = st->ram[(uint8_t)(p + 1u)];
                    bool single = val_count(xv) == 1 && val_count(lo) == 1 && val_count(hi) == 1;
                    if (single) {
                        uint16_t a = (uint16_t)(val_min(lo) | ((uint16_t)val_min(hi) << 8));
                        check_stack_write(st, a, diag);
                        abs_write_addr(st, a, v, true, diag);
                        if (a < 0x2000u && src_reg >= 0) {
                            st->prov.reg_alias[src_reg] = (int16_t)(a & 0x07FFu);
                            st->prov.reg_alias_off[src_reg] = 0;
                        }
                    } else {
                        did_weak = true;
                        if (val_count(hi) > 4 && diag && !st->in_reset) diag->unbounded_write = true;
                        for (int ih = 0; ih < 4; ih++) {
                            uint64_t mh = hi.w[ih];
                            while (mh) {
                                int bh = __builtin_ctzll(mh); mh &= mh - 1;
                                uint8_t h = (uint8_t)((ih << 6) | bh);
                                if (h == 0x40u) {
                                    if (val_has(lo, 0x14u)) abs_write_addr(st, 0x4014u, v, false, diag);
                                    if (val_has(lo, 0x15u)) abs_write_addr(st, 0x4015u, v, false, diag);
                                    if (val_has(lo, 0x16u)) { st->port_strobe = 2u; st->port_bit[0] = 255u; st->port_bit[1] = 255u; }
                                }
                                if (h >= 0x40u) continue;
                                for (int il = 0; il < 4; il++) {
                                    uint64_t ml = lo.w[il];
                                    while (ml) {
                                        int bl = __builtin_ctzll(ml); ml &= ml - 1;
                                        uint16_t a = (uint16_t)(((uint16_t)h << 8) | (uint8_t)((il << 6) | bl));
                                        check_stack_write(st, a, diag);
                                        abs_rel_weak_track(st, a, touched_ctr, touched_reg, all_in_reg);
                                        abs_write_addr(st, a, v, false, diag);
                                    }
                                }
                            }
                        }
                    }
                }
            }
            break;
        }
        default:
            break;
    }
    if (did_weak && st->rel_bud_n > 0) {
        abs_rel_budget_after_weak(st, touched_ctr, touched_reg, all_in_reg, used_guard, v, old_ctr);
    }
}

/* Single RMW op on Val */
static inline Val abs_rmw_val(OpKind op, Val v, bool cin0, bool cin1,
                              bool *c0, bool *c1, bool *sets_c) {
    *sets_c = false;
    switch (op) {
        case OP_ASL: *sets_c = true; return val_asl(v, c0, c1);
        case OP_LSR: *sets_c = true; return val_lsr(v, c0, c1);
        case OP_ROL: *sets_c = true; return val_rol(v, cin0, cin1, c0, c1);
        case OP_ROR: *sets_c = true; return val_ror(v, cin0, cin1, c0, c1);
        case OP_INC: return val_rotl(v, 1);
        case OP_DEC: return val_rotr(v, 1);
        default: return v;
    }
}

/* Execute one official 6502 instruction at `pc` on `*st_io` (mutated in-place
 * for straight-line ops to avoid 64 KiB copies), emitting 0..N successor states. */
static inline void abs_step_instr(AbsState *st_io, const NromRom *rom,
                                  uint16_t pc, StepEmitFn emit, void *ctx,
                                  StepDiag *diag) {
    if (diag) memset(diag, 0, sizeof(*diag));
    if (abs_is_bot(st_io)) return;
    if (pc < 0x8000u || pc > 0xFFFDu) {
        if (diag) {
            diag->out_of_rom = true;
            diag->r1_pc_range = true;
        }
        return;
    }
    if ((st_io->p_can0 & FLAG_I) != 0) {
        if (diag) diag->r1_irq_clear = true;
    }
    uint8_t opcode = nrom_read(rom, pc);
    InstrInfo inf = CPU6502_TABLE[opcode];
    if (inf.op == OP_ILL) {
        if (diag) diag->illegal_op = true;
        return;
    }
    uint8_t prev_inhibit = st_io->nmi_inhibit;
    if (!st_io->in_reset && st_io->nmi_disabled && (st_io->nmi_en & 2u) != 0) {
        /* Inside an NMI handler after NMI was disabled and re-enabled:
         * only RTI protected by the 1-instruction nmi_inhibit may execute. */
        if (inf.op != OP_RTI || !prev_inhibit) {
            if (diag) diag->side_cond_fail = true;
        }
    }
    st_io->nmi_inhibit = 0;
    uint8_t b1 = (inf.len >= 2) ? nrom_read(rom, (uint16_t)(pc + 1u)) : 0;
    uint8_t b2 = (inf.len >= 3) ? nrom_read(rom, (uint16_t)(pc + 2u)) : 0;
    uint16_t next_pc = (uint16_t)(pc + inf.len);

    AbsState *stp = st_io;
#define st (*stp)

    switch (inf.op) {
        case OP_ORA: case OP_AND: case OP_EOR: {
            int16_t cram = -1;
            int16_t a_alias_before = (st.prov.reg_alias_off[REG_A] == 0) ? st.prov.reg_alias[REG_A] : -1;
            bool keep_rom = (inf.op == OP_AND && inf.mode == AM_IMM &&
                             st.prov.rom_val_reg == REG_A && st.prov.rom_add_off == 0);
            Provenance saved_rom = st.prov;
            Val opv = abs_mem_read(&st, rom, inf.mode, b1, b2, diag, &cram, NULL, NULL, NULL, NULL);
            if (inf.op == OP_ORA)      st.a = val_ora(st.a, opv);
            else if (inf.op == OP_AND) st.a = val_and(st.a, opv);
            else                       st.a = val_eor(st.a, opv);
            abs_set_nz(&st, st.a);
            prov_kill_reg(&st.prov, REG_A);
            prov_kill_flags_nz(&st.prov);
            st.prov.nz_reg = REG_A;
            if (inf.op == OP_AND && inf.mode == AM_IMM && a_alias_before != -1) {
                st.prov.and_ram = a_alias_before;
                st.prov.and_mask = b1;
            }
            if (keep_rom) {
                st.prov.rom_val_reg     = REG_A;
                st.prov.rom_idx_reg     = saved_rom.rom_idx_reg;
                st.prov.rom_idx_ram     = saved_rom.rom_idx_ram;
                st.prov.rom_idx_ram_off = saved_rom.rom_idx_ram_off;
                st.prov.rom_is_izy      = saved_rom.rom_is_izy;
                st.prov.rom_zp          = saved_rom.rom_zp;
                st.prov.rom_base        = saved_rom.rom_base;
                st.prov.rom_mask        = (uint8_t)(saved_rom.rom_mask & b1);
                st.prov.rom_shift       = saved_rom.rom_shift;
                st.prov.rom_add_off     = 0;
            }
            emit(next_pc, &st, ctx);
            break;
        }
        case OP_ADC: case OP_SBC: {
            int16_t op_ram = -1;
            Val opv = abs_mem_read(&st, rom, inf.mode, b1, b2, diag, &op_ram, NULL, NULL, NULL, NULL);
            bool c0, c1, v0, v1;
            bool cin0 = (st.p_can0 & FLAG_C) != 0;
            bool cin1 = (st.p_can1 & FLAG_C) != 0;
            int16_t a_al_before = st.prov.reg_alias[REG_A];
            uint8_t a_off_before = st.prov.reg_alias_off[REG_A];
            Provenance saved_rom = st.prov;
            Val a_in = st.a;
            Val b_eff = (inf.op == OP_ADC) ? opv : val_bitnot(opv);
            st.a = val_adc(a_in, b_eff, cin0, cin1, &c0, &c1, &v0, &v1);
            /* Compute exact carry-split outputs (c_split_0 = sum<256, c_split_1 = sum>=256) */
            Val sc0 = val_bot(), sc1 = val_bot();
            if (c0 && c1) {
                Val small_op = b_eff, big_op = a_in;
                if (val_count(a_in) < val_count(b_eff)) { small_op = a_in; big_op = b_eff; }
                for (int w = 0; w < 4; w++) {
                    uint64_t m = small_op.w[w];
                    while (m) {
                        int b = __builtin_ctzll(m); m &= m - 1;
                        uint8_t y = (uint8_t)((w << 6) | b);
                        for (int ci = 0; ci < 2; ci++) {
                            if ((ci == 0 && !cin0) || (ci == 1 && !cin1)) continue;
                            int yc = (int)y + ci;
                            if (yc == 0) {
                                sc0 = val_join(sc0, big_op);
                            } else if (yc >= 256) {
                                sc1 = val_join(sc1, val_rotl(big_op, (uint8_t)yc));
                            } else {
                                Val lo_part = val_meet(big_op, val_range(0, (uint8_t)(255 - yc)));
                                Val hi_part = val_meet(big_op, val_range((uint8_t)(256 - yc), 255));
                                if (!val_is_bot(lo_part)) sc0 = val_join(sc0, val_rotl(lo_part, (uint8_t)yc));
                                if (!val_is_bot(hi_part)) sc1 = val_join(sc1, val_rotl(hi_part, (uint8_t)yc));
                            }
                        }
                    }
                }
            } else {
                if (c0) sc0 = st.a;
                if (c1) sc1 = st.a;
            }
            abs_set_flag(&st, FLAG_C, c0, c1);
            abs_set_flag(&st, FLAG_V, v0, v1);
            abs_set_nz(&st, st.a);
            prov_kill_reg(&st.prov, REG_A);
            prov_kill_flags_nz(&st.prov);
            prov_kill_flag_c(&st.prov);
            prov_kill_flag_v(&st.prov);
            st.prov.nz_reg = REG_A;
            st.prov.has_c_split = true;
            st.prov.c_split_0 = sc0;
            st.prov.c_split_1 = sc1;
            uint8_t oc_al = 0, ac_al = 0;
            if (a_al_before != -1 && (cin0 != cin1) && val_is_const(opv, &oc_al)) {
                st.prov.reg_alias[REG_A] = a_al_before;
                if (inf.op == OP_ADC)
                    st.prov.reg_alias_off[REG_A] = (uint8_t)(a_off_before + oc_al + (cin1 ? 1u : 0u));
                else
                    st.prov.reg_alias_off[REG_A] = (uint8_t)(a_off_before - oc_al - (cin1 ? 0u : 1u));
            } else if (inf.op == OP_ADC && op_ram != -1 && (cin0 != cin1) && val_is_const(a_in, &ac_al)) {
                st.prov.reg_alias[REG_A] = op_ram;
                st.prov.reg_alias_off[REG_A] = (uint8_t)(ac_al + (cin1 ? 1u : 0u));
            }
            {
                uint8_t oc;
                if (saved_rom.rom_val_reg == REG_A && (cin0 != cin1) && val_is_const(opv, &oc)) {
                    st.prov.rom_val_reg     = REG_A;
                    st.prov.rom_idx_reg     = saved_rom.rom_idx_reg;
                    st.prov.rom_idx_ram     = saved_rom.rom_idx_ram;
                    st.prov.rom_idx_ram_off = saved_rom.rom_idx_ram_off;
                    st.prov.rom_is_izy      = saved_rom.rom_is_izy;
                    st.prov.rom_zp          = saved_rom.rom_zp;
                    st.prov.rom_base        = saved_rom.rom_base;
                    st.prov.rom_mask        = saved_rom.rom_mask;
                    st.prov.rom_shift       = saved_rom.rom_shift;
                    if (inf.op == OP_ADC)
                        st.prov.rom_add_off = (uint8_t)(saved_rom.rom_add_off + oc + (cin1 ? 1u : 0u));
                    else
                        st.prov.rom_add_off = (uint8_t)(saved_rom.rom_add_off - oc - (cin1 ? 0u : 1u));
                }
            }
            emit(next_pc, &st, ctx);
            break;
        }
        case OP_CMP: case OP_CPX: case OP_CPY: {
            int reg = (inf.op == OP_CMP) ? REG_A : (inf.op == OP_CPX ? REG_X : REG_Y);
            int16_t rhs_ram = -1;
            Val opv = abs_mem_read(&st, rom, inf.mode, b1, b2, diag, &rhs_ram, NULL, NULL, NULL, NULL);
            Val rv = *abs_reg_ptr(&st, reg);
            bool c0, c1, z0, z1, n0, n1;
            val_cmp(rv, opv, &c0, &c1, &z0, &z1, &n0, &n1);
            abs_set_flag(&st, FLAG_C, c0, c1);
            abs_set_flag(&st, FLAG_Z, z0, z1);
            abs_set_flag(&st, FLAG_N, n0, n1);
            prov_kill_flags_nz(&st.prov);
            prov_kill_flag_c(&st.prov);
            st.prov.cmp_reg = (int8_t)reg;
            st.prov.cmp_lhs_ram = st.prov.reg_alias[reg];
            st.prov.cmp_lhs_off = st.prov.reg_alias_off[reg];
            st.prov.cmp_rhs_ram = rhs_ram;
            st.prov.cmp_rhs_val = opv;
            if (inf.mode == AM_ABX || inf.mode == AM_ABY) {
                uint16_t base = (uint16_t)(b1 | ((uint16_t)b2 << 8));
                int ireg = (inf.mode == AM_ABX) ? REG_X : REG_Y;
                if (base >= 0x8000u && ireg != reg) {
                    st.prov.cmp_rhs_rom_idx_reg = (int8_t)ireg;
                    st.prov.cmp_rhs_rom_idx_ram = (st.prov.reg_alias_off[ireg] == 0) ? st.prov.reg_alias[ireg] : -1;
                    st.prov.cmp_rhs_rom_base = base;
                }
            }
            emit(next_pc, &st, ctx);
            break;
        }
        case OP_BIT: {
            int16_t cram = -1;
            Val opv = abs_mem_read(&st, rom, inf.mode, b1, b2, diag, &cram, NULL, NULL, NULL, NULL);
            Val ar = val_and(st.a, opv);
            bool z1 = val_has(ar, 0);
            bool z0 = !val_is_bot(ar) && !(ar.w[0] == 1ULL && (ar.w[1] | ar.w[2] | ar.w[3]) == 0);
            bool n0 = (opv.w[0] | opv.w[1]) != 0;
            bool n1 = (opv.w[2] | opv.w[3]) != 0;
            bool v0 = (opv.w[0] | opv.w[2]) != 0;
            bool v1 = (opv.w[1] | opv.w[3]) != 0;
            abs_set_flag(&st, FLAG_Z, z0, z1);
            abs_set_flag(&st, FLAG_N, n0, n1);
            abs_set_flag(&st, FLAG_V, v0, v1);
            prov_kill_flags_nz(&st.prov);
            prov_kill_flag_v(&st.prov);
            st.prov.bit_ram = cram;
            emit(next_pc, &st, ctx);
            break;
        }
        case OP_LDA: case OP_LDX: case OP_LDY: {
            int reg = (inf.op == OP_LDA) ? REG_A : (inf.op == OP_LDX ? REG_X : REG_Y);
            int16_t cram = -1;
            bool is_idx = false; int8_t ireg = -1; uint16_t ibase = 0; bool izp = false;
            Provenance saved_rom = st.prov;
            Val opv = abs_mem_read(&st, rom, inf.mode, b1, b2, diag, &cram,
                                   &is_idx, &ireg, &ibase, &izp);
            bool restore_izy = (reg == REG_Y && cram != -1 &&
                                st.prov.izy_guard_zp >= 0 && cram == st.prov.izy_guard_y_ram);
            *abs_reg_ptr(&st, reg) = opv;
            abs_set_nz(&st, opv);
            prov_kill_reg(&st.prov, reg);
            prov_kill_flags_nz(&st.prov);
            if (restore_izy) st.prov.izy_guard_y_live = true;
            st.prov.reg_alias[reg] = cram;
            st.prov.reg_alias_off[reg] = 0;
            st.prov.nz_reg = (int8_t)reg;
            st.prov.nz_ram = cram;
            if (is_idx && ireg != reg) {
                st.prov.idx_alias_val_reg = (int8_t)reg;
                st.prov.idx_alias_reg = ireg;
                st.prov.idx_alias_base = ibase;
                st.prov.idx_alias_zp = izp;
            }
            if (inf.mode == AM_IZY && reg != REG_Y && st.rel_bud_n > 0) {
                uint16_t ilo = 0, ihi = 0;
                if (abs_izy_ram_bounds(&st, b1, &ilo, &ihi)) {
                    st.prov.izy_alias_reg = (int8_t)reg;
                    st.prov.izy_alias_zp = b1;
                    st.prov.izy_alias_lo = ilo;
                    st.prov.izy_alias_hi = ihi;
                    st.prov.izy_alias_y_ram = (st.prov.reg_alias_off[REG_Y] == 0)
                                              ? st.prov.reg_alias[REG_Y] : -1;
                }
            }
            /* Track indexed ROM reads for backward index refinement */
            if (inf.mode == AM_IZY && reg != REG_Y) {
                st.prov.rom_val_reg = (int8_t)reg;
                st.prov.rom_idx_reg = REG_Y;
                st.prov.rom_idx_ram = st.prov.reg_alias[REG_Y];
                st.prov.rom_idx_ram_off = st.prov.reg_alias_off[REG_Y];
                st.prov.rom_is_izy = true;
                st.prov.rom_zp = b1;
                st.prov.rom_base = 0;
                st.prov.rom_mask = 0xFFu;
                st.prov.rom_shift = 0;
                st.prov.rom_add_off = 0;
            } else if ((inf.mode == AM_ABX && reg != REG_X) || (inf.mode == AM_ABY && reg != REG_Y)) {
                uint16_t base = (uint16_t)(b1 | ((uint16_t)b2 << 8));
                if (base >= 0x8000u) {
                    int r_idx = (inf.mode == AM_ABX) ? REG_X : REG_Y;
                    st.prov.rom_val_reg = (int8_t)reg;
                    st.prov.rom_idx_reg = (int8_t)r_idx;
                    st.prov.rom_idx_ram = st.prov.reg_alias[r_idx];
                    st.prov.rom_idx_ram_off = st.prov.reg_alias_off[r_idx];
                    st.prov.rom_is_izy = false;
                    st.prov.rom_zp = 0;
                    st.prov.rom_base = base;
                    st.prov.rom_mask = 0xFFu;
                    st.prov.rom_shift = 0;
                    st.prov.rom_add_off = 0;
                }
            } else if (cram != -1 && saved_rom.srom_val_ram == cram && saved_rom.srom_idx_ram != -1) {
                st.prov.rom_val_reg     = (int8_t)reg;
                st.prov.rom_idx_reg     = -1;
                st.prov.rom_idx_ram     = saved_rom.srom_idx_ram;
                st.prov.rom_idx_ram_off = saved_rom.srom_idx_ram_off;
                st.prov.rom_is_izy      = saved_rom.srom_is_izy;
                st.prov.rom_zp          = saved_rom.srom_zp;
                st.prov.rom_base        = saved_rom.srom_base;
                st.prov.rom_mask        = saved_rom.srom_mask;
                st.prov.rom_shift       = saved_rom.srom_shift;
                st.prov.rom_add_off     = saved_rom.srom_add_off;
            }
            emit(next_pc, &st, ctx);
            break;
        }
        case OP_STA: case OP_STX: case OP_STY: {
            int reg = (inf.op == OP_STA) ? REG_A : (inf.op == OP_STX ? REG_X : REG_Y);
            abs_mem_write(&st, rom, inf.mode, b1, b2, *abs_reg_ptr(&st, reg), reg, diag);
            emit(next_pc, &st, ctx);
            break;
        }
        case OP_ASL: case OP_LSR: case OP_ROL: case OP_ROR: case OP_INC: case OP_DEC: {
            bool cin0 = (st.p_can0 & FLAG_C) != 0;
            bool cin1 = (st.p_can1 & FLAG_C) != 0;
            bool c0 = false, c1 = false, sets_c = false;
            if (inf.mode == AM_ACC) {
                int16_t a_alias = (st.prov.reg_alias_off[REG_A] == 0) ? st.prov.reg_alias[REG_A] : -1;
                bool keep_rom_asl = (inf.op == OP_ASL && st.prov.rom_val_reg == REG_A &&
                                     st.prov.rom_add_off == 0 && st.prov.rom_shift >= 0 && st.prov.rom_shift < 7);
                bool keep_rom_lsr = (inf.op == OP_LSR && st.prov.rom_val_reg == REG_A &&
                                     st.prov.rom_add_off == 0 && st.prov.rom_shift <= 0 && st.prov.rom_shift > -7);
                Provenance saved_rom = st.prov;
                st.a = abs_rmw_val(inf.op, st.a, cin0, cin1, &c0, &c1, &sets_c);
                if (sets_c) abs_set_flag(&st, FLAG_C, c0, c1);
                abs_set_nz(&st, st.a);
                prov_kill_reg(&st.prov, REG_A);
                prov_kill_flags_nz(&st.prov);
                if (sets_c) {
                    prov_kill_flag_c(&st.prov);
                    if (a_alias != -1) {
                        st.prov.carry_ram = a_alias;
                        st.prov.carry_bit = (inf.op == OP_ASL || inf.op == OP_ROL) ? 7u : 0u;
                    }
                }
                if (keep_rom_asl || keep_rom_lsr) {
                    st.prov.rom_val_reg     = REG_A;
                    st.prov.rom_idx_reg     = saved_rom.rom_idx_reg;
                    st.prov.rom_idx_ram     = saved_rom.rom_idx_ram;
                    st.prov.rom_idx_ram_off = saved_rom.rom_idx_ram_off;
                    st.prov.rom_is_izy      = saved_rom.rom_is_izy;
                    st.prov.rom_zp          = saved_rom.rom_zp;
                    st.prov.rom_base        = saved_rom.rom_base;
                    st.prov.rom_add_off     = 0;
                    if (keep_rom_asl) {
                        st.prov.rom_shift = (int8_t)(saved_rom.rom_shift + 1);
                        st.prov.rom_mask  = (uint8_t)(saved_rom.rom_mask << 1);
                    } else {
                        st.prov.rom_shift = (int8_t)(saved_rom.rom_shift - 1);
                        st.prov.rom_mask  = (uint8_t)(saved_rom.rom_mask >> 1);
                    }
                }
                st.prov.nz_reg = REG_A;
            } else {
                /* Memory RMW: handle single concrete address vs indexed array */
                uint16_t base = (inf.mode == AM_ZP || inf.mode == AM_ZPX)
                                ? b1 : (uint16_t)(b1 | ((uint16_t)b2 << 8));
                bool is_zp = (inf.mode == AM_ZP || inf.mode == AM_ZPX);
                bool has_x = (inf.mode == AM_ZPX || inf.mode == AM_ABX);
                uint8_t xc = 0;
                if (!has_x || val_is_const(st.x, &xc)) {
                    if (inf.mode == AM_ABX) {
                        uint16_t unfixed = (uint16_t)((base & 0xFF00u) | (uint8_t)(base + xc));
                        abs_dummy_read_addr(&st, rom, unfixed, (unfixed != (uint16_t)(base + xc)), diag);
                    }
                    uint16_t a = is_zp ? (uint8_t)(base + xc) : (uint16_t)(base + xc);
                    if (a == 0x4016u && diag) diag->r1_rmw_4016 = true;
                    Val oldv = abs_read_addr(&st, rom, a, true, diag);
                    Val newv = abs_rmw_val(inf.op, oldv, cin0, cin1, &c0, &c1, &sets_c);
                    int rdelta = (inf.op == OP_INC) ? 1 : ((inf.op == OP_DEC) ? -1 : 0);
                    check_stack_write(&st, a, diag);
                    if (a >= 0x2000u && a < 0x8000u) {
                        /* cpu-Bus.antt RMW: Write eff old_val; Write eff new_val (never sets nmi_inhibit) */
                        if (diag) diag->rmw_on_reg = true;
                        abs_write_addr_ex(&st, a, oldv, true, 0, false, diag);
                    }
                    abs_write_addr_ex(&st, a, newv, true, rdelta, false, diag);
                    if (sets_c) abs_set_flag(&st, FLAG_C, c0, c1);
                    abs_set_nz(&st, newv);
                    prov_kill_flags_nz(&st.prov);
                    if (sets_c) prov_kill_flag_c(&st.prov);
                    if (a < 0x2000u) st.prov.nz_ram = (int16_t)(a & 0x07FFu);
                } else {
                    /* Indexed RMW with multi-valued X: apply idx_guard if matching! */
                    bool use_guard = (st.prov.idx_guard_reg == REG_X &&
                                      st.prov.idx_guard_zp == is_zp &&
                                      st.prov.idx_guard_base == base);
                    Val guard = st.prov.idx_guard_val;
                    bool touched_ctr[MAX_REL_BUDGET] = { false, false };
                    bool touched_reg[MAX_REL_BUDGET] = { false, false };
                    bool all_in_reg[MAX_REL_BUDGET]  = { true, true };
                    bool used_g[MAX_REL_BUDGET]      = { false, false };
                    Val  old_ctr[MAX_REL_BUDGET];
                    for (int bi = 0; bi < st.rel_bud_n; bi++) {
                        old_ctr[bi] = st.ram[st.rel_bud_ctr[bi]];
                        Val wmask = abs_rel_watch_mask(st.rel_bud_w1[bi], st.rel_bud_w2[bi]);
                        if (use_guard && !val_is_bot(guard) && val_subset(guard, wmask))
                            used_g[bi] = true;
                    }
                    bool acc_c0 = false, acc_c1 = false;
                    Val acc_res = val_bot();
                    for (int i = 0; i < 4; i++) {
                        uint64_t m = st.x.w[i];
                        while (m) {
                            int b = __builtin_ctzll(m); m &= m - 1;
                            uint8_t xv = (uint8_t)((i << 6) | b);
                            if (inf.mode == AM_ABX) {
                                uint16_t unfixed = (uint16_t)((base & 0xFF00u) | (uint8_t)(base + xv));
                                abs_dummy_read_addr(&st, rom, unfixed, false, diag);
                            }
                            uint16_t a = is_zp ? (uint8_t)(base + xv) : (uint16_t)(base + xv);
                            if (a == 0x4016u && diag) diag->r1_rmw_4016 = true;
                            Val oldv = abs_read_addr(&st, rom, a, false, diag);
                            if (use_guard) oldv = val_meet(oldv, guard);
                            if (val_is_bot(oldv)) continue;
                            bool lc0 = false, lc1 = false;
                            Val newv = abs_rmw_val(inf.op, oldv, cin0, cin1, &lc0, &lc1, &sets_c);
                            if (sets_c) { acc_c0 |= lc0; acc_c1 |= lc1; }
                            acc_res = val_join(acc_res, newv);
                            check_stack_write(&st, a, diag);
                            abs_rel_weak_track(&st, a, touched_ctr, touched_reg, all_in_reg);
                            if (a >= 0x2000u && a < 0x8000u) {
                                if (diag) diag->rmw_on_reg = true;
                                abs_write_addr_ex(&st, a, oldv, false, 0, false, diag);
                            }
                            abs_write_addr_ex(&st, a, newv, false, 0, false, diag);
                        }
                    }
                    if (val_is_bot(acc_res)) return; /* infeasible under guard */
                    if (st.rel_bud_n > 0) {
                        abs_rel_budget_after_weak(&st, touched_ctr, touched_reg, all_in_reg, used_g, acc_res, old_ctr);
                    }
                    if (sets_c) abs_set_flag(&st, FLAG_C, acc_c0, acc_c1);
                    abs_set_nz(&st, acc_res);
                    prov_kill_flags_nz(&st.prov);
                    if (sets_c) prov_kill_flag_c(&st.prov);
                }
            }
            emit(next_pc, &st, ctx);
            break;
        }
        case OP_INX: {
            int16_t al = st.prov.reg_alias[REG_X];
            uint8_t off = st.prov.reg_alias_off[REG_X];
            st.x = val_rotl(st.x, 1); abs_set_nz(&st, st.x);
            prov_kill_reg(&st.prov, REG_X); prov_kill_flags_nz(&st.prov);
            st.prov.reg_alias[REG_X] = al;
            st.prov.reg_alias_off[REG_X] = (al != -1) ? (uint8_t)(off + 1u) : 0;
            st.prov.nz_reg = REG_X;
            emit(next_pc, &st, ctx); break;
        }
        case OP_INY: {
            int16_t al = st.prov.reg_alias[REG_Y];
            uint8_t off = st.prov.reg_alias_off[REG_Y];
            st.y = val_rotl(st.y, 1); abs_set_nz(&st, st.y);
            prov_kill_reg(&st.prov, REG_Y); prov_kill_flags_nz(&st.prov);
            st.prov.reg_alias[REG_Y] = al;
            st.prov.reg_alias_off[REG_Y] = (al != -1) ? (uint8_t)(off + 1u) : 0;
            st.prov.nz_reg = REG_Y;
            emit(next_pc, &st, ctx); break;
        }
        case OP_DEX: {
            int16_t al = st.prov.reg_alias[REG_X];
            uint8_t off = st.prov.reg_alias_off[REG_X];
            st.x = val_rotr(st.x, 1); abs_set_nz(&st, st.x);
            prov_kill_reg(&st.prov, REG_X); prov_kill_flags_nz(&st.prov);
            st.prov.reg_alias[REG_X] = al;
            st.prov.reg_alias_off[REG_X] = (al != -1) ? (uint8_t)(off - 1u) : 0;
            st.prov.nz_reg = REG_X;
            emit(next_pc, &st, ctx); break;
        }
        case OP_DEY: {
            int16_t al = st.prov.reg_alias[REG_Y];
            uint8_t off = st.prov.reg_alias_off[REG_Y];
            st.y = val_rotr(st.y, 1); abs_set_nz(&st, st.y);
            prov_kill_reg(&st.prov, REG_Y); prov_kill_flags_nz(&st.prov);
            st.prov.reg_alias[REG_Y] = al;
            st.prov.reg_alias_off[REG_Y] = (al != -1) ? (uint8_t)(off - 1u) : 0;
            st.prov.nz_reg = REG_Y;
            emit(next_pc, &st, ctx); break;
        }
        case OP_TAX: {
            int16_t al = st.prov.reg_alias[REG_A];
            uint8_t off = st.prov.reg_alias_off[REG_A];
            st.x = st.a; abs_set_nz(&st, st.x);
            prov_kill_reg(&st.prov, REG_X); prov_kill_flags_nz(&st.prov);
            st.prov.reg_alias[REG_X] = al; st.prov.reg_alias_off[REG_X] = off;
            st.prov.nz_reg = REG_X; st.prov.nz_ram = (off == 0) ? al : -1;
            emit(next_pc, &st, ctx); break;
        }
        case OP_TAY: {
            int16_t al = st.prov.reg_alias[REG_A];
            uint8_t off = st.prov.reg_alias_off[REG_A];
            st.y = st.a; abs_set_nz(&st, st.y);
            prov_kill_reg(&st.prov, REG_Y); prov_kill_flags_nz(&st.prov);
            st.prov.reg_alias[REG_Y] = al; st.prov.reg_alias_off[REG_Y] = off;
            st.prov.nz_reg = REG_Y; st.prov.nz_ram = (off == 0) ? al : -1;
            emit(next_pc, &st, ctx); break;
        }
        case OP_TXA: {
            int16_t al = st.prov.reg_alias[REG_X];
            uint8_t off = st.prov.reg_alias_off[REG_X];
            st.a = st.x; abs_set_nz(&st, st.a);
            prov_kill_reg(&st.prov, REG_A); prov_kill_flags_nz(&st.prov);
            st.prov.reg_alias[REG_A] = al; st.prov.reg_alias_off[REG_A] = off;
            st.prov.nz_reg = REG_A; st.prov.nz_ram = (off == 0) ? al : -1;
            emit(next_pc, &st, ctx); break;
        }
        case OP_TYA: {
            int16_t al = st.prov.reg_alias[REG_Y];
            uint8_t off = st.prov.reg_alias_off[REG_Y];
            st.a = st.y; abs_set_nz(&st, st.a);
            prov_kill_reg(&st.prov, REG_A); prov_kill_flags_nz(&st.prov);
            st.prov.reg_alias[REG_A] = al; st.prov.reg_alias_off[REG_A] = off;
            st.prov.nz_reg = REG_A; st.prov.nz_ram = (off == 0) ? al : -1;
            emit(next_pc, &st, ctx); break;
        }
        case OP_TSX:
            st.x = st.s; abs_set_nz(&st, st.x);
            prov_kill_reg(&st.prov, REG_X); prov_kill_flags_nz(&st.prov);
            st.prov.nz_reg = REG_X;
            emit(next_pc, &st, ctx); break;
        case OP_TXS:
            st.s = st.x;
            emit(next_pc, &st, ctx); break;
        case OP_CLC: abs_set_flag(&st, FLAG_C, true,  false); prov_kill_flag_c(&st.prov); emit(next_pc, &st, ctx); break;
        case OP_SEC: abs_set_flag(&st, FLAG_C, false, true);  prov_kill_flag_c(&st.prov); emit(next_pc, &st, ctx); break;
        case OP_CLD: abs_set_flag(&st, FLAG_D, true,  false); emit(next_pc, &st, ctx); break;
        case OP_SED: abs_set_flag(&st, FLAG_D, false, true);  emit(next_pc, &st, ctx); break;
        case OP_CLI: abs_set_flag(&st, FLAG_I, true,  false); emit(next_pc, &st, ctx); break;
        case OP_SEI: abs_set_flag(&st, FLAG_I, false, true);  emit(next_pc, &st, ctx); break;
        case OP_CLV: abs_set_flag(&st, FLAG_V, true,  false); prov_kill_flag_v(&st.prov); emit(next_pc, &st, ctx); break;
        case OP_NOP: emit(next_pc, &st, ctx); break;
        case OP_PHA:
            abs_push(&st, st.a, diag);
            emit(next_pc, &st, ctx); break;
        case OP_PHP: {
            Val pv = val_bot();
            uint8_t must1 = (uint8_t)((st.p_can1 & (uint8_t)~st.p_can0) | FLAG_U | FLAG_B);
            uint8_t free_bits = (uint8_t)((st.p_can0 & st.p_can1) & (uint8_t)~(FLAG_U | FLAG_B));
            for (int p = 0; p < 256; p++) {
                if (((p & (uint8_t)~free_bits) == must1)) val_set(&pv, (uint8_t)p);
            }
            abs_push(&st, pv, diag);
            emit(next_pc, &st, ctx); break;
        }
        case OP_PLA:
            st.a = abs_pull(&st, rom, diag);
            abs_set_nz(&st, st.a);
            prov_kill_reg(&st.prov, REG_A);
            prov_kill_flags_nz(&st.prov);
            st.prov.nz_reg = REG_A;
            emit(next_pc, &st, ctx); break;
        case OP_PLP: {
            Val pv = abs_pull(&st, rom, diag);
            uint8_t c0 = 0, c1 = 0;
            for (int i = 0; i < 4; i++) {
                uint64_t m = pv.w[i];
                while (m) {
                    int b = __builtin_ctzll(m); m &= m - 1;
                    uint8_t p = cpu6502_norm_p((uint8_t)((i << 6) | b));
                    c1 |= p;
                    c0 |= (uint8_t)~p;
                }
            }
            st.p_can0 = c0; st.p_can1 = c1;
            prov_kill_flags_nz(&st.prov);
            prov_kill_flag_c(&st.prov);
            prov_kill_flag_v(&st.prov);
            emit(next_pc, &st, ctx); break;
        }
        case OP_BPL: case OP_BMI: case OP_BVC: case OP_BVS:
        case OP_BCC: case OP_BCS: case OP_BNE: case OP_BEQ: {
            uint16_t target = (uint16_t)(next_pc + (int8_t)b1);
            AbsState st_t = st;
            if (abs_refine_branch(&st_t, rom, inf.op, true)) {
                emit(target, &st_t, ctx);
            }
            if (abs_refine_branch(&st, rom, inf.op, false)) {
                emit(next_pc, &st, ctx);
            }
            break;
        }
        case OP_JMP:
            if (inf.mode == AM_JMP_ABS) {
                uint16_t target = (uint16_t)(b1 | ((uint16_t)b2 << 8));
                emit(target, &st, ctx);
            } else {
                uint16_t ptr = (uint16_t)(b1 | ((uint16_t)b2 << 8));
                uint16_t ptr_hi = (uint16_t)((ptr & 0xFF00u) | ((ptr + 1u) & 0x00FFu));
                Val lo = abs_read_addr(&st, rom, ptr, true, diag);
                Val hi = abs_read_addr(&st, rom, ptr_hi, true, diag);
                if (diag) diag->indirect_jmp = true;
                if (val_count(lo) * val_count(hi) > 32) {
                    if (diag) diag->out_of_rom = true;
                    return;
                }
                for (int ih = 0; ih < 4; ih++) {
                    uint64_t mh = hi.w[ih];
                    while (mh) {
                        int bh = __builtin_ctzll(mh); mh &= mh - 1;
                        uint8_t h = (uint8_t)((ih << 6) | bh);
                        for (int il = 0; il < 4; il++) {
                            uint64_t ml = lo.w[il];
                            while (ml) {
                                int bl = __builtin_ctzll(ml); ml &= ml - 1;
                                uint16_t tgt = (uint16_t)(((uint16_t)h << 8) | (uint8_t)((il << 6) | bl));
                                if (tgt < 0x8000u || tgt > 0xFFFDu) {
                                    if (diag) { diag->out_of_rom = true; diag->r1_pc_range = true; }
                                } else emit(tgt, &st, ctx);
                            }
                        }
                    }
                }
            }
            break;
        case OP_JSR: {
            uint16_t ret = (uint16_t)(next_pc - 1u);
            uint16_t target = (uint16_t)(b1 | ((uint16_t)b2 << 8));
            abs_push(&st, val_const((uint8_t)(ret >> 8)), diag);
            abs_push(&st, val_const((uint8_t)(ret & 0xFFu)), diag);
            emit(target, &st, ctx);
            break;
        }
        case OP_RTS: {
            Val lo = abs_pull(&st, rom, diag);
            Val hi = abs_pull(&st, rom, diag);
            uint8_t lc, hc;
            if (val_is_const(lo, &lc) && val_is_const(hi, &hc)) {
                uint16_t tgt = (uint16_t)((uint16_t)(lc | ((uint16_t)hc << 8)) + 1u);
                if (tgt < 0x8000u || tgt > 0xFFFDu) {
                    if (diag) { diag->out_of_rom = true; diag->r1_pc_range = true; }
                } else emit(tgt, &st, ctx);
            } else {
                if (diag) diag->unbounded_rts = true;
                if (val_count(lo) * val_count(hi) > 32) {
                    if (diag) { diag->out_of_rom = true; diag->r1_pc_range = true; }
                    return;
                }
                for (int ih = 0; ih < 4; ih++) {
                    uint64_t mh = hi.w[ih];
                    while (mh) {
                        int bh = __builtin_ctzll(mh); mh &= mh - 1;
                        uint8_t h = (uint8_t)((ih << 6) | bh);
                        for (int il = 0; il < 4; il++) {
                            uint64_t ml = lo.w[il];
                            while (ml) {
                                int bl = __builtin_ctzll(ml); ml &= ml - 1;
                                uint16_t tgt = (uint16_t)(((uint16_t)h << 8) | (uint8_t)((il << 6) | bl)) + 1u;
                                if (tgt < 0x8000u || tgt > 0xFFFDu) {
                                    if (diag) { diag->out_of_rom = true; diag->r1_pc_range = true; }
                                } else emit(tgt, &st, ctx);
                            }
                        }
                    }
                }
            }
            break;
        }
        case OP_RTI: {
            if (diag) diag->is_rti = true;
            Val pv = abs_pull(&st, rom, diag);
            Val lo = abs_pull(&st, rom, diag);
            Val hi = abs_pull(&st, rom, diag);
            uint8_t c0 = 0, c1 = 0;
            for (int i = 0; i < 4; i++) {
                uint64_t m = pv.w[i];
                while (m) {
                    int b = __builtin_ctzll(m); m &= m - 1;
                    uint8_t p = cpu6502_norm_p((uint8_t)((i << 6) | b));
                    c1 |= p; c0 |= (uint8_t)~p;
                }
            }
            st.p_can0 = c0; st.p_can1 = c1;
            prov_clear(&st.prov);
            if (!st.in_reset) {
                if (st.nmi_en != 2 || !st.nmi_disabled || !st.vbl_cleared) {
                    if (diag) diag->side_cond_fail = true;
                }
            }
            uint8_t lc, hc;
            if (val_is_const(lo, &lc) && val_is_const(hi, &hc)) {
                uint16_t tgt = (uint16_t)(lc | ((uint16_t)hc << 8));
                if (tgt < 0x8000u || tgt > 0xFFFDu) {
                    if (diag) { diag->out_of_rom = true; diag->r1_pc_range = true; }
                } else emit(tgt, &st, ctx);
            } else {
                if (diag) diag->unbounded_rts = true;
            }
            break;
        }
        case OP_BRK: {
            if (diag) diag->r1_brk = true;
            uint16_t ret = (uint16_t)(pc + 2u);
            abs_push(&st, val_const((uint8_t)(ret >> 8)), diag);
            abs_push(&st, val_const((uint8_t)(ret & 0xFFu)), diag);
            Val pv = val_bot();
            uint8_t must1 = (uint8_t)((st.p_can1 & (uint8_t)~st.p_can0) | FLAG_U | FLAG_B);
            uint8_t free_bits = (uint8_t)((st.p_can0 & st.p_can1) & (uint8_t)~(FLAG_U | FLAG_B));
            for (int p = 0; p < 256; p++) {
                if (((p & (uint8_t)~free_bits) == must1)) val_set(&pv, (uint8_t)p);
            }
            abs_push(&st, pv, diag);
            abs_set_flag(&st, FLAG_I, false, true);
            prov_clear(&st.prov);
            if (rom->irq_vec < 0x8000u || rom->irq_vec > 0xFFFDu) {
                if (diag) { diag->out_of_rom = true; diag->r1_pc_range = true; }
            } else emit(rom->irq_vec, &st, ctx);
            break;
        }
        default:
            if (diag) diag->illegal_op = true;
            break;
    }
#undef st
}

/*
 * Macro-step for a recognized return-address table dispatch call at `jsr_pc` (opcode 0x20 target=je.entry).
 * Soundness: splits `in_st` into concrete singletons `A = {i}` for each `i in in_st->a`,
 * then executes JSR followed by the exact straight-line instructions of the dispatcher
 * up to and including JMP (dst_zp), emitting each concrete target and exact post-state!
 */
typedef struct {
    uint16_t pc;
    AbsState st;
    bool     has;
    bool     multi;
} SingleSucc;

static inline void single_succ_cb(uint16_t next_pc, const AbsState *next_st, void *ctx) {
    SingleSucc *s = (SingleSucc *)ctx;
    if (s->has) s->multi = true;
    s->pc = next_pc;
    s->st = *next_st;
    s->has = true;
}

typedef bool (*StepStateCheckFn)(uint16_t pc, const AbsState *st, void *ctx);

typedef struct {
    StepEmitFn emit;
    void      *ctx;
    StepDiag  *diag;
    int        count;
} DispatchEmitCtx;

static inline void dispatch_emit_cb(uint16_t next_pc, const AbsState *next_st, void *vctx) {
    DispatchEmitCtx *dc = (DispatchEmitCtx *)vctx;
    if (next_pc < 0x8000u || next_pc > 0xFFFDu) {
        if (dc->diag) { dc->diag->out_of_rom = true; dc->diag->r1_pc_range = true; }
        return;
    }
    dc->count++;
    dc->emit(next_pc, next_st, dc->ctx);
}

static inline void abs_step_table_dispatch_ex(const AbsState *in_st, const NromRom *rom,
                                              uint16_t jsr_pc, const TableDispatchInfo *je,
                                              StepEmitFn emit, void *ctx,
                                              StepStateCheckFn state_chk, void *chk_ctx,
                                              StepDiag *diag) {
    if (diag) memset(diag, 0, sizeof(*diag));
    if (abs_is_bot(in_st)) return;
    int total_emitted = 0;
    Val av = in_st->a;
    for (int i = 0; i < 4; i++) {
        uint64_t m = av.w[i];
        while (m) {
            int b = __builtin_ctzll(m); m &= m - 1;
            uint8_t idx = (uint8_t)((i << 6) | b);
            AbsState cur = *in_st;
            cur.a = val_const(idx);
            if (cur.prov.reg_alias[REG_A] != -1) {
                cur.ram[cur.prov.reg_alias[REG_A]] = val_meet(
                    cur.ram[cur.prov.reg_alias[REG_A]],
                    val_rotr(cur.a, cur.prov.reg_alias_off[REG_A]));
                if (val_is_bot(cur.ram[cur.prov.reg_alias[REG_A]])) continue;
            }
            if (cur.prov.rom_val_reg == REG_A) {
                if (!abs_refine_rom_idx(&cur, rom, cur.a)) continue;
            }
            SingleSucc sc;
            StepDiag d;
            /* Step JSR je->entry */
            sc.has = false; sc.multi = false;
            abs_step_instr(&cur, rom, jsr_pc, single_succ_cb, &sc, &d);
            abs_diag_merge(diag, &d, true);
            if (!sc.has || sc.multi) {
                if (sc.multi && diag) diag->indirect_jmp = true;
                continue;
            }
            uint16_t pc = sc.pc;
            cur = sc.st;
            /* Step straight-line instructions of dispatcher up to JMP (ind) */
            bool ok = true;
            for (int k = 0; k < je->instr_count; k++) {
                if (state_chk && !state_chk(pc, &cur, chk_ctx)) {
                    ok = false;
                    break;
                }
                if (k == je->instr_count - 1) {
                    /* Final JMP (dst_zp): emit ALL targets (Finding 2) */
                    DispatchEmitCtx dc = { emit, ctx, diag, 0 };
                    abs_step_instr(&cur, rom, pc, dispatch_emit_cb, &dc, &d);
                    /* Intentional indirect jump; forward every other diagnostic */
                    abs_diag_merge(diag, &d, false);
                    total_emitted += dc.count;
                    ok = false;
                    break;
                }
                sc.has = false; sc.multi = false;
                abs_step_instr(&cur, rom, pc, single_succ_cb, &sc, &d);
                abs_diag_merge(diag, &d, true);
                if (!sc.has || sc.multi) {
                    if (sc.multi && diag) diag->indirect_jmp = true;
                    ok = false;
                    break;
                }
                pc = sc.pc;
                cur = sc.st;
            }
            (void)ok;
        }
    }
    if (diag) diag->dispatch_targets = total_emitted;
}

static inline void abs_step_table_dispatch(const AbsState *in_st, const NromRom *rom,
                                           uint16_t jsr_pc, const TableDispatchInfo *je,
                                           StepEmitFn emit, void *ctx, StepDiag *diag) {
    abs_step_table_dispatch_ex(in_st, rom, jsr_pc, je, emit, ctx, NULL, NULL, diag);
}

#endif /* LIFT_VSA_ABS_STEP_H */
