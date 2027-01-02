/*
 * core.c — instruction-level driver over the exact interpreter (../exact/lift.c, included
 * verbatim so that this tool and lift-exact execute the same code).
 *
 * Addressing modes: https://www.nesdev.org/wiki/6502_instructions
 * Indirect JMP page wrap: https://www.nesdev.org/wiki/Errata
 */
#include "../exact/lift.c"

#include "core.h"

enum { M_IMP, M_IMM, M_ZP, M_ZPX, M_ZPY, M_ABS, M_ABX, M_ABY, M_IZX, M_IZY, M_REL, M_IND };
enum { A_N = 0, A_R = 1, A_W = 2, A_RW = 3, A_PUSH = 4, A_PULL = 5 };

static uint8_t MODE[256], ACC[256], NPUSH[256], NPULL[256];

static void op(int o, int mode, int acc) {
    MODE[o] = (uint8_t)mode;
    ACC[o] = (uint8_t)acc;
}

void sym_init_tables(void) {
    static const int g1[8] = {M_IZX, M_ZP, M_IMM, M_ABS, M_IZY, M_ZPX, M_ABY, M_ABX};
    for (int aaa = 0; aaa < 8; aaa++) {
        for (int b = 0; b < 8; b++) {
            int o = (aaa << 5) | (b << 2) | 1;
            if (aaa == 4 && b == 2) continue;
            op(o, g1[b], aaa == 4 ? A_W : (g1[b] == M_IMM ? A_N : A_R));
        }
    }
    /* cc=10: ASL ROL LSR ROR STX LDX DEC INC */
    for (int aaa = 0; aaa < 8; aaa++) {
        int base = (aaa << 5) | 2;
        int acc = (aaa == 4) ? A_W : (aaa == 5) ? A_R : A_RW;
        int idx = (aaa == 4 || aaa == 5) ? M_ZPY : M_ZPX;
        op(base | (1 << 2), M_ZP, acc);
        op(base | (3 << 2), M_ABS, acc);
        op(base | (5 << 2), idx, acc);
        if (aaa != 4) op(base | (7 << 2), aaa == 5 ? M_ABY : M_ABX, acc);
    }
    op(0xA2, M_IMM, A_N);
    op(0x24, M_ZP, A_R); op(0x2C, M_ABS, A_R);
    op(0x4C, M_ABS, A_N); op(0x6C, M_IND, A_R);
    op(0x84, M_ZP, A_W); op(0x8C, M_ABS, A_W); op(0x94, M_ZPX, A_W);
    op(0xA0, M_IMM, A_N); op(0xA4, M_ZP, A_R); op(0xAC, M_ABS, A_R);
    op(0xB4, M_ZPX, A_R); op(0xBC, M_ABX, A_R);
    op(0xC0, M_IMM, A_N); op(0xC4, M_ZP, A_R); op(0xCC, M_ABS, A_R);
    op(0xE0, M_IMM, A_N); op(0xE4, M_ZP, A_R); op(0xEC, M_ABS, A_R);
    NPUSH[0x48] = 1; NPUSH[0x08] = 1; NPUSH[0x20] = 2; NPUSH[0x00] = 3;
    NPULL[0x68] = 1; NPULL[0x28] = 1; NPULL[0x60] = 2; NPULL[0x40] = 3;
}

static inline uint16_t rd16_prg(const LiftRom *rom, uint16_t pc) {
    return (uint16_t)(rom->prg[pc & 0x7FFFu] | ((uint16_t)rom->prg[(uint16_t)(pc + 1u) & 0x7FFFu] << 8));
}

static inline void add_r(SymAccess *a, uint32_t addr) {
    if (addr < 0x2000u && a->nr < 4) a->r[a->nr++] = (uint16_t)(addr & 0x7FFu);
}

static inline void add_w(SymAccess *a, uint32_t addr) {
    if (addr < 0x2000u && a->nw < 3) a->w[a->nw++] = (uint16_t)(addr & 0x7FFu);
}

