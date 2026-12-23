/* banked.c: see banked.h. */
#include "banked.h"

#include <stdio.h>
#include <string.h>

/* NTSC, in CPU cycles after the start of vertical blank: https://www.nesdev.org/wiki/Cycle_reference_chart */
#define FRAME_CYCLES 29781u  /* 29,780.5 on average */
#define FIRST_BLANK 27384u   /* after power-on */
#define VBLANK_CYCLES 2273u  /* 20 lines of 341 dots; then all of $2002's flags are cleared */

enum { C = 1, Z = 2, I = 4, D = 8, B = 16, U = 32, V = 64, N = 128 };

enum Mode { BAD, IMP, ACC, IMM, ZP, ZX, ZY, IX, IY, IYW, AB, AX, AXW, AY, AYW, REL, IND };

/* Addressing mode and base cycles of the official opcodes. IYW, AXW and AYW always take the
 * extra cycle (stores and read-modify-write). https://www.nesdev.org/wiki/6502_cycle_times */
static const uint8_t MODE[256] = {
    [0x00] = IMP, [0x01] = IX, [0x05] = ZP, [0x06] = ZP, [0x08] = IMP, [0x09] = IMM, [0x0A] = ACC, [0x0D] = AB, [0x0E] = AB,
    [0x10] = REL, [0x11] = IY, [0x15] = ZX, [0x16] = ZX, [0x18] = IMP, [0x19] = AY, [0x1D] = AX, [0x1E] = AXW,
    [0x20] = AB, [0x21] = IX, [0x24] = ZP, [0x25] = ZP, [0x26] = ZP, [0x28] = IMP, [0x29] = IMM, [0x2A] = ACC, [0x2C] = AB, [0x2D] = AB, [0x2E] = AB,
    [0x30] = REL, [0x31] = IY, [0x35] = ZX, [0x36] = ZX, [0x38] = IMP, [0x39] = AY, [0x3D] = AX, [0x3E] = AXW,
    [0x40] = IMP, [0x41] = IX, [0x45] = ZP, [0x46] = ZP, [0x48] = IMP, [0x49] = IMM, [0x4A] = ACC, [0x4C] = AB, [0x4D] = AB, [0x4E] = AB,
    [0x50] = REL, [0x51] = IY, [0x55] = ZX, [0x56] = ZX, [0x58] = IMP, [0x59] = AY, [0x5D] = AX, [0x5E] = AXW,
    [0x60] = IMP, [0x61] = IX, [0x65] = ZP, [0x66] = ZP, [0x68] = IMP, [0x69] = IMM, [0x6A] = ACC, [0x6C] = IND, [0x6D] = AB, [0x6E] = AB,
    [0x70] = REL, [0x71] = IY, [0x75] = ZX, [0x76] = ZX, [0x78] = IMP, [0x79] = AY, [0x7D] = AX, [0x7E] = AXW,
    [0x81] = IX, [0x84] = ZP, [0x85] = ZP, [0x86] = ZP, [0x88] = IMP, [0x8A] = IMP, [0x8C] = AB, [0x8D] = AB, [0x8E] = AB,
    [0x90] = REL, [0x91] = IYW, [0x94] = ZX, [0x95] = ZX, [0x96] = ZY, [0x98] = IMP, [0x99] = AYW, [0x9A] = IMP, [0x9D] = AXW,
    [0xA0] = IMM, [0xA1] = IX, [0xA2] = IMM, [0xA4] = ZP, [0xA5] = ZP, [0xA6] = ZP, [0xA8] = IMP, [0xA9] = IMM, [0xAA] = IMP, [0xAC] = AB, [0xAD] = AB, [0xAE] = AB,
    [0xB0] = REL, [0xB1] = IY, [0xB4] = ZX, [0xB5] = ZX, [0xB6] = ZY, [0xB8] = IMP, [0xB9] = AY, [0xBA] = IMP, [0xBC] = AX, [0xBD] = AX, [0xBE] = AY,
    [0xC0] = IMM, [0xC1] = IX, [0xC4] = ZP, [0xC5] = ZP, [0xC6] = ZP, [0xC8] = IMP, [0xC9] = IMM, [0xCA] = IMP, [0xCC] = AB, [0xCD] = AB, [0xCE] = AB,
    [0xD0] = REL, [0xD1] = IY, [0xD5] = ZX, [0xD6] = ZX, [0xD8] = IMP, [0xD9] = AY, [0xDD] = AX, [0xDE] = AXW,
    [0xE0] = IMM, [0xE1] = IX, [0xE4] = ZP, [0xE5] = ZP, [0xE6] = ZP, [0xE8] = IMP, [0xE9] = IMM, [0xEA] = IMP, [0xEC] = AB, [0xED] = AB, [0xEE] = AB,
    [0xF0] = REL, [0xF1] = IY, [0xF5] = ZX, [0xF6] = ZX, [0xF8] = IMP, [0xF9] = AY, [0xFD] = AX, [0xFE] = AXW,
};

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

