/* clocked.c: see clocked.h. */
#include "clocked.h"

#include <stdio.h>
#include <string.h>

enum { C = 1, Z = 2, I = 4, D = 8, B = 16, U = 32, V = 64, N = 128 };

/* Dots: 341 a line, 262 lines, three to a cycle. The picture chip is LEAD dots ahead when the first
 * cycle begins (ratnes: clock::RELEASE_LEAD); the flag rises in dot 1 of line 241 and falls in dot 1 of
 * line 261, and an odd frame leaves out a dot at the end of line 261 if the picture is on. */
#define LINE 341u
#define FRAME_DOTS (262u * LINE)
#define LEAD 6u
#define FLAG_END (20u * LINE)
#define SKIP_AT (20u * LINE + 338u)

/* Dot d is done at master clock 4 + 4d, counted from power-on, and a cycle has 12 master clocks.
 * The processor sees the NMI line as it is 7 clocks into a cycle, and a read of $2002 the flag as it
 * is 2 clocks into it (ratnes: clock::Timing). */
static uint64_t done_at(uint64_t dot) { return 4u + 4u * dot; }
/* The first cycle at whose clock `at` the dot is done. */
static uint64_t cycle_of(uint64_t dot, uint32_t at) { uint64_t m = done_at(dot); return m <= at ? 0 : (m - at + 11u) / 12u; }

static const uint8_t CYC[256] = {
    7,6,0,0,0,3,5,0,3,2,2,0,0,4,6,0, 2,5,0,0,0,4,6,0,2,4,0,0,0,4,7,0,
    6,6,0,0,3,3,5,0,4,2,2,0,4,4,6,0, 2,5,0,0,0,4,6,0,2,4,0,0,0,4,7,0,
    6,6,0,0,0,3,5,0,3,2,2,0,3,4,6,0, 2,5,0,0,0,4,6,0,2,4,0,0,0,4,7,0,
    6,6,0,0,0,3,5,0,4,2,2,0,5,4,6,0, 2,5,0,0,0,4,6,0,2,4,0,0,0,4,7,0,
    0,6,0,0,3,3,3,0,2,0,2,0,4,4,4,0, 2,6,0,0,4,4,4,0,2,5,2,0,0,5,0,0,
    2,6,2,0,3,3,3,0,2,2,2,0,4,4,4,0, 2,5,0,0,4,4,4,0,2,4,2,0,4,4,4,0,
    2,6,0,0,3,3,5,0,2,2,2,0,4,4,6,0, 2,5,0,0,0,4,6,0,2,4,0,0,0,4,7,0,
    2,6,0,0,3,3,5,0,2,2,2,0,4,4,6,0, 2,5,0,0,0,4,6,0,2,4,0,0,0,4,7,0,
};

/* How many cycles at the end of an instruction are writes: 1 for stores and pushes, 2 for
 * read-modify-write. JSR (two, then one read) and BRK are looked after in `stall`. */
static const uint8_t TAIL[256] = {
    [0x85] = 1, [0x95] = 1, [0x8D] = 1, [0x9D] = 1, [0x99] = 1, [0x81] = 1, [0x91] = 1,
    [0x86] = 1, [0x96] = 1, [0x8E] = 1, [0x84] = 1, [0x94] = 1, [0x8C] = 1, [0x48] = 1, [0x08] = 1,
    [0x06] = 2, [0x16] = 2, [0x0E] = 2, [0x1E] = 2, [0x26] = 2, [0x36] = 2, [0x2E] = 2, [0x3E] = 2,
    [0x46] = 2, [0x56] = 2, [0x4E] = 2, [0x5E] = 2, [0x66] = 2, [0x76] = 2, [0x6E] = 2, [0x7E] = 2,
    [0xC6] = 2, [0xD6] = 2, [0xCE] = 2, [0xDE] = 2, [0xE6] = 2, [0xF6] = 2, [0xEE] = 2, [0xFE] = 2,
};

static const uint16_t RATE[16] = {428, 380, 340, 320, 286, 254, 226, 214, 190, 160, 142, 128, 106, 84, 72, 54};

typedef struct {
    const CkRom *rom;
    CkRun *r;
    CkState *s;
    uint8_t pad[2];
    uint8_t on;       /* the next vertical blank raises an NMI */
    uint8_t gone;     /* a read of $2002 has cleared the next flag, or kept it from rising */
    uint64_t cut;     /* the cycle in which the flag rises: `ratnes` ends its frame after it */
    uint64_t see;     /* the first cycle in which the processor can see its NMI: `cut` or one later */
    uint64_t nmi_at;  /* the cycle in which an NMI was seen already, or CK_NEVER */
    CkError err;
} Ctx;

static int is_get(uint64_t cyc) { return (int)(cyc & 1u); } /* the phase is part of `cyc`: see ck_init */

/* ---- the picture chip's clock */