void sym_decode(const LiftRom *rom, const LiftState *st, SymAccess *out) {
    out->nr = 0;
    out->nw = 0;
    uint16_t pc = st->pc;
    if (pc < 0x8000u) return;
    uint8_t o = rom->prg[pc & 0x7FFFu];
    uint16_t opnd_pc = (uint16_t)(pc + 1u);
    uint32_t eff = 0x10000u;
    switch (MODE[o]) {
        case M_ZP: eff = rom->prg[opnd_pc & 0x7FFFu]; break;
        case M_ZPX: eff = (uint8_t)(rom->prg[opnd_pc & 0x7FFFu] + st->x); break;
        case M_ZPY: eff = (uint8_t)(rom->prg[opnd_pc & 0x7FFFu] + st->y); break;
        case M_ABS: eff = rd16_prg(rom, opnd_pc); break;
        case M_ABX: eff = (uint16_t)(rd16_prg(rom, opnd_pc) + st->x); break;
        case M_ABY: eff = (uint16_t)(rd16_prg(rom, opnd_pc) + st->y); break;
        case M_IZX: {
            uint8_t p = (uint8_t)(rom->prg[opnd_pc & 0x7FFFu] + st->x);
            add_r(out, p);
            add_r(out, (uint8_t)(p + 1u));
            eff = (uint16_t)(st->ram[p] | ((uint16_t)st->ram[(uint8_t)(p + 1u)] << 8));
            break;
        }
        case M_IZY: {
            uint8_t p = rom->prg[opnd_pc & 0x7FFFu];
            add_r(out, p);
            add_r(out, (uint8_t)(p + 1u));
            eff = (uint16_t)((st->ram[p] | ((uint16_t)st->ram[(uint8_t)(p + 1u)] << 8)) + st->y);
            break;
        }
        case M_IND: {
            uint16_t p = rd16_prg(rom, opnd_pc);
            add_r(out, p);
            add_r(out, (uint16_t)((p & 0xFF00u) | ((p + 1u) & 0xFFu)));
            break;
        }
        default: break;
    }
    if (eff < 0x10000u && MODE[o] != M_IND) {
        int acc = ACC[o];
        if (acc & A_R) add_r(out, eff);
        if (acc & A_W) add_w(out, eff);
    }
    for (int i = 0; i < NPUSH[o]; i++) add_w(out, 0x100u | (uint8_t)(st->s - i));
    for (int i = 0; i < NPULL[o]; i++) add_r(out, 0x100u | (uint8_t)(st->s + 1 + i));
}

/* Run one instruction with the hook's bookkeeping around it. Returns exec_one's result. */
static inline int hooked_exec(ExecCtx *ctx, SymHook *h) {
    if (!h) return exec_one(ctx);
    LiftState *st = ctx->st;
    if (h->cover) h->cover[st->pc >> 3] |= (uint8_t)(1u << (st->pc & 7u));
    if (h->xy) {
        uint8_t *r = h->xy + 6u * st->pc;
        if (st->x < r[0]) r[0] = st->x;
        if (st->x > r[1]) r[1] = st->x;
        if (st->y < r[2]) r[2] = st->y;
        if (st->y > r[3]) r[3] = st->y;
        if (st->s < r[4]) r[4] = st->s;
        if (st->s > r[5]) r[5] = st->s;
    }
    if (!h->track_live) {
        /* Fast path: only instructions that write memory need decoding. */
        uint8_t o = st->pc >= 0x8000u ? ctx->rom->prg[st->pc & 0x7FFFu] : 0;
        if (!(ACC[o] & A_W) && !NPUSH[o]) return exec_one(ctx);
    }
    SymAccess acc;
    sym_decode(ctx->rom, st, &acc);
    uint16_t pc = st->pc;
    if (h->track_live) {
        for (int i = 0; i < acc.nr; i++) {
            if (!bits_has(h->written, acc.r[i])) bits_set(h->live_in, acc.r[i]);
        }
    }
    uint8_t old[3];
    for (int i = 0; i < acc.nw; i++) old[i] = st->ram[acc.w[i]];
    int r = exec_one(ctx);
    for (int i = 0; i < acc.nw; i++) {
        uint16_t a = acc.w[i];
        if (h->wlo) {
            if (a < h->wlo[pc]) h->wlo[pc] = a;
            if (a > h->whi[pc]) h->whi[pc] = a;
        }
        if (h->track_live) bits_set(h->written, a);
        if (bits_has(h->watch, a)) {
            if (h->nev < SYM_MAX_EV) {
                SymWrite *e = &h->ev[h->nev++];
                e->pc = pc;
                e->addr = a;
                e->old_val = old[i];
                e->new_val = st->ram[a];
            } else {
                h->overflow = 1;
            }
        }
    }
    return r;
}