typedef struct {
    const BkRom *rom;
    BkRun *r;
    BkState *s;
    uint8_t pad[2];
    uint32_t place;   /* physical place of the instruction that runs */
    uint16_t at;      /* its CPU address */
    uint8_t reset;    /* 1 while the reset routine runs: vertical blank comes when polled for */
    uint32_t blanks;  /* vertical blanks that began during this step, after the first */
    uint8_t enabled;  /* 1 once this step has switched NMI on */
    uint8_t fresh;    /* 1 during the instruction that did so */
    int left;         /* instructions until the step is cut, or -1 */
#ifdef BK_TRANSLATED  /* trans.inc */
    const uint8_t *map[8], *low, *prg; /* memory by pages of 8 KiB, the bank at $8000, all of PRG ROM */
    const uint16_t *index[8];          /* the blocks that begin there */
    uint16_t pc;
    uint8_t sp, lowest, vf, pid;
    uint8_t ready, hand, off;          /* set up; leave after this instruction; no more in this step */
    BkError err;
#endif
} Ctx;

static uint32_t prg_offset(const BkRom *rom, const BkState *s, uint16_t addr) {
    if (rom->mapper == 0) return (uint32_t)(addr - 0x8000u) % rom->prg_len;
    uint32_t banks = rom->prg_len / 0x4000u, b = s->m_prg & 15u, bank;
    switch ((s->m_ctrl >> 2) & 3u) {
        case 2: bank = addr < 0xC000u ? 0u : b; break;
        case 3: bank = addr < 0xC000u ? b : banks - 1u; break;
        default: bank = (b & 14u) | (addr >= 0xC000u); break;
    }
    return (bank % banks) * 0x4000u + (addr & 0x3FFFu);
}

static int wram_on(const BkRom *rom, const BkState *s) { return rom->mapper == 1 && !(s->m_prg & 16u); }

uint32_t bk_phys(const BkRom *rom, const BkState *s, uint16_t addr) {
    if (addr >= 0x8000u) return prg_offset(rom, s, addr);
    if (addr >= 0x6000u) return BK_PHYS_WRAM + (addr - 0x6000u);
    return BK_PHYS_RAM + (addr & 0x7FFu);
}

/* Vertical blanks since power-on by this cycle, and the cycle at which the nth begins (n >= 1). */
static uint32_t blanks_by(uint64_t cycles) {
    return cycles < FIRST_BLANK ? 0u : (uint32_t)((2u * (cycles - FIRST_BLANK)) / (2u * FRAME_CYCLES - 1u)) + 1u;
}
static uint64_t blank_at(uint32_t n) { return FIRST_BLANK + ((uint64_t)(n - 1u) * (2u * FRAME_CYCLES - 1u) + 1u) / 2u; }

/* Is sprite 0 drawn, as far as this model knows: rendering on, and the sprite on the screen? */
static int sprite0(const BkRun *r, const BkState *s) {
    return (s->mask & 0x18u) == 0x18u && s->spr_y < 0xEFu && s->spr_tile != r->miss_tile;
}