/* Does what the dots done by master clock `m` do, but for the vertical blank itself. */
static void dots_to(CkState *s, uint64_t m) {
    if (s->seen == 3u || !s->frame) return;
    uint64_t base = s->vbl - FRAME_DOTS; /* where the last flag rose */
    if (!(s->seen & 1u) && m >= done_at(base + FLAG_END)) { s->flag = 0; s->seen |= 1u; }
    if (!(s->seen & 2u) && m >= done_at(base + SKIP_AT)) {
        /* blank f belongs to picture f - 1, and the first picture is even */
        if (!(s->frame & 1u) && (s->mask & 0x18u)) s->vbl--;
        s->seen |= 2u;
    }
}

static void plan(Ctx *c) {
    c->cut = cycle_of(c->s->vbl, 12u);
    c->see = cycle_of(c->s->vbl, 7u);
}

/* The cycle up to which nothing can happen that `run` has to look at. */
static uint64_t quiet_until(const Ctx *c) {
    const CkState *s = c->s;
    uint64_t t = c->cut;
    if (s->frame && !(s->seen & 2u)) t = cycle_of(s->vbl - FRAME_DOTS + SKIP_AT, 7u);
    return c->nmi_at < t ? c->nmi_at : t;
}

static uint64_t nmi_seen(const Ctx *c) { return c->nmi_at != CK_NEVER ? c->nmi_at : c->on ? c->see : CK_NEVER; }

/* ---- the sample channel */

/* The timer's ticks in the cycles up to `upto`. */
static void dmc_ticks(CkState *s, uint64_t upto) {
    while (s->tick <= upto) {
        if (!s->full) { /* nothing but the bit counter moves */
            uint64_t n = (upto - s->tick) / s->period + 1u;
            s->tick += n * s->period;
            s->bits = (uint8_t)(((s->bits + 7u + 8u - (uint32_t)(n & 7u)) & 7u) + 1u);
            return;
        }
        uint64_t t = s->tick;
        s->tick += s->period;
        if (--s->bits) continue;
        s->bits = 8;
        s->full = 0;
        if (s->request != CK_NEVER) continue;
        uint64_t put = t + 1u + (uint64_t)is_get(t + 1u);
        if (s->left) {
            s->kind = 0;
            s->request = put;
            if (t < s->starts) { s->request = s->starts + (is_get(s->starts) ? 0 : 1u); s->kind = 1; }
        } else if (t < s->stops) {
            s->kind = s->stops - t == 1u ? 2 : 0;
            s->request = put;
        } else if (s->loaded && t <= s->loaded + 2u) { /* a sample of one byte, used up at once */
            s->kind = t == s->loaded ? 0 : 2;
            s->request = put;
        }
    }
}

/* The next cycle in which the sample channel asks for a byte, if nobody writes to it. */
static uint64_t dmc_next(const CkState *s) {
    if (s->request != CK_NEVER) return s->request;
    if (!s->full || !(s->left || s->tick <= s->stops || (s->loaded && s->tick <= s->loaded + 2u))) return CK_NEVER;
    return s->tick + (uint64_t)(s->bits - 1u) * s->period + 1u;
}

static void dmc_fetched(CkState *s, uint64_t cyc) {
    dmc_ticks(s, cyc - 1u);
    s->request = CK_NEVER;
    if (s->kind == 1) s->loaded = cyc;
    if (!s->left) return;
    s->full = 1;
    s->left--;
    s->next = (uint16_t)(s->next + 1u) | 0x8000u;
}

static void write_4015(CkState *s, uint64_t cyc, uint8_t v) {
    dmc_ticks(s, cyc - 1u);
    uint64_t then = cyc + (is_get(cyc) ? 3u : 2u);
    if (!(v & 0x10u)) {
        s->left = 0;
        s->stops = then;
        if (s->request != CK_NEVER && s->kind == 1 && s->request > then) s->request = CK_NEVER;
        return;
    }
    if (s->left) return;
    s->left = s->length;
    s->next = s->begin;
    if (s->full) s->starts = then;
    else if (s->request == CK_NEVER) { s->request = then + 1u; s->kind = 1; } /* the first get cycle from `then` on */
}

/* ---- DMA. The machine of https://www.nesdev.org/wiki/DMA, one cycle at a time. Returns the cycles
 * that a sprite DMA takes whose first cycle, `at`, is the read of the next opcode. */
static uint32_t sprite_dma(CkState *s, uint64_t at) {
    uint64_t t = at;
    dmc_ticks(s, at - 1u);
    if (dmc_next(s) > at + 520u) return is_get(at) ? 514u : 513u;
    int moved = 0, have = 0, halted = 0, dmc = 0; /* dmc: 0 none, 1 dummy cycle next, 2 waits to read */
    for (;; t++) {
        dmc_ticks(s, t - 1u);
        int get = is_get(t);
        if (dmc == 0 && s->request <= t) {
            if (s->kind == 2) s->request = CK_NEVER;
            else dmc = 1;
        } else if (dmc == 1) dmc = 2;
        else if (dmc == 2 && get) {
            dmc_fetched(s, t);
            dmc = 0;
            if (moved == 256) return (uint32_t)(t + 1u - at);
            continue;
        }
        if (!halted) { halted = 1; continue; }
        if (moved < 256) {
            if (get && !have) have = 1;
            else if (!get && have) { have = 0; moved++; }
        }
        if (moved == 256 && dmc == 0) return (uint32_t)(t + 1u - at);
    }
}