LiftError sym_step(const LiftRom *rom, const LiftConfig *cfg, LiftState *state, uint8_t pad1,
                   uint8_t pad2, SymHook *hook) {
    LiftConfig def = lift_default_config();
    if (!cfg) cfg = &def;
    ExecCtx ctx;
    memset(&ctx, 0, sizeof(ctx));
    ctx.rom = rom;
    ctx.cfg = cfg;
    ctx.st = state;
    ctx.pads[0] = pad1;
    ctx.pads[1] = pad2;
    ctx.prng = cfg->seed;
    ctx.min_sp = state->s;
    ctx.max_sp = state->s;
    ctx.sp_check_active = 1;
    if (hook) {
        hook->nev = 0;
        hook->overflow = 0;
        hook->stopped = 0;
    }
    if (!state->nmi_enabled) return LIFT_ERR_NMI_NOT_ENABLED;
    uint16_t expected_ret_pc = state->idle_pc;
    uint8_t expected_ret_s = state->s;
    state->vblank = 1u;
    uint8_t s_entry = state->s;
    uint8_t old_stack[3];
    for (int i = 0; i < 3; i++) old_stack[i] = state->ram[0x100u | (uint8_t)(s_entry - i)];
    push(&ctx, (uint8_t)(state->pc >> 8), state->pc);
    push(&ctx, (uint8_t)(state->pc & 0xFFu), state->pc);
    push(&ctx, (uint8_t)((state->p & ~LIFT_FLAG_B) | LIFT_FLAG_U), state->pc);
    /* The NMI entry's three pushes are attributed to the vector address $FFFA. */
    for (int i = 0; hook && i < 3; i++) {
        uint16_t a = (uint16_t)(0x100u | (uint8_t)(s_entry - i));
        if (bits_has(hook->watch, a) && hook->nev < SYM_MAX_EV) {
            SymWrite *e = &hook->ev[hook->nev++];
            e->pc = 0xFFFAu;
            e->addr = a;
            e->old_val = old_stack[i];
            e->new_val = state->ram[a];
        }
    }
    state->p |= LIFT_FLAG_I;
    uint16_t nmi_vec = (uint16_t)(rom->prg[0x7FFAu] | ((uint16_t)rom->prg[0x7FFBu] << 8));
    check_jump_target(&ctx, nmi_vec, 0xFFFAu);
    state->pc = nmi_vec;
    if (ctx.err != LIFT_OK) return ctx.err;
    uint32_t limit = cfg->max_instrs ? cfg->max_instrs : 500000u;
    while (ctx.instr_count < limit) {
        if (hook && hook->stop_pc >= 0 && state->pc == (uint16_t)hook->stop_pc) {
            hook->stopped = 1;
            return LIFT_OK;
        }
        int is_rti = hooked_exec(&ctx, hook);
        ctx.instr_count++;
        if (ctx.err != LIFT_OK) return ctx.err;
        if (is_rti) {
            if (cfg->check_side_conds) {
                if (state->pc != expected_ret_pc || state->s != expected_ret_s) return LIFT_ERR_RTI_BAD_RETURN;
                if (!state->nmi_enabled) return LIFT_ERR_NMI_DISABLED_AT_RTI;
                if (!ctx.saw_disable_nmi || !ctx.saw_read_2002_after_disable || !ctx.saw_enable_nmi)
                    return LIFT_ERR_NO_2002_READ;
            }
            return LIFT_OK;
        }
    }
    return LIFT_ERR_STEP_LIMIT;
}

int sym_run_routine(const LiftRom *rom, const LiftConfig *cfg, LiftState *st, int exit_pc,
                    uint8_t s0, uint32_t limit, SymHook *hook) {
    LiftConfig def = lift_default_config();
    if (!cfg) cfg = &def;
    ExecCtx ctx;
    memset(&ctx, 0, sizeof(ctx));
    ctx.rom = rom;
    ctx.cfg = cfg;
    ctx.st = st;
    ctx.min_sp = st->s;
    ctx.max_sp = st->s;
    ctx.sp_check_active = 1;
    /* Mid-handler: NMI already disabled and $2002 read by the time game code runs. */
    ctx.saw_disable_nmi = 1;
    ctx.saw_read_2002_after_disable = 1;
    if (hook) {
        hook->nev = 0;
        hook->overflow = 0;
    }
    for (uint32_t n = 0; n < limit; n++) {
        if (exit_pc >= 0 && st->pc == (uint16_t)exit_pc) return 0;
        uint8_t o = (st->pc >= 0x8000u) ? rom->prg[st->pc & 0x7FFFu] : 0;
        hooked_exec(&ctx, hook);
        if (ctx.err != LIFT_OK) return 2;
        if (exit_pc < 0 && o == 0x60 && st->s > s0) return 0;
    }
    return 1;
}