/* Advance the picture to the step's present cycle: later vertical blanks set the flag again. */
static void picture(Ctx *c) {
    if (c->reset) return;
    while (c->r->cycles >= (uint64_t)(c->blanks + 1u) * FRAME_CYCLES) {
        c->blanks++;
        c->s->vblank = 1;
        c->s->hit = (uint8_t)sprite0(c->r, c->s);
        if (c->enabled && c->s->nmi_on && c->r->cut == BK_CUT_OWN && c->left < 0) c->left = 0;
    }
}

static uint8_t status(Ctx *c) {
    uint8_t v = 0;
    if (c->reset) {
        uint32_t n = blanks_by(c->r->cycles);
        if (n > c->blanks) { c->blanks = n; c->s->vblank = 1; }
        if (n && c->r->cycles - blank_at(n) >= VBLANK_CYCLES) c->s->vblank = 0;
        if (c->s->vblank) v = 0x80u;
    } else {
        picture(c);
        uint64_t t = c->r->cycles - (uint64_t)c->blanks * FRAME_CYCLES;
        if (t >= VBLANK_CYCLES) c->s->vblank = 0;
        if (c->s->vblank) v |= 0x80u;
        /* Sprite 0's flag stays from its dot in one frame to the end of the next vertical blank. Line 0
         * of the picture is 21 lines after the blank began, a sprite is drawn one line below its Y, and
         * a line has 341 dots, three to a cycle: https://www.nesdev.org/wiki/PPU_OAM#Sprite_0_hits */
        uint64_t dot = 341u * (22u + (uint64_t)c->s->spr_y + c->r->hit_row) + c->s->spr_x + c->r->hit_col;
        if (t < VBLANK_CYCLES ? c->s->hit : (sprite0(c->r, c->s) && 3u * t >= dot)) v |= 0x40u;
    }
    c->s->vblank = 0;
    c->s->ppu_w = 0;
    return v;
}

static void latch(Ctx *c) {
    BkState *s = c->s;
    if (c->r->pads && !c->reset) {
        picture(c);
        c->pad[0] = c->blanks < c->r->npads ? c->r->pads[c->blanks][0] : 0;
        c->pad[1] = c->blanks < c->r->npads ? c->r->pads[c->blanks][1] : 0;
    }
    s->shift[0] = c->pad[0];
    s->shift[1] = c->pad[1];
}

/* $2007 outside of rendering: https://www.nesdev.org/wiki/PPU_registers#PPUDATA */
static uint8_t ppudata(Ctx *c) {
    BkState *s = c->s;
    uint8_t v = s->ppu_buf;
    s->ppu_buf = s->ppu_v < 0x2000u && c->rom->chr_len ? c->rom->chr[s->ppu_v] : 0;
    s->ppu_v = (uint16_t)((s->ppu_v + (s->ppu_inc ? 32u : 1u)) & 0x3FFFu);
    return v;
}

static uint8_t rd(Ctx *c, uint16_t a) {
    BkState *s = c->s;
    if (a < 0x2000u) return s->ram[a & 0x7FFu];
    if (a >= 0x8000u) return c->rom->prg[prg_offset(c->rom, s, a)];
    if (a >= 0x6000u) return wram_on(c->rom, s) ? s->wram[a - 0x6000u] : (uint8_t)(a >> 8);
    if (a < 0x4000u) return (a & 7u) == 2u ? status(c) : (a & 7u) == 7u ? ppudata(c) : 0;
    if (a == 0x4016u || a == 0x4017u) {
        int k = a & 1;
        if (s->strobe) latch(c);
        uint8_t bit = s->shift[k] & 1u;
        if (!s->strobe) s->shift[k] = (uint8_t)((s->shift[k] >> 1) | 0x80u);
        return 0x40u | bit;
    }
    return 0;
}