/* The sample channel stops the processor inside an instruction of `n` cycles that began at `at`, in
 * one of its first `upto` cycles: how many cycles that adds, and in `*from` the cycle that waits. */
static uint32_t stall(CkState *s, uint8_t op, uint64_t at, uint32_t n, uint32_t upto, uint64_t *from) {
    dmc_ticks(s, at + upto - 1u);
    uint64_t t = s->request;
    if (t < at) t = at;
    for (;; t++) {
        uint32_t k = (uint32_t)(t - at);
        if (t - at >= upto) return 0; /* only writes were left: the next instruction waits */
        int writes = op == 0x20 ? (k == 3 || k == 4) : op == 0x00 ? (k >= 2 && k <= 4) : k + TAIL[op] >= n;
        if (s->kind == 2) { /* broken off: it takes one cycle or none */
            s->request = CK_NEVER;
            *from = t;
            return writes ? 0 : 1u;
        }
        if (writes) continue;
        uint32_t extra = 0;
        *from = t;
        do { /* the byte may be used up in the cycle in which it comes: then the next is due at once */
            extra += is_get(t + extra) ? 3u : 4u;
            dmc_fetched(s, t + extra - 1u);
            dmc_ticks(s, t + extra - 1u);
        } while (s->request <= t + extra && s->kind != 2);
        return extra;
    }
}

/* ---- memory */

static const uint8_t *bank_at(const CkRom *rom, const CkState *s) { return rom->prg + ((uint32_t)s->bank * 0x4000u) % rom->prg_len; }

static uint8_t read_status(Ctx *c, uint64_t cyc) {
    CkState *s = c->s;
    uint64_t m = 12u * cyc + 2u, up;
    dots_to(s, m);
    up = done_at(s->vbl);
    uint8_t v = s->flag;
    s->flag = 0;
    if (up <= m + 4u && !c->gone) {
        if (up <= m) v = 1; /* otherwise one dot early: no flag and no NMI this time */
        c->gone = 1;
        if (c->on && up <= m && c->see < cyc) c->nmi_at = c->see;
        c->on = 0;
    }
    return (uint8_t)(v << 7);
}

static uint8_t rd(Ctx *c, uint16_t a, uint64_t cyc) {
    CkState *s = c->s;
    if (a < 0x2000u) return s->ram[a & 0x7FFu];
    if (a >= 0xC000u) return c->rom->prg[c->rom->prg_len - 0x4000u + (a & 0x3FFFu)];
    if (a >= 0x8000u) return bank_at(c->rom, s)[a & 0x3FFFu];
    if (a < 0x4000u && (a & 7u) == 2u) return read_status(c, cyc);
    if (a == 0x4016u || a == 0x4017u) {
        uint32_t k = a & 1u;
        if (s->strobe) return (uint8_t)(0x40u | (c->pad[k] & 1u));
        uint8_t bit = s->shift[k] & 1u;
        s->shift[k] = (uint8_t)(s->shift[k] >> 1 | 0x80u);
        return (uint8_t)(0x40u | bit);
    }
    c->err = CK_UNMODELLED;
    c->r->err_addr = a;
    return 0;
}

static void write_ctrl(Ctx *c, uint8_t v, uint64_t cyc) {
    CkState *s = c->s;
    uint8_t was = s->ctrl;
    dots_to(s, 12u * cyc + 3u);
    if (s->frame == 0 || (s->frame == 1 && !(s->seen & 1u))) return; /* the chip still warms up */
    s->ctrl = v;
    if ((was ^ v) & 0x80u) {
        if (v & 0x80u) {
            dots_to(s, 12u * cyc + 6u);
            if (s->flag || (!c->gone && c->see <= cyc)) c->nmi_at = cyc; /* the flag is up: at once */
            if (!c->gone && c->see > cyc) c->on = 1;
        } else {
            if (c->on && c->see < cyc && c->nmi_at == CK_NEVER) c->nmi_at = c->see;
            c->on = 0;
        }
    }
}

static void wr_io(Ctx *c, uint16_t a, uint8_t v, uint64_t cyc) {
    CkState *s = c->s;
    if (a >= 0x8000u) {
        /* The board has no protection from bus conflicts: https://www.nesdev.org/wiki/UxROM */
        if (c->rom->mapper == 2) s->bank = v & rd(c, a, cyc) & 15u;
        return;
    }
    if (a < 0x4000u) {
        if ((a & 7u) == 0u) write_ctrl(c, v, cyc);
        else if ((a & 7u) == 1u) {
            dots_to(s, 12u * cyc + 7u);
            if (s->frame > 1 || (s->seen & 1u)) s->mask = v;
        }
        return;
    }
    if (a == 0x4014u) s->oam = 1;
    else if (a == 0x4016u) {
        if ((v | s->strobe) & 1u) { s->shift[0] = c->pad[0]; s->shift[1] = c->pad[1]; }
        s->strobe = v & 1u;
    } else if (a == 0x4010u) {
        if (v & 0xC0u) { c->err = CK_UNMODELLED; c->r->err_addr = a; }
        dmc_ticks(s, cyc - 1u);
        s->period = RATE[v & 15u];
    } else if (a == 0x4012u) s->begin = (uint16_t)(0xC000u + v * 64u);
    else if (a == 0x4013u) s->length = (uint16_t)(v * 16u + 1u);
    else if (a == 0x4015u) write_4015(s, cyc, v);
}