static void mmc1_write(BkState *s, uint16_t a, uint8_t v) {
    if (v & 0x80u) { s->m_shift = 0; s->m_count = 0; s->m_ctrl |= 0x0Cu; return; }
    s->m_shift |= (uint8_t)((v & 1u) << s->m_count);
    if (++s->m_count < 5) return;
    uint8_t d = s->m_shift;
    s->m_shift = 0; s->m_count = 0;
    switch ((a >> 13) & 3u) {
        case 0: s->m_ctrl = d; break;
        case 1: s->m_chr0 = d; break;
        case 2: s->m_chr1 = d; break;
        default: s->m_prg = d; break;
    }
}

static void wr(Ctx *c, uint16_t a, uint8_t v) {
    BkState *s = c->s;
    BkRun *r = c->r;
    if (r->wr_n) {
        uint32_t p = c->place;
        if (!r->wr_n[p] || a < r->wr_lo[p]) r->wr_lo[p] = a;
        if (!r->wr_n[p] || a > r->wr_hi[p]) r->wr_hi[p] = a;
        r->wr_n[p]++;
    }
    if (r->watch && a < 0x8000u && a >= r->watch_lo && a <= r->watch_hi)
        r->watch(r->user, s, c->at, a, a < 0x2000u ? s->ram[a & 0x7FFu] : a >= 0x6000u ? s->wram[a - 0x6000u] : 0, v);
    if (a < 0x2000u) { s->ram[a & 0x7FFu] = v; return; }
    if (a >= 0x8000u) { if (c->rom->mapper == 1) mmc1_write(s, a, v); return; }
    if (a >= 0x6000u) { if (wram_on(c->rom, s)) s->wram[a - 0x6000u] = v; return; }
    if (a < 0x4000u) {
        if ((a & 7u) == 0u) {
            picture(c);
            uint8_t on = v >> 7;
            if (on && !s->nmi_on && !c->reset) {
                c->enabled = 1;
                /* With the flag still up the NMI comes one instruction later. */
                if (r->cut == BK_CUT_OWN && s->vblank && c->blanks) c->left = 1;
                if (r->cut >= 0) c->left = r->cut;
                c->fresh = 1;
            }
            s->nmi_on = on;
            s->ppu_inc = (v >> 2) & 1u;
        } else if ((a & 7u) == 1u) s->mask = v;
        else if ((a & 7u) == 5u) s->ppu_w ^= 1u;
        else if ((a & 7u) == 6u) {
            s->ppu_v = s->ppu_w ? (uint16_t)((s->ppu_v & 0x3F00u) | v) : (uint16_t)((s->ppu_v & 0xFFu) | (v & 0x3Fu) << 8);
            s->ppu_w ^= 1u;
        } else if ((a & 7u) == 7u) s->ppu_v = (uint16_t)((s->ppu_v + (s->ppu_inc ? 32u : 1u)) & 0x3FFFu);
        return;
    }
    if (a == 0x4014u) { s->spr_y = rd(c, (uint16_t)(v << 8)); s->spr_tile = rd(c, (uint16_t)(v << 8 | 1u)); s->spr_x = rd(c, (uint16_t)(v << 8 | 3u)); r->cycles += 513u; return; } /* 513 or 514 */
    if (a == 0x4016u) {
        if ((v | s->strobe) & 1u) latch(c); /* the last level seen while the strobe is high */
        s->strobe = v & 1u;
    }
}

static void push(BkState *s, uint8_t v) { s->ram[0x100u | s->s] = v; s->s--; }
static uint8_t pull(BkState *s) { s->s++; return s->ram[0x100u | s->s]; }
static void nz(BkState *s, uint8_t v) { s->p = (uint8_t)((s->p & ~(N | Z)) | (v & N) | (v ? 0 : Z)); }
static void flag(BkState *s, uint8_t f, int on) { s->p = (uint8_t)(on ? s->p | f : s->p & ~f); }

static void adc(BkState *s, uint8_t v) {
    unsigned t = s->a + v + (s->p & C);
    flag(s, C, t > 255);
    flag(s, V, (~(s->a ^ v) & (s->a ^ t) & 0x80) != 0);
    s->a = (uint8_t)t;
    nz(s, s->a);
}
static void cmp(BkState *s, uint8_t r, uint8_t v) { flag(s, C, r >= v); nz(s, (uint8_t)(r - v)); }

static uint8_t rmw(BkState *s, uint8_t op, uint8_t v) {
    uint8_t in = s->p & C, r;
    switch (op >> 5) {
        case 0: flag(s, C, v >> 7); r = (uint8_t)(v << 1); break;                 /* ASL */
        case 1: flag(s, C, v >> 7); r = (uint8_t)(v << 1 | in); break;            /* ROL */
        case 2: flag(s, C, v & 1); r = v >> 1; break;                              /* LSR */
        case 3: flag(s, C, v & 1); r = (uint8_t)(v >> 1 | (in << 7)); break;      /* ROR */
        case 6: r = (uint8_t)(v - 1); break;                                       /* DEC */
        default: r = (uint8_t)(v + 1); break;                                      /* INC */
    }
    nz(s, r);
    return r;
}

/* The effective address, and the cycle for crossing a page on a read. */
static uint16_t ea(Ctx *c, uint8_t mode, uint16_t pc) {
    BkState *s = c->s;
    uint8_t lo = rd(c, (uint16_t)(pc + 1u));
    uint16_t base, a;
    switch (mode) {
        case IMM: return (uint16_t)(pc + 1u);
        case ZP: return lo;
        case ZX: return (uint8_t)(lo + s->x);
        case ZY: return (uint8_t)(lo + s->y);
        case IX: lo = (uint8_t)(lo + s->x); return (uint16_t)(s->ram[lo] | s->ram[(uint8_t)(lo + 1u)] << 8);
        case IY: case IYW:
            base = (uint16_t)(s->ram[lo] | s->ram[(uint8_t)(lo + 1u)] << 8);
            a = (uint16_t)(base + s->y);
            if (mode == IY && ((a ^ base) & 0xFF00u)) c->r->cycles++;
            return a;
        default: break;
    }
    base = (uint16_t)(lo | rd(c, (uint16_t)(pc + 2u)) << 8);
    if (mode == AB || mode == IND) return base;
    a = (uint16_t)(base + ((mode == AX || mode == AXW) ? s->x : s->y));
    if ((mode == AX || mode == AY) && ((a ^ base) & 0xFF00u)) c->r->cycles++;
    return a;
}

/* by enum Mode */
static const uint8_t LEN[] = {1, 1, 1, 2, 2, 2, 2, 2, 2, 2, 3, 3, 3, 3, 3, 2, 3};

static void branch(Ctx *c, int take, uint16_t pc) {
    BkState *s = c->s;
    uint16_t next = (uint16_t)(pc + 2u);
    if (!take) return;
    uint16_t to = (uint16_t)(next + (int8_t)rd(c, (uint16_t)(pc + 1u)));
    c->r->cycles += 1u + (((to ^ next) & 0xFF00u) != 0);
    s->pc = to;
}