/* ---- instructions */

#define RAMAT(ad) s->ram[(ad) & 0x7FFu]
/* The sample channel can stop the processor before the cycle that touches a register. */
#define WAITS do { if (ask < cyc - 1u) { uint64_t f_; uint32_t n_ = (uint32_t)(cyc - start); cyc += stall(s, op, start, n_, n_ - 1u, &f_); ask = dmc_next(s); } } while (0)
#define RD(ad, out) do { uint16_t t_ = (ad); (out) = t_ < 0x2000u ? ram[t_ & 0x7FFu] : t_ >= 0xC000u ? high[t_ & 0x3FFFu] : t_ >= 0x8000u ? low[t_ & 0x3FFFu] : 0; \
        if (t_ >= 0x2000u && t_ < 0x8000u) { WAITS; (out) = rd(c, t_, cyc - 1u); io = 1; } } while (0)
#define WR(ad, val) do { uint16_t t_ = (ad); uint8_t v_ = (val); \
        if (t_ < 0x2000u) { t_ &= 0x7FFu; NOTE(t_, cyc - 1u); if (r->watch && t_ >= r->watch_lo && t_ <= r->watch_hi) { SAVE; r->watch(r->user, s, at, t_, ram[t_], v_); } ram[t_] = v_; } \
        else { if (t_ < 0x8000u) WAITS; wr_io(c, t_, v_, cyc - 1u); low = bank_at(rom, s); io = 1; } } while (0)
#define NOTE(ad, when) do { w_at[nw] = (ad); w_old[nw] = ram[ad]; w_cyc[nw++] = (when); } while (0)
#define SAVE do { s->a = a; s->x = x; s->y = y; s->s = sp; s->p = FLAGS; s->pc = pc; s->cyc = cyc; } while (0)
#define NZ(val) (ng = zr = (val))
#define OP1 code[1]
#define OP2 code[2]
#define ZPW(z) ((uint16_t)(ram[(uint8_t)(z)] | ram[(uint8_t)((z) + 1u)] << 8))
#define ABS16 ((uint16_t)(OP1 | OP2 << 8))
#define CROSS(b, i) do { ad = (uint16_t)((b) + (i)); if ((ad ^ (b)) & 0xFF00u) cyc++; } while (0)
#define A_ZP ad = OP1
#define A_ZX ad = (uint8_t)(OP1 + x)
#define A_ZY ad = (uint8_t)(OP1 + y)
#define A_AB ad = ABS16
#define A_AX do { uint16_t b_ = ABS16; CROSS(b_, x); } while (0)
#define A_AY do { uint16_t b_ = ABS16; CROSS(b_, y); } while (0)
#define A_AXW ad = (uint16_t)(ABS16 + x)
#define A_AYW ad = (uint16_t)(ABS16 + y)
#define A_IX do { uint8_t z_ = (uint8_t)(OP1 + x); ad = ZPW(z_); } while (0)
#define A_IY do { uint8_t z_ = OP1; uint16_t b_ = ZPW(z_); CROSS(b_, y); } while (0)
#define A_IYW do { uint8_t z_ = OP1; ad = (uint16_t)(ZPW(z_) + y); } while (0)

#define DO_ORA a |= m; NZ(a)
#define DO_AND a &= m; NZ(a)
#define DO_EOR a ^= m; NZ(a)
#define DO_LDA a = m; NZ(a)
#define DO_LDX x = m; NZ(x)
#define DO_LDY y = m; NZ(y)
#define DO_ADC do { unsigned t_ = (unsigned)a + m + cf; vf = (uint8_t)((~(a ^ m) & (a ^ t_) & 0x80u) != 0); cf = t_ > 255u; a = (uint8_t)t_; NZ(a); } while (0)
#define DO_SBC m = (uint8_t)~m; DO_ADC
#define DO_CMP cf = a >= m; NZ((uint8_t)(a - m))
#define DO_CPX cf = x >= m; NZ((uint8_t)(x - m))
#define DO_CPY cf = y >= m; NZ((uint8_t)(y - m))
#define DO_BIT zr = m & a; ng = m; vf = (m >> 6) & 1u
#define DO_ASL cf = m >> 7; m = (uint8_t)(m << 1)
#define DO_ROL do { uint8_t in_ = cf; cf = m >> 7; m = (uint8_t)(m << 1 | in_); } while (0)
#define DO_LSR cf = m & 1u; m >>= 1
#define DO_ROR do { uint8_t in_ = cf; cf = m & 1u; m = (uint8_t)(m >> 1 | in_ << 7); } while (0)
#define DO_INC m++
#define DO_DEC m--