/* Runs one instruction. Returns 1 for RTI. */
static int one(Ctx *c, BkError *err) {
    BkState *s = c->s;
    BkRun *r = c->r;
    uint16_t pc = s->pc, a = 0;
    c->at = pc;
    c->place = bk_phys(c->rom, s, pc);
    if (pc < 0x6000u && !(pc < 0x2000u && r->allow_ram_code)) { *err = BK_PC_OPEN; r->err_pc = pc; return 0; }
    uint8_t op = rd(c, pc), mode = MODE[op];
    if (mode == BAD) { *err = BK_BAD_OPCODE; r->err_pc = pc; r->err_addr = op; return 0; }
    if (r->exec) r->exec[c->place]++;
    r->instrs++;
    r->cycles += CYC[op];
    s->pc = (uint16_t)(pc + LEN[mode]);
    if (mode >= IMM && mode != REL) a = ea(c, mode, pc);
    switch (op) {
        case 0x09: case 0x05: case 0x15: case 0x0D: case 0x1D: case 0x19: case 0x01: case 0x11: s->a |= rd(c, a); nz(s, s->a); break;
        case 0x29: case 0x25: case 0x35: case 0x2D: case 0x3D: case 0x39: case 0x21: case 0x31: s->a &= rd(c, a); nz(s, s->a); break;
        case 0x49: case 0x45: case 0x55: case 0x4D: case 0x5D: case 0x59: case 0x41: case 0x51: s->a ^= rd(c, a); nz(s, s->a); break;
        case 0x69: case 0x65: case 0x75: case 0x6D: case 0x7D: case 0x79: case 0x61: case 0x71: adc(s, rd(c, a)); break;
        case 0xE9: case 0xE5: case 0xF5: case 0xED: case 0xFD: case 0xF9: case 0xE1: case 0xF1: adc(s, (uint8_t)~rd(c, a)); break;
        case 0xC9: case 0xC5: case 0xD5: case 0xCD: case 0xDD: case 0xD9: case 0xC1: case 0xD1: cmp(s, s->a, rd(c, a)); break;
        case 0xE0: case 0xE4: case 0xEC: cmp(s, s->x, rd(c, a)); break;
        case 0xC0: case 0xC4: case 0xCC: cmp(s, s->y, rd(c, a)); break;
        case 0xA9: case 0xA5: case 0xB5: case 0xAD: case 0xBD: case 0xB9: case 0xA1: case 0xB1: s->a = rd(c, a); nz(s, s->a); break;
        case 0xA2: case 0xA6: case 0xB6: case 0xAE: case 0xBE: s->x = rd(c, a); nz(s, s->x); break;
        case 0xA0: case 0xA4: case 0xB4: case 0xAC: case 0xBC: s->y = rd(c, a); nz(s, s->y); break;
        case 0x85: case 0x95: case 0x8D: case 0x9D: case 0x99: case 0x81: case 0x91: wr(c, a, s->a); break;
        case 0x86: case 0x96: case 0x8E: wr(c, a, s->x); break;
        case 0x84: case 0x94: case 0x8C: wr(c, a, s->y); break;
        case 0x24: case 0x2C: { uint8_t v = rd(c, a); s->p = (uint8_t)((s->p & ~(N | V | Z)) | (v & (N | V)) | ((v & s->a) ? 0 : Z)); break; }
        case 0x0A: case 0x2A: case 0x4A: case 0x6A: s->a = rmw(s, op, s->a); break;
        case 0x06: case 0x16: case 0x0E: case 0x1E: case 0x26: case 0x36: case 0x2E: case 0x3E:
        case 0x46: case 0x56: case 0x4E: case 0x5E: case 0x66: case 0x76: case 0x6E: case 0x7E:
        case 0xC6: case 0xD6: case 0xCE: case 0xDE: case 0xE6: case 0xF6: case 0xEE: case 0xFE: {
            /* The first of the two writes is not modelled; it matters only on a mapper register,
             * where the MMC1 ignores the second (https://www.nesdev.org/wiki/MMC1). */
            uint8_t v = rmw(s, op, rd(c, a));
            wr(c, a, v);
            break;
        }
        case 0xAA: s->x = s->a; nz(s, s->x); break;
        case 0xA8: s->y = s->a; nz(s, s->y); break;
        case 0x8A: s->a = s->x; nz(s, s->a); break;
        case 0x98: s->a = s->y; nz(s, s->a); break;
        case 0xBA: s->x = s->s; nz(s, s->x); break;
        case 0x9A: s->s = s->x; break;
        case 0xE8: s->x++; nz(s, s->x); break;
        case 0xC8: s->y++; nz(s, s->y); break;
        case 0xCA: s->x--; nz(s, s->x); break;
        case 0x88: s->y--; nz(s, s->y); break;
        case 0x18: flag(s, C, 0); break;
        case 0x38: flag(s, C, 1); break;
        case 0x58: flag(s, I, 0); break;
        case 0x78: flag(s, I, 1); break;
        case 0xB8: flag(s, V, 0); break;
        case 0xD8: flag(s, D, 0); break;
        case 0xF8: flag(s, D, 1); break;
        case 0xEA: break;
        case 0x48: push(s, s->a); break;
        case 0x08: push(s, s->p | B | U); break;
        case 0x68: s->a = pull(s); nz(s, s->a); break;
        case 0x28: s->p = (uint8_t)((pull(s) & ~B) | U); break;
        case 0x10: branch(c, !(s->p & N), pc); break;
        case 0x30: branch(c, s->p & N, pc); break;
        case 0x50: branch(c, !(s->p & V), pc); break;
        case 0x70: branch(c, s->p & V, pc); break;
        case 0x90: branch(c, !(s->p & C), pc); break;
        case 0xB0: branch(c, s->p & C, pc); break;
        case 0xD0: branch(c, !(s->p & Z), pc); break;
        case 0xF0: branch(c, s->p & Z, pc); break;
        case 0x4C: s->pc = a; break;
        case 0x6C: s->pc = (uint16_t)(rd(c, a) | rd(c, (uint16_t)((a & 0xFF00u) | ((a + 1u) & 0xFFu))) << 8); break;
        case 0x20: { uint16_t ret = (uint16_t)(pc + 2u); push(s, ret >> 8); push(s, (uint8_t)ret); s->pc = a; break; }
        case 0x60: { uint8_t lo = pull(s); s->pc = (uint16_t)((lo | pull(s) << 8) + 1u); break; }
        case 0x00: { /* BRK through $FFFE */
            uint16_t ret = (uint16_t)(pc + 2u);
            push(s, ret >> 8); push(s, (uint8_t)ret); push(s, s->p | B | U);
            flag(s, I, 1);
            s->pc = (uint16_t)(rd(c, 0xFFFE) | rd(c, 0xFFFF) << 8);
            break;
        }
        case 0x40: { s->p = (uint8_t)((pull(s) & ~B) | U); uint8_t lo = pull(s); s->pc = (uint16_t)(lo | pull(s) << 8); break; }
        default: *err = BK_BAD_OPCODE; r->err_pc = pc; r->err_addr = op; return 0;
    }
    if (s->s < r->min_s) r->min_s = s->s;
    return op == 0x40;
}

#include "fast.inc"
#ifdef BK_TRANSLATED
#include "trans.inc"
#endif

void bk_run_default(BkRun *r) {
    memset(r, 0, sizeof *r);
    r->max_instrs = 2000000u;
    r->min_s = 0xFF;
    r->cut = BK_CUT_OWN;
    r->miss_tile = -1;
}

static uint16_t vector(const BkRom *rom, const BkState *s, uint16_t at) {
    return (uint16_t)(rom->prg[prg_offset(rom, s, at)] | rom->prg[prg_offset(rom, s, (uint16_t)(at + 1u))] << 8);
}

BkError bk_init(const BkRom *rom, BkRun *r, BkState *s, const uint8_t *ram, const uint8_t *wram) {
    memset(s, 0, sizeof *s);
    if (ram) memcpy(s->ram, ram, BK_RAM);
    if (wram) memcpy(s->wram, wram, BK_WRAM);
    s->s = 0xFD;
    s->p = I | U;
    s->m_ctrl = 0x0C;
    s->pc = vector(rom, s, 0xFFFC);
    Ctx c = {.rom = rom, .r = r, .s = s, .reset = 1};
    BkError err = BK_OK;
    r->instrs = r->cycles = 0;
    for (;;) {
        uint16_t pc = s->pc;
        one(&c, &err);
        if (err) return err;
        /* The idle loop is a jump to itself with NMI on. */
        if (s->pc == pc && s->nmi_on) break;
        if (r->instrs > r->max_instrs) { r->err_pc = pc; return BK_STEP_LIMIT; }
    }
    s->idle_pc = s->pc;
    s->idle_s = s->s;
    r->min_s = 0xFF;
    r->frames = blanks_by(r->cycles);
    return BK_OK;
}