#define LOADOP(o, len, A, X) case o: A; RD(ad, m); X; pc += len; break;
#define IMMOP(o, X) case o: m = OP1; X; pc += 2; break;
#define STORE(o, len, A, reg) case o: A; pc += len; WR(ad, reg); break;
#define RMWOP(o, len, A, X) case o: A; RD(ad, m); X; NZ(m); pc += len; WR(ad, m); break;
#define ACCOP(o, X) case o: m = a; X; a = m; NZ(a); pc += 1; break;
#define ALU8(i, z, zx, ab, ax, ay, ix, iy, X) IMMOP(i, X) LOADOP(z, 2, A_ZP, X) LOADOP(zx, 2, A_ZX, X) LOADOP(ab, 3, A_AB, X) \
        LOADOP(ax, 3, A_AX, X) LOADOP(ay, 3, A_AY, X) LOADOP(ix, 2, A_IX, X) LOADOP(iy, 2, A_IY, X)
#define RMW4(z, zx, ab, ax, X) RMWOP(z, 2, A_ZP, X) RMWOP(zx, 2, A_ZX, X) RMWOP(ab, 3, A_AB, X) RMWOP(ax, 3, A_AXW, X)
/* A taken branch that stays in its page polls for interrupts one cycle earlier than anything else. */
#define BRANCH(o, cond) case o: { uint16_t n_ = (uint16_t)(pc + 2u); \
        if (cond) { uint16_t to_ = (uint16_t)(n_ + (int8_t)OP1); if ((to_ ^ n_) & 0xFF00u) cyc += 2u; else { cyc++; early = 1; } pc = to_; } else pc = n_; break; }
#define PUSH(v, when) do { uint16_t t_ = (uint16_t)(0x100u | sp); NOTE(t_, when); ram[t_] = (v); sp--; } while (0)
#define PULL (sp++, ram[0x100u | sp])
#define FLAGS (uint8_t)((ng & 0x80u) | (uint8_t)(vf << 6) | U | (pid & (D | I)) | (zr ? 0 : Z) | cf)
#define SETFLAGS(v) do { uint8_t f_ = (v); ng = f_; zr = (uint8_t)!(f_ & Z); vf = (f_ >> 6) & 1u; cf = f_ & 1u; pid = f_; } while (0)

/* LDA f; ADC r; STA r; JMP back, `k` times over. With v = r plus the carry, a turn makes v + f of it
 * and takes off 255 if that is above 255, for the carry comes back in. */
static void stir(uint32_t f, uint8_t *r, uint8_t *cf, uint64_t k) {
    uint32_t v = (uint32_t)*r + *cf, sum = v;
    if (!k) return;
    if (--k) { sum = v + f; v = (sum & 255u) + (sum >> 8); k--; }
    if (k && v && v < 256u) v = (uint32_t)((v - 1u + (k % 255u) * f) % 255u) + 1u;
    sum = v + f;
    *r = (uint8_t)sum;
    *cf = (uint8_t)(sum >> 8);
}