BkError bk_step(const BkRom *rom, BkRun *r, BkState *s, uint8_t pad1, uint8_t pad2) {
    Ctx c = {.rom = rom, .r = r, .s = s, .pad = {pad1, pad2}, .left = -1};
    BkError err = BK_OK;
    r->instrs = 0;
    r->cycles = 7u + r->late;
    r->late = 0;
    r->was_cut = 0;
    if (!s->nmi_on) return BK_NMI_OFF;
    s->vblank = 1;
    push(s, s->pc >> 8);
    push(s, (uint8_t)s->pc);
    push(s, (uint8_t)((s->p & ~B) | U));
    s->p |= I;
    s->pc = vector(rom, s, 0xFFFA);
    int plain = !r->plain_loop && !r->exec && !r->wr_n && !r->watch && !r->allow_ram_code && r->cut < 0;
    for (;;) {
        if (plain && !c.enabled) {
            int end = 0;
#ifdef BK_TRANSLATED
            if (!c.off) end = translated(&c, &err);
            if (c.off && !c.enabled && !end && !err)
#endif
            end = fast(&c, &err);
            if (err) return err;
            if (end) break;
        }
        int rti = one(&c, &err);
        if (err) return err;
        if (rti && s->s == s->idle_s) break;
        picture(&c);
        if (c.left == 0) {
            r->was_cut = 1;
            r->frames = c.blanks ? c.blanks : 1u;
            r->late = c.blanks ? (uint32_t)(r->cycles - (uint64_t)c.blanks * FRAME_CYCLES) : 0u;
            return BK_OK;
        }
        if (c.left > 0 && !c.fresh) c.left--;
        c.fresh = 0;
        if (r->instrs > r->max_instrs) { r->err_pc = s->pc; return BK_STEP_LIMIT; }
    }
    picture(&c);
    r->frames = c.blanks + 1u;
    if (c.blanks && s->vblank && s->nmi_on) { /* a blank that nothing has read yet: its NMI comes right after the RTI */
        r->frames = c.blanks;
        r->late = (uint32_t)(r->cycles - (uint64_t)c.blanks * FRAME_CYCLES);
    }
    s->vblank = 0;
    s->hit = (uint8_t)sprite0(r, s);
    if (s->pc != s->idle_pc) { r->err_pc = s->pc; return BK_BAD_RETURN; }
    if (!s->nmi_on) return BK_NMI_OFF;
    return BK_OK;
}

int bk_load(const char *path, BkRom *rom, char *err, size_t errlen) {
    memset(rom, 0, sizeof *rom);
    FILE *f = fopen(path, "rb");
    uint8_t h[16];
    if (!f) { snprintf(err, errlen, "cannot open the image"); return -1; }
    if (fread(h, 1, 16, f) != 16 || memcmp(h, "NES\x1a", 4)) { fclose(f); snprintf(err, errlen, "not an iNES image"); return -1; }
    rom->mapper = (uint8_t)((h[6] >> 4) | (h[7] & 0xF0u));
    rom->prg_len = h[4] * 16384u;
    int ok = (rom->mapper == 0 || rom->mapper == 1) && rom->prg_len && rom->prg_len <= BK_MAX_PRG && !(rom->prg_len & (rom->prg_len - 1u));
    if (ok && (h[6] & 4u)) ok = fseek(f, 512, SEEK_CUR) == 0;
    if (ok) ok = fread(rom->prg, 1, rom->prg_len, f) == rom->prg_len;
    rom->chr_len = h[5] * 8192u;
    if (ok && rom->chr_len) ok = fread(rom->chr, 1, BK_CHR, f) == BK_CHR;
    fclose(f);
    if (!ok) { snprintf(err, errlen, "mapper %u with %u bytes of PRG is not supported", rom->mapper, rom->prg_len); return -1; }
    return 0;
}

const char *bk_error(BkError e) {
    static const char *const T[] = {"ok", "unofficial opcode", "code outside ROM and cartridge RAM", "instruction limit",
                                    "bad return", "NMI left off"};
    return T[e];
}