/* Runs until an NMI is to be taken (1), the vertical blank has begun without one (0), or an error. */
static int run(Ctx *c) {
    const CkRom *rom = c->rom;
    CkState *s = c->s;
    CkRun *r = c->r;
    uint8_t *ram = s->ram;
    const uint8_t *high = rom->prg + rom->prg_len - 0x4000u, *low = bank_at(rom, s);
    uint8_t a = s->a, x = s->x, y = s->y, sp = s->s, m, op, ng, zr, vf, cf, pid, io = 0, early;
    uint16_t pc = s->pc, ad = 0, at, w_at[4];
    uint8_t w_old[4], ramcode[3];
    uint32_t nw;
    int taken = 0;
    uint64_t cyc = s->cyc, n = 0, ask = dmc_next(s), start, stop = quiet_until(c), w_cyc[4];
    SETFLAGS(s->p);
    for (;;) {
        const uint8_t *code;
        if (pc >= 0xC000u) code = high + (pc & 0x3FFFu);
        else if (pc >= 0x8000u) code = low + (pc & 0x3FFFu);
        else {
            if (!(r->allow_ram_code && pc < 0x2000u)) { c->err = CK_PC_OPEN; r->err_pc = pc; break; }
            code = 0;
        }
        if (!code || (pc & 0x3FFFu) > 0x3FFDu) {
            for (uint32_t i = 0; i < 3; i++) ramcode[i] = rd(c, (uint16_t)(pc + i), cyc);
            code = ramcode;
        }
        if (s->oam) { cyc += sprite_dma(s, cyc); s->oam = 0; ask = dmc_next(s); }
        at = pc;
        start = cyc;
        op = code[0];
        if (!CYC[op]) { c->err = CK_BAD_OPCODE; r->err_pc = pc; r->err_addr = op; break; }
        n++;
        if (r->exec && pc >= 0x8000u) r->exec[(pc >= 0xC000u ? rom->prg_len - 0x4000u : (uint32_t)s->bank * 0x4000u % rom->prg_len) + (pc & 0x3FFFu)]++;
        cyc += CYC[op];
        early = 0;
        nw = 0;
        if (ask <= start + 3u && (op == 0xAD || op == 0xBD || op == 0xB9) && (ABS16 & 0xFFFEu) == 0x4016u) {
            /* The read of a controller waits for the sample, so its port hears two reads, before and after
             * the byte is fetched. While the processor's address is there, the port also answers to the low
             * bits of the byte's own: https://www.nesdev.org/wiki/DMA#Register_conflicts */
            dmc_ticks(s, start + 3u);
            if (s->request == start + 3u && s->kind != 2 && !s->strobe) {
                uint32_t port = OP1 & 1u, low5 = s->next & 0x1Fu;
                if (low5 != 0x16u + port) s->shift[port] = (uint8_t)(s->shift[port] >> 1 | 0x80u);
                if (low5 == 0x17u - port) s->shift[port ^ 1u] = (uint8_t)(s->shift[port ^ 1u] >> 1 | 0x80u);
            }
        }
        switch (op) {
            ALU8(0x09, 0x05, 0x15, 0x0D, 0x1D, 0x19, 0x01, 0x11, DO_ORA)
            ALU8(0x29, 0x25, 0x35, 0x2D, 0x3D, 0x39, 0x21, 0x31, DO_AND)
            ALU8(0x49, 0x45, 0x55, 0x4D, 0x5D, 0x59, 0x41, 0x51, DO_EOR)
            ALU8(0x69, 0x65, 0x75, 0x6D, 0x7D, 0x79, 0x61, 0x71, DO_ADC)
            ALU8(0xE9, 0xE5, 0xF5, 0xED, 0xFD, 0xF9, 0xE1, 0xF1, DO_SBC)
            ALU8(0xC9, 0xC5, 0xD5, 0xCD, 0xDD, 0xD9, 0xC1, 0xD1, DO_CMP)
            ALU8(0xA9, 0xA5, 0xB5, 0xAD, 0xBD, 0xB9, 0xA1, 0xB1, DO_LDA)
            IMMOP(0xE0, DO_CPX) LOADOP(0xE4, 2, A_ZP, DO_CPX) LOADOP(0xEC, 3, A_AB, DO_CPX)
            IMMOP(0xC0, DO_CPY) LOADOP(0xC4, 2, A_ZP, DO_CPY) LOADOP(0xCC, 3, A_AB, DO_CPY)
            IMMOP(0xA2, DO_LDX) LOADOP(0xA6, 2, A_ZP, DO_LDX) LOADOP(0xB6, 2, A_ZY, DO_LDX) LOADOP(0xAE, 3, A_AB, DO_LDX) LOADOP(0xBE, 3, A_AY, DO_LDX)
            IMMOP(0xA0, DO_LDY) LOADOP(0xA4, 2, A_ZP, DO_LDY) LOADOP(0xB4, 2, A_ZX, DO_LDY) LOADOP(0xAC, 3, A_AB, DO_LDY) LOADOP(0xBC, 3, A_AX, DO_LDY)
            LOADOP(0x24, 2, A_ZP, DO_BIT) LOADOP(0x2C, 3, A_AB, DO_BIT)
            STORE(0x85, 2, A_ZP, a) STORE(0x95, 2, A_ZX, a) STORE(0x8D, 3, A_AB, a) STORE(0x9D, 3, A_AXW, a) STORE(0x99, 3, A_AYW, a) STORE(0x81, 2, A_IX, a) STORE(0x91, 2, A_IYW, a)
            STORE(0x86, 2, A_ZP, x) STORE(0x96, 2, A_ZY, x) STORE(0x8E, 3, A_AB, x)
            STORE(0x84, 2, A_ZP, y) STORE(0x94, 2, A_ZX, y) STORE(0x8C, 3, A_AB, y)
            RMW4(0x06, 0x16, 0x0E, 0x1E, DO_ASL) RMW4(0x26, 0x36, 0x2E, 0x3E, DO_ROL) RMW4(0x46, 0x56, 0x4E, 0x5E, DO_LSR)
            RMW4(0x66, 0x76, 0x6E, 0x7E, DO_ROR) RMW4(0xC6, 0xD6, 0xCE, 0xDE, DO_DEC) RMW4(0xE6, 0xF6, 0xEE, 0xFE, DO_INC)
            ACCOP(0x0A, DO_ASL) ACCOP(0x2A, DO_ROL) ACCOP(0x4A, DO_LSR) ACCOP(0x6A, DO_ROR)
            case 0xAA: x = a; NZ(x); pc++; break;
            case 0xA8: y = a; NZ(y); pc++; break;
            case 0x8A: a = x; NZ(a); pc++; break;
            case 0x98: a = y; NZ(a); pc++; break;
            case 0xBA: x = sp; NZ(x); pc++; break;
            case 0x9A: sp = x; pc++; break;
            case 0xE8: x++; NZ(x); pc++; break;
            case 0xC8: y++; NZ(y); pc++; break;
            case 0xCA: x--; NZ(x); pc++; break;
            case 0x88: y--; NZ(y); pc++; break;
            case 0x18: cf = 0; pc++; break;
            case 0x38: cf = 1; pc++; break;
            case 0x58: c->err = CK_UNMODELLED; r->err_pc = pc; break; /* there are no IRQs here */
            case 0x78: pid |= I; pc++; break;
            case 0xB8: vf = 0; pc++; break;
            case 0xD8: pid &= (uint8_t)~D; pc++; break;
            case 0xF8: pid |= D; pc++; break;
            case 0xEA: pc++; break;
            case 0x48: PUSH(a, cyc - 1u); pc++; break;
            case 0x08: PUSH(FLAGS | B, cyc - 1u); pc++; break;
            case 0x68: a = PULL; NZ(a); pc++; break;
            case 0x28: { uint8_t f = PULL; SETFLAGS(f); pc++; break; }
            BRANCH(0x10, !(ng & 0x80u)) BRANCH(0x30, ng & 0x80u) BRANCH(0x50, !vf) BRANCH(0x70, vf)
            BRANCH(0x90, !cf) BRANCH(0xB0, cf) BRANCH(0xD0, zr) BRANCH(0xF0, !zr)
            case 0x4C: {
                pc = ABS16;
                if (at < 0x8000u) break;
                uint8_t loop = rom->stirs[(at >= 0xC000u ? rom->prg_len - 0x4000u : (uint32_t)s->bank * 0x4000u % rom->prg_len) + (at & 0x3FFFu)];
                uint64_t till = stop < ask ? stop : ask;
                if (loop && till != CK_NEVER && till > cyc + 64u) {
                    uint32_t turn = loop == 1 ? 12u : 3u;
                    uint64_t k = (till - cyc - 40u) / turn;
                    if (loop == 1) stir(ram[code[-5]], &ram[code[-3]], &cf, k);
                    cyc += turn * k;
                    n += (loop == 1 ? 4u : 1u) * k;
                }
                break;
            }
            case 0x6C: { uint8_t lo, hi; ad = ABS16; RD(ad, lo); RD((uint16_t)((ad & 0xFF00u) | ((ad + 1u) & 0xFFu)), hi); pc = (uint16_t)(lo | hi << 8); break; }
            case 0x20: { uint16_t ret = (uint16_t)(pc + 2u); ad = ABS16; PUSH(ret >> 8, start + 3u); PUSH((uint8_t)ret, start + 4u); pc = ad; break; }
            case 0x60: { uint8_t lo = PULL; uint8_t hi = PULL; pc = (uint16_t)((lo | hi << 8) + 1u); break; }
            case 0x40: { uint8_t f = PULL; SETFLAGS(f); uint8_t lo = PULL; uint8_t hi = PULL; pc = (uint16_t)(lo | hi << 8); break; }
            case 0x00: {
                uint16_t ret = (uint16_t)(pc + 2u);
                PUSH(ret >> 8, start + 2u); PUSH((uint8_t)ret, start + 3u); PUSH(FLAGS | B, start + 4u);
                pid |= I;
                pc = (uint16_t)(high[0x3FFEu] | high[0x3FFFu] << 8);
                break;
            }
            default: c->err = CK_BAD_OPCODE; r->err_pc = at; r->err_addr = op; break;
        }
        if (c->err) break;
        if (cyc > ask) {
            uint64_t from = 0;
            uint32_t len = (uint32_t)(cyc - start), more = 0;
            dmc_ticks(s, cyc - 1u);
            if (s->request < cyc) more = stall(s, op, start, len, len, &from);
            for (uint32_t i = 0; i < nw; i++) if (more && w_cyc[i] >= from) w_cyc[i] += more;
            cyc += more;
            ask = dmc_next(s);
        }
        if (io) {
            io = 0;
            if (c->err) { r->err_pc = at; break; }
            ask = dmc_next(s);
            stop = quiet_until(c);
        }
        if (cyc <= stop) continue;
        if (s->frame && !(s->seen & 2u)) { dots_to(s, 12u * (cyc - 1u) + 7u); plan(c); }
        for (uint32_t i = 0; i < nw; i++)
            if (w_cyc[i] > c->cut && r->late < 8) { r->late_at[r->late] = w_at[i]; r->late_old[r->late++] = w_old[i]; }
        uint64_t seen = nmi_seen(c);
        if (seen != CK_NEVER && seen + 2u + early <= cyc) { taken = 1; break; }
        if (seen > cyc - 1u && c->see <= cyc - 1u) break;
        stop = quiet_until(c);
    }
    SAVE;
    r->instrs += n;
    return taken;
}

static void take_nmi(Ctx *c) {
    CkState *s = c->s;
    uint64_t at, from;
    if (s->oam) { s->cyc += sprite_dma(s, s->cyc); s->oam = 0; }
    at = s->cyc;
    s->ram[0x100u | s->s--] = (uint8_t)(s->pc >> 8);
    s->ram[0x100u | s->s--] = (uint8_t)s->pc;
    s->ram[0x100u | s->s--] = (uint8_t)((s->p & ~B) | U);
    s->p |= I;
    s->pc = (uint16_t)(rd(c, 0xFFFAu, at) | rd(c, 0xFFFBu, at) << 8);
    s->cyc += 7u;
    dmc_ticks(s, s->cyc - 1u);
    if (s->request < s->cyc) s->cyc += stall(s, 0x00, at, 7u, 7u, &from);
}

/* The program up to the next vertical blank. */
static CkError finish(Ctx *c) {
    CkState *s = c->s;
    c->r->late = 0;
    c->nmi_at = CK_NEVER;
    c->on = s->ctrl >> 7;
    plan(c);
    for (;;) {
        int taken = run(c);
        if (c->err) return c->err;
        if (c->see <= s->cyc - 1u) { s->nmi = (uint8_t)taken; break; }
        take_nmi(c); /* one that was switched on while the flag was up */
        c->nmi_at = CK_NEVER;
    }
    s->flag = !c->gone;
    s->vbl += FRAME_DOTS;
    s->seen = 0;
    s->frame++;
    return CK_OK;
}

CkError ck_frame(const CkRom *rom, CkRun *r, CkState *s, uint8_t pad1, uint8_t pad2) {
    Ctx c = {.rom = rom, .r = r, .s = s, .pad = {pad1, pad2}};
    if (s->nmi) { s->nmi = 0; take_nmi(&c); }
    return finish(&c);
}

CkError ck_init(const CkRom *rom, CkRun *r, CkState *s, CkPhase phase, const uint8_t *ram) {
    memset(s, 0, sizeof *s);
    if (ram) memcpy(s->ram, ram, CK_RAM);
    s->s = 0xFD;
    s->p = I | U;
    /* `cyc` counts from 0, or from 1 if the first cycle is a get cycle. */
    uint32_t first = phase.get_first & 1u;
    s->cyc = 7u + first;
    s->vbl = 241u * LINE + 1u - LEAD - phase.dot_offset % 3u + 3u * first;
    s->tick = 1023u;
    s->period = RATE[0];
    s->length = 1;
    s->begin = s->next = 0xC000u;
    s->bits = 8;
    s->request = CK_NEVER;
    Ctx c = {.rom = rom, .r = r, .s = s};
    s->pc = (uint16_t)(rd(&c, 0xFFFCu, 0) | rd(&c, 0xFFFDu, 0) << 8);
    return finish(&c);
}

void ck_sample(const CkRun *r, const CkState *s, uint8_t out[CK_RAM]) {
    memcpy(out, s->ram, CK_RAM);
    for (uint32_t i = r->late; i > 0; i--) out[r->late_at[i - 1u]] = r->late_old[i - 1u];
}

void ck_rebase(CkState *s) {
    /* 2 cycles are 6 dots; the frame's parity stays. */
    uint64_t by = s->cyc / 2u * 2u;
    s->cyc -= by;
    s->vbl -= 3u * by;
    if (s->tick >= by) s->tick -= by; else { dmc_ticks(s, by); s->tick -= by; }
    if (s->request != CK_NEVER) s->request = s->request >= by ? s->request - by : 0;
    s->starts = s->starts > by ? s->starts - by : 0;
    s->stops = s->stops > by ? s->stops - by : 0;
    s->loaded = s->loaded > by ? s->loaded - by : 0;
    s->frame = 2u + (s->frame & 1u);
}

int ck_load(const char *path, CkRom *rom, char *err, size_t errlen) {
    memset(rom, 0, sizeof *rom);
    FILE *f = fopen(path, "rb");
    uint8_t h[16];
    if (!f) { snprintf(err, errlen, "cannot open the image"); return -1; }
    if (fread(h, 1, 16, f) != 16 || memcmp(h, "NES\x1a", 4)) { fclose(f); snprintf(err, errlen, "not an iNES image"); return -1; }
    rom->mapper = (uint8_t)((h[6] >> 4) | (h[7] & 0xF0u));
    rom->prg_len = h[4] * 16384u;
    int ok = (rom->mapper == 0 || rom->mapper == 2) && rom->prg_len && rom->prg_len <= CK_MAX_PRG && !(rom->prg_len & (rom->prg_len - 1u));
    if (ok && (h[6] & 4u)) ok = fseek(f, 512, SEEK_CUR) == 0;
    if (ok) ok = fread(rom->prg, 1, rom->prg_len, f) == rom->prg_len;
    fclose(f);
    if (!ok) { snprintf(err, errlen, "mapper %u with %u bytes of PRG is not supported", rom->mapper, rom->prg_len); return -1; }
    for (uint32_t p = 6; p + 2u < rom->prg_len; p++) {
        const uint8_t *q = rom->prg + p - 6;
        uint32_t cpu = (p & 0x3FFFu) + (p >= rom->prg_len - 0x4000u ? 0xC000u : 0x8000u) - 6u;
        if ((p & 0x3FFFu) < 0x3FFEu && q[6] == 0x4C && (q[7] | q[8] << 8) == (int)cpu + 6) { rom->stirs[p] = 2; continue; }
        rom->stirs[p] = (p & 0x3FFFu) >= 6u && q[0] == 0xA5 && q[2] == 0x65 && q[4] == 0x85 && q[3] == q[5] && q[1] != q[3] && q[6] == 0x4C && (q[7] | q[8] << 8) == (int)cpu;
    }
    return 0;
}

const char *ck_error(CkError e) {
    static const char *const T[] = {"ok", "unofficial opcode", "code outside ROM", "no NMI", "not modelled"};
    return T[e];
}
