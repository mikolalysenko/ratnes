/* clocked.c: see clocked.h. */
#include "clocked.h"
#include "../kit/cpu6502.h"
#include "../kit/ines.h"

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

#define CYC_ROW(code, name, mode, len, cycles, cross, access, tail, official) (official) ? (cycles) : 0,
static const uint8_t CYC[256] = {KIT_OPS(CYC_ROW)};

/* How many cycles at the end of an instruction are writes: 1 for stores and pushes, 2 for
 * read-modify-write. JSR (two, then one read) and BRK are looked after in `stall`. */
#define TAIL_ROW(code, name, mode, len, cycles, cross, access, tail, official) (official) ? (tail) : 0,
static const uint8_t TAIL[256] = {KIT_OPS(TAIL_ROW)};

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
    uint8_t masked;   /* the processor doesn't listen to interrupts */
    uint8_t sound;    /* $4015 was just read */
    CkError err;
} Ctx;

static int is_get(uint64_t cyc) { return (int)(cyc & 1u); } /* the phase is part of `cyc`: see ck_init */

/* ---- the picture chip's clock */

#ifdef CK_PICTURE
#define HIT_OVER s->hit = 0
#else
#define HIT_OVER (void)0
#endif

/* Does what the dots done by master clock `m` do, but for the vertical blank itself. */
static void dots_to(CkState *s, uint64_t m) {
    if (s->seen == 3u || !s->frame) return;
    uint64_t base = s->vbl - FRAME_DOTS; /* where the last flag rose */
    if (!(s->seen & 1u) && m >= done_at(base + FLAG_END)) { s->flag = 0; s->seen |= 1u; HIT_OVER; }
    if (!(s->seen & 2u) && m >= done_at(base + SKIP_AT)) {
        /* blank f belongs to picture f - 1, and the first picture is even */
        if (!(s->frame & 1u) && (s->mask & 0x18u)) s->vbl--;
        s->seen |= 2u;
    }
}

#ifdef CK_PICTURE
/* ---- the picture, as far as sprite 0 goes: https://www.nesdev.org/wiki/PPU_scrolling */

#define TOP (-21 * (int32_t)LINE) /* where vertical blank begins, counted from line 0 */
#define HIT_LATE 1 /* the pixel in column x comes in dot x + 1 */

static void next_column(CkState *s) { s->v = (uint16_t)((s->v & 31u) == 31u ? (s->v & ~31u) ^ 0x400u : s->v + 1u); }
static void next_row(CkState *s) {
    if ((s->v & 0x7000u) != 0x7000u) { s->v = (uint16_t)(s->v + 0x1000u); return; }
    uint32_t row = s->v >> 5 & 31u;
    s->v &= 0x0C1Fu;
    if (row == 29u) s->v ^= 0x800u;
    else s->v |= (uint16_t)(((row + 1u) & 31u) << 5);
}

/* Which of the sprite's eight columns are not empty in line `line`, the leftmost in bit 7. */
static uint8_t sprite_row(const CkState *s, int32_t line) {
    uint32_t tall = s->ctrl >> 5 & 1u, row = (uint32_t)(line - 1 - s->sprite[0]), tile = s->sprite[1], at;
    if (s->sprite[2] & 0x80u) row = (tall ? 15u : 7u) - row;
    if (tall) at = (tile & 1u) * 0x1000u + (tile & 0xFEu) * 16u + (row & 8u) * 2u + (row & 7u);
    else at = (s->ctrl >> 3 & 1u) * 0x1000u + tile * 16u + row;
    uint8_t b = s->chr[at] | s->chr[at + 8u];
    if (s->sprite[2] & 0x40u) { uint8_t r = 0; for (int i = 0; i < 8; i++) r = (uint8_t)(r << 1 | (b >> i & 1u)); b = r; }
    return b;
}

/* Where an address of a nametable stands in the console's 2 KiB. */
static uint32_t table(const CkState *s, uint32_t a) {
    uint32_t n = a >> 10 & 3u, k = !s->wires ? s->upper : s->wires == 1u + KIT_VERTICAL ? n & 1u : n >> 1;
    return k * 0x400u + (a & 0x3FFu);
}

static int background(const CkState *s, uint32_t x) {
    /* two columns were fetched ahead, and 32 columns on is the next table */
    uint32_t p = x + s->fine, col = ((s->v0 >> 10 & 1u) * 32u + (s->v0 & 31u) + 62u + (p >> 3)) & 63u;
    uint32_t tile = s->nt[table(s, (s->v0 & 0xBE0u) | (col & 32u) << 5 | (col & 31u))];
    uint32_t at = (s->ctrl >> 4 & 1u) * 0x1000u + tile * 16u + (s->v0 >> 12);
    return ((s->chr[at] | s->chr[at + 8u]) >> (7u - (p & 7u))) & 1;
}

/* Sprite 0 in the dots after `from` up to `to` of a line. */
static void sprite_line(CkState *s, int32_t line, int32_t from, int32_t to) {
    if ((s->mask & 0x18u) != 0x18u || s->fetched != line - 1) return;
    uint8_t row = sprite_row(s, line);
    for (int32_t i = 0; i < 8; i++) {
        int32_t x = s->sprite[3] + i, dot = x + HIT_LATE;
        if (x >= 255) return;
        if (dot <= from || dot > to || !(row >> (7 - i) & 1u) || (x < 8 && (s->mask & 6u) != 6u)) continue;
        if (background(s, (uint32_t)x)) { s->hit = s->past = 1; return; }
    }
}

/* ---- MMC2: https://www.nesdev.org/wiki/MMC2#CHR_banking */

/* The byte of a pattern in the bank that is switched in, and what fetching it does to the latches. */
static uint8_t pattern(const CkRom *rom, const CkState *s, uint32_t at) {
    uint32_t half = at >> 12 & 1u;
    return rom->chr[(s->banks[2u * half + s->latch[half]] * 0x1000u + (at & 0xFFFu)) % rom->chr_len];
}
static void fetched(CkState *s, uint32_t at) {
    if (at == 0x0FD8u || at == 0x0FE8u) s->latch[0] = at == 0x0FE8u;
    if ((at & 0x1FF8u) == 0x1FD8u || (at & 0x1FF8u) == 0x1FE8u) s->latch[1] = (at & 0x1FF8u) == 0x1FE8u;
}
static uint8_t both(const CkRom *rom, CkState *s, uint32_t at) {
    uint8_t b = pattern(rom, s, at) | pattern(rom, s, at + 8u);
    fetched(s, at + 8u);
    return b;
}

static void tile9(const CkRom *rom, CkState *s, uint32_t i) {
    s->line[i] = both(rom, s, (s->ctrl >> 4 & 1u) * 0x1000u + s->nt[table(s, s->v)] * 16u + (s->v >> 12));
    next_column(s);
}

/* The sprites of the next line. Only sprite 0's pattern counts, and what the others do to the latches. A place in the
 * list that stays empty is fetched too, as tile FF, and of tall sprites that is a tile that switches a latch. The line
 * before the picture fetches once more what the last line found.
 * https://www.nesdev.org/wiki/PPU_sprite_evaluation and https://www.nesdev.org/wiki/PPU_rendering#Cycles_257-320 */
static void sprites9(const CkRom *rom, CkState *s, int32_t line) {
    uint32_t tall = s->ctrl >> 5 & 1u, high = tall ? 16u : 8u, n = 0, i = 0;
    if (line >= 0) {
        memset(s->found, 0xFF, sizeof s->found);
        for (; i < 256u && n < 8u; i += 4u)
            if ((uint32_t)(line - s->sprites[i]) < high) memcpy(s->found + 3u * n++, s->sprites + i, 3);
        if (n < 8u && (uint32_t)(line - s->sprites[252]) >= high) s->found[3u * n] = s->sprites[252]; /* it was looked at last */
    }
    for (i = 0; i < 8u; i++) {
        const uint8_t *f = s->found + 3u * i;
        uint32_t row = (uint32_t)((line < 0 ? 5 : line) - f[0]) & (high - 1u), tile = f[1], at;
        if (f[2] & 0x80u) row = high - 1u - row;
        if (tall) at = (tile & 1u) * 0x1000u + (tile & 0xFEu) * 16u + (row & 8u) * 2u + (row & 7u);
        else at = (s->ctrl >> 3 & 1u) * 0x1000u + tile * 16u + row;
        uint8_t b = both(rom, s, at);
        if (i || line < 0) continue;
        if (f[2] & 0x40u) { uint8_t r = 0; for (int k = 0; k < 8; k++) r = (uint8_t)(r << 1 | (b >> k & 1u)); b = r; }
        s->row = b; /* sprite 0's, if it is on the line: then it comes first */
    }
}

/* Sprite 0 in the dots after `from` up to `to` of a line whose tiles have been fetched. */
static void hit9(CkState *s, int32_t line, int32_t from, int32_t to) {
    uint32_t row = (uint32_t)(line - 1 - s->sprites[0]);
    if ((s->mask & 0x18u) != 0x18u || s->hit || line < 1 || s->fetched != line - 1 || row >= (s->ctrl & 0x20u ? 16u : 8u)) return;
    for (int32_t i = 0; i < 8; i++) {
        int32_t x = s->sprites[3] + i, dot = x + HIT_LATE, p = x + s->fine;
        if (x >= 255) return;
        if (dot <= from || dot > to || !(s->row >> (7 - i) & 1u) || (x < 8 && (s->mask & 6u) != 6u)) continue;
        if (s->line[p >> 3] >> (7 - (p & 7)) & 1u) { s->hit = 1; return; }
    }
}

static void draw9(const CkRom *rom, CkState *s, int32_t to) {
    if (!(s->mask & 0x18u) || to <= -(int32_t)LINE) { s->drawn = to; return; }
    if (s->drawn < -(int32_t)LINE) s->drawn = -(int32_t)LINE;
    while (s->drawn < to) {
        int32_t line = (s->drawn + (int32_t)LINE) / (int32_t)LINE - 1, start = line * (int32_t)LINE;
        int32_t from = s->drawn - start, end = to - start;
        if (line > 239) { s->drawn = to; return; }
        if (end > (int32_t)LINE) end = (int32_t)LINE;
#define PASS9(dot) (from < (dot) && end >= (dot))
        for (int32_t d = (from / 8 + 1) * 8; d <= 256 && d <= end; d += 8) tile9(rom, s, (uint32_t)(d / 8 + 1));
        hit9(s, line, from, end);
        if (PASS9(256)) next_row(s);
        if (PASS9(257)) s->v = (uint16_t)((s->v & 0x7BE0u) | (s->t & 0x041Fu));
        if (PASS9(264)) { sprites9(rom, s, line); s->fetched = line; }
        if (line < 0 && end >= 280 && from < 304) s->v = (uint16_t)((s->v & 0x041Fu) | (s->t & 0x7BE0u));
        if (PASS9(328)) tile9(rom, s, 0);
        if (PASS9(336)) tile9(rom, s, 1);
        s->drawn = start + end;
    }
}

/* Follows the picture up to dot `to`, counted from the start of line 0. */
static void draw_to(const CkRom *rom, CkState *s, int32_t to) {
    if (s->blind || to <= s->drawn) return;
    if (rom->mapper == 9) { draw9(rom, s, to); return; }
    if (!(s->mask & 0x18u) || to <= -(int32_t)LINE) { s->drawn = to; return; }
    if (s->drawn < -(int32_t)LINE) s->drawn = -(int32_t)LINE;
    int32_t last = s->sprite[0] + (s->ctrl & 0x20u ? 16 : 8);
    while (s->drawn < to && !s->past) {
        int32_t line = (s->drawn + (int32_t)LINE) / (int32_t)LINE - 1, start = line * (int32_t)LINE;
        int32_t from = s->drawn - start, end = to - start;
        if (line > last || line > 239) { s->past = 1; break; }
        if (end > (int32_t)LINE) end = (int32_t)LINE;
        if (from == 0) s->v0 = s->v;
        if (line > s->sprite[0]) sprite_line(s, line, from, end);
#define PASSES(dot) (from < (dot) && end >= (dot))
        for (int32_t d = (from / 8 + 1) * 8; d <= 256 && d <= end; d += 8) next_column(s);
        if (PASSES(256)) { next_row(s); s->fetched = line; }
        if (PASSES(257)) s->v = (uint16_t)((s->v & 0x7BE0u) | (s->t & 0x041Fu));
        if (line < 0 && end >= 280 && from < 304) s->v = (uint16_t)((s->v & 0x041Fu) | (s->t & 0x7BE0u));
        if (PASSES(328)) next_column(s);
        if (PASSES(336)) next_column(s);
        s->drawn = start + end;
    }
    if (s->past) { s->known = 0; s->drawn = to; }
}

/* ... and up to the dots done by master clock `m`. */
static void draw(const CkRom *rom, CkState *s, uint64_t m) {
    if (!s->frame) return;
    dots_to(s, m);
    draw_to(rom, s, (int32_t)((int64_t)((m - 4u) / 4u) - (int64_t)s->vbl + 241 * (int64_t)LINE + 1));
}

static void show_bank(const CkRom *rom, CkState *s, uint32_t bank) {
    memcpy(s->chr, rom->chr + bank * 0x2000u % rom->chr_len, sizeof s->chr);
}

static uint8_t *video(CkState *s, uint32_t a) {
    a &= 0x3FFFu;
    if (a < 0x2000u) return &s->chr[a];
    if (a < 0x3F00u) return &s->nt[table(s, a)];
    return &s->pal[a & (a & 3u ? 31u : 15u)];
}

/* The chip's address may be used only while the picture is off or in vertical blank. */
static int may_use(Ctx *c, uint16_t a) {
    CkState *s = c->s;
    int off = !(s->mask & 0x18u) || s->drawn < -(int32_t)LINE;
    if (off && s->known && !s->blind) return 1;
    c->err = CK_UNMODELLED;
    c->r->err_addr = a;
    return 0;
}

static uint8_t read_data(Ctx *c, uint64_t cyc) {
    CkState *s = c->s;
    draw(c->rom, s, 12u * cyc + 7u);
    if (!may_use(c, 0x2007u)) return 0;
    uint32_t a = s->v & 0x3FFFu;
    uint8_t out = s->buffer; /* a read gives what the one before it fetched, but the palette's come at once */
    if (a < 0x2000u && c->rom->mapper == 9) { s->buffer = pattern(c->rom, s, a); fetched(s, a); }
    else if (a < 0x3F00u) s->buffer = *video(s, a);
    else {
        out = s->pal[a & (a & 3u ? 31u : 15u)];
        s->buffer = s->nt[table(s, a)];
    }
    s->v = (uint16_t)((s->v + (s->ctrl & 4u ? 32u : 1u)) & 0x7FFFu);
    s->bus = out;
    return out;
}

static void write_picture(Ctx *c, uint32_t reg, uint8_t v, uint64_t cyc) {
    CkState *s = c->s;
    if (s->blind) return;
    draw(c->rom, s, 12u * cyc + 7u);
    if (reg == 3u) s->oam_at = v;
    else if (reg == 4u) { c->err = CK_UNMODELLED; c->r->err_addr = 0x2004u; }
    else if (reg == 5u) {
        if (!s->second) { s->t = (uint16_t)((s->t & 0x7FE0u) | v >> 3); s->fine = v & 7u; }
        else s->t = (uint16_t)((s->t & 0x0C1Fu) | (v & 7u) << 12 | (v & 0xF8u) << 2);
        s->second ^= 1u;
    } else if (reg == 6u) {
        if (!s->second) s->t = (uint16_t)((s->t & 0xFFu) | (v & 0x3Fu) << 8);
        else {
            /* In the middle of a tile the rest of it comes from the new address, and on an MMC2 that can switch the
             * patterns. Not here. */
            if (c->rom->mapper == 9 && (s->mask & 0x18u) && s->drawn >= -(int32_t)LINE) { c->err = CK_UNMODELLED; c->r->err_addr = 0x2006u; }
            s->t = (uint16_t)((s->t & 0x7F00u) | v); s->v = s->t; s->known = 1;
        }
        s->second ^= 1u;
    } else if (reg == 7u && may_use(c, 0x2007u)) {
        if ((s->v & 0x2000u) || !s->fixed) *video(s, s->v) = v;
        s->v = (uint16_t)((s->v + (s->ctrl & 4u ? 32u : 1u)) & 0x7FFFu);
    }
}
#endif

/* ---- the MMC5's line counter. The board finds the start of a line in the picture chip's reads: the third of one
 * nametable address, then any other, which comes in dot 4. The first line it finds is number 0. It loses count
 * when the picture goes off, at a sprite DMA and when the processor fetches the NMI vector.
 * https://www.nesdev.org/wiki/MMC5#Scanline_Detection_and_Scanline_IRQ */

static uint64_t line_dot(const CkState *s, uint32_t n) { return s->vbl - (241u - n) * LINE + 3u; }

/* How many of the lines have dot `ahead` dots before their start done by master clock `m`. */
static uint32_t lines_begun(const CkState *s, uint64_t m, uint32_t ahead) {
    uint64_t first = done_at(line_dot(s, 0) - ahead);
    if (!(s->seen & 2u) || m < first) return 0;
    uint64_t n = (m - first) / (4u * LINE) + 1u;
    return n > 240u ? 240u : (uint32_t)n;
}

static void lose_count(CkState *s) { s->in_frame = s->counter = 0; }

/* Whether the last read before the picture goes off is of a nametable, so that the board still holds the address
 * with which the chip goes on. Then two more equal reads are enough to find a line, not three.
 * The first of the two dots is tested. UNPINNED: the second, and the same beside the visible part of a line. */
static uint8_t keeps_read(const CkState *s, uint64_t m) {
    uint64_t first = done_at(line_dot(s, 0));
    if (!(s->seen & 2u) || m < first) return 0;
    uint64_t dot = (m - first) / 4u;
    return dot / LINE < 240u && dot % LINE < 254u && (dot % LINE & 6u) == 4u;
}

/* Does what the lines begun by master clock `m` do. */
static void lines_to(CkState *s, uint64_t m) {
    if (!s->frame) return;
    dots_to(s, m);
    uint32_t to = lines_begun(s, m, 0), from = s->mmc5_line > s->resume ? s->mmc5_line : s->resume;
    if ((s->mask & 0x18u) && from < to) {
        if (!s->in_frame) { s->in_frame = 1; s->counter = 0; s->asked = CK_NEVER; from++; }
        if (s->target > s->counter && s->target <= s->counter + (to - from) && s->asked == CK_NEVER)
            s->asked = cycle_of(line_dot(s, from + s->target - s->counter - 1u), 7u);
        s->counter = (uint8_t)(s->counter + (to - from));
    }
    if (to > s->mmc5_line) s->mmc5_line = (uint8_t)to;
    /* The flag falls three cycles after the last read of line 239. UNPINNED to the dot. */
    if (s->in_frame && to == 240u && m >= done_at(line_dot(s, 240) + 4u)) lose_count(s);
}

/* The cycle since or from which the board pulls the interrupt line, if nobody writes to it. */
static uint64_t board_asks(const CkState *s) {
    if (!s->enabled) return CK_NEVER;
    if (s->asked != CK_NEVER) return s->asked;
    if (!(s->mask & 0x18u) || !s->target || !s->frame || !(s->seen & 2u) || (s->in_frame && s->target <= s->counter)) return CK_NEVER;
    uint32_t from = s->mmc5_line > s->resume ? s->mmc5_line : s->resume, n = from + s->target - (s->in_frame ? s->counter + 1u : 0u);
    return n < 240u ? cycle_of(line_dot(s, n), 7u) : CK_NEVER;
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
    if (c->rom->mapper == 5 && !c->masked) { uint64_t irq = board_asks(s); if (irq < t) t = irq; }
    return c->nmi_at < t ? c->nmi_at : t;
}

static uint64_t nmi_seen(const Ctx *c) { return c->nmi_at != CK_NEVER ? c->nmi_at : c->on ? c->see : CK_NEVER; }

/* ---- the sample channel */

/* The timer's ticks in the cycles up to `upto`. */
static void dmc_ticks(CkState *s, uint64_t upto) {
    if (!s->full && upto >= s->request) upto = s->request - 1u; /* a byte that is on its way can still be used up in the cycle it comes in */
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
    s->request = CK_NEVER;
    dmc_ticks(s, cyc - 1u);
    if (s->kind == 1) s->loaded = cyc;
    s->full = 1; /* also if the channel was stopped while the byte was on its way */
    if (!s->left) return;
    s->left--;
    s->next = (uint16_t)(s->next + 1u) | 0x8000u;
    if (!s->left && (s->rate & 0x40u)) { /* a sample that loops starts again at once. https://www.nesdev.org/wiki/APU_DMC */
        s->left = s->length;
        s->next = s->begin;
    }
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
 * one of its first `upto` cycles: how many cycles that adds, and in `*from` the cycle that waits.
 * `added` of the `n` have been added so already: a sample of one byte can be used up before the instruction ends. */
static uint32_t stall(CkState *s, uint8_t op, uint64_t at, uint32_t n, uint32_t upto, uint32_t added, uint64_t *from) {
    /* not past a byte that is already asked for: the timer can run out in the very cycle in which it comes */
    if (s->request == CK_NEVER) dmc_ticks(s, at + upto - 1u);
    uint64_t t = s->request;
    if (t < at) t = at;
    for (;; t++) {
        uint32_t k = (uint32_t)(t - at);
        if (t - at >= upto) return 0; /* only writes were left: the next instruction waits */
        int writes = op == 0x20 ? (k - added == 3 || k - added == 4) : op == 0x00 ? (k - added >= 2 && k - added <= 4) : k + TAIL[op] >= n;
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

/* The same for the whole of an instruction, or of an interrupt's first seven cycles, up to the cycle before `cyc`: the
 * cycles added in all. The `nw` writes at `w_cyc` come later by what was added before them. */
static uint32_t stalls(CkState *s, uint8_t op, uint64_t at, uint64_t cyc, uint64_t *w_cyc, uint32_t nw, uint32_t *late) {
    uint32_t added = 0, more;
    do {
        uint64_t from = 0, end = cyc + added;
        uint32_t len = (uint32_t)(end - at);
        if (s->request == CK_NEVER) dmc_ticks(s, end - 1u);
        more = s->request < end ? stall(s, op, at, len, len, added, &from) : 0;
        for (uint32_t i = 0; i < nw; i++) if (more && w_cyc[i] >= from) w_cyc[i] += more;
        /* A branch in the same page polls before the final read. Waiting on that
         * read delays completion, but cannot change which interrupt was seen. */
        if (late && more && from == at + added + 2u) *late += more;
        added += more;
    } while (more);
    return added;
}

/* ---- memory */

/* Where the program at 8000 and at C000 stands in the image. */
static uint32_t low_at(const CkRom *rom, const CkState *s) { return (uint32_t)s->bank * (rom->mapper == 7 ? 0x8000u : 0x4000u) % rom->prg_len; }
static uint32_t high_at(const CkRom *rom, const CkState *s) { return rom->mapper == 7 ? low_at(rom, s) + 0x4000u : rom->prg_len - 0x4000u; }

/* The same for each of the four windows of 8 KiB. An MMC5 has four registers and four ways to use them.
 * https://www.nesdev.org/wiki/MMC5#PRG_mode_.28.245100.29 */
static uint32_t window_at(const CkRom *rom, const CkState *s, uint32_t w) {
    static const uint8_t REG[4][4] = {{3, 3, 3, 3}, {1, 1, 3, 3}, {1, 1, 2, 3}, {0, 1, 2, 3}};
    static const uint8_t OWN[4][4] = {{3, 3, 3, 3}, {1, 1, 1, 1}, {1, 1, 0, 0}, {0, 0, 0, 0}}; /* address lines that come from the processor */
    if (rom->mapper != 5) return (w >= 2u ? high_at(rom, s) : low_at(rom, s)) + (w & 1u) * 0x2000u;
    uint32_t own = OWN[s->mode][w];
    /* the same rule: bit 7 of the first three registers tells ROM from RAM */
    return ((s->page[REG[s->mode][w]] & 0x7Fu & ~own) | (w & own)) * 0x2000u % rom->prg_len;
}
static uint32_t place(const CkRom *rom, const CkState *s, uint16_t pc) { return window_at(rom, s, pc >> 13 & 3u) + (pc & 0x1FFFu); }
uint32_t ck_place(const CkRom *rom, const CkState *s, uint16_t pc) { return place(rom, s, pc); }
static void windows(const CkRom *rom, const CkState *s, const uint8_t *win[4]) { for (uint32_t w = 0; w < 4u; w++) win[w] = rom->prg + window_at(rom, s, w); }

/* The windows into which an MMC5 has put RAM, which isn't here, one bit each. */
static uint32_t gaps(const CkRom *rom, const CkState *s) {
    static const uint8_t USERS[4][3] = {{0, 0, 0}, {0, 3, 0}, {0, 3, 4}, {1, 2, 4}};
    uint32_t g = 0;
    if (rom->mapper == 5) for (uint32_t k = 0; k < 3u; k++) if (!(s->page[k] & 0x80u)) g |= USERS[s->mode][k];
    return g;
}

/* The registers of an MMC5 that matter here: https://www.nesdev.org/wiki/MMC5#Registers */
static void write_board(Ctx *c, uint16_t a, uint8_t v, uint64_t cyc) {
    CkState *s = c->s;
    if (a == 0x5100u) s->mode = v & 3u;
    else if (a >= 0x5114u && a <= 0x5117u) s->page[a - 0x5114u] = v;
    else if (a == 0x5203u) {
        lines_to(s, 12u * cyc + 7u);
        s->target = v;
    } else if (a == 0x5204u) {
        lines_to(s, 12u * cyc + 7u);
        if ((v & 0x80u) && !s->enabled && s->asked != CK_NEVER) s->asked = cyc;
        s->enabled = v >> 7;
    } else if (a == 0x5205u || a == 0x5206u) s->factor[a - 0x5205u] = v;
    else if ((a == 0x5010u && (v & 0x80u)) || (a >= 0x6000u && a < 0x8000u)) { c->err = CK_UNMODELLED; c->r->err_addr = a; }
}

static uint8_t read_board(Ctx *c, uint16_t a, uint64_t cyc) {
    CkState *s = c->s;
    if (a == 0x5204u) {
        lines_to(s, 12u * cyc + 7u);
        uint8_t v = (uint8_t)((s->asked != CK_NEVER) << 7 | s->in_frame << 6);
        s->asked = CK_NEVER;
        return v;
    }
    if (a == 0x5205u || a == 0x5206u) return (uint8_t)(s->factor[0] * s->factor[1] >> (a == 0x5206u ? 8 : 0));
    c->err = CK_UNMODELLED;
    c->r->err_addr = a;
    return 0;
}

static uint8_t read_status(Ctx *c, uint64_t cyc) {
    CkState *s = c->s;
    uint64_t m = 12u * cyc + 2u, up;
    dots_to(s, m);
#ifdef CK_PICTURE
    draw(c->rom, s, m);
    s->second = 0;
    uint8_t hit = (uint8_t)(s->hit << 6 | (s->bus & 0x1Fu));
#else
    uint8_t hit = 0;
#endif
    up = done_at(s->vbl);
    uint8_t v = s->flag;
    s->flag = 0;
    if (up <= m + 4u && !c->gone) {
        if (up <= m) v = 1; /* otherwise one dot early: no flag and no NMI this time */
        c->gone = 1;
        if (c->on && up <= m && c->see < cyc) c->nmi_at = c->see;
        c->on = 0;
    }
    v = (uint8_t)(v << 7 | hit);
#ifdef CK_PICTURE
    s->bus = v;
#endif
    return v;
}

static uint8_t rd(Ctx *c, uint16_t a, uint64_t cyc) {
    CkState *s = c->s;
    if (a < 0x2000u) return s->ram[a & 0x7FFu];
    if (a >= 0x8000u) return c->rom->prg[place(c->rom, s, a)];
    if (a >= 0x2000u && a < 0x4000u && (a & 7u) == 7u) c->s->kept = 0; /* the chip's address moves */
    if (a < 0x4000u && (a & 7u) == 2u) return read_status(c, cyc);
    if (a >= 0x5000u && c->rom->mapper == 5) return read_board(c, a, cyc);
    if (a == 0x4015u) { /* only whether a sample plays; `run` makes sure that nothing else is asked */
        dmc_ticks(s, cyc - 1u);
        c->sound = 1;
        return s->left ? 0x10 : 0;
    }
    if (a == 0x4016u || a == 0x4017u) {
        uint32_t k = a & 1u;
        if (s->strobe) return (uint8_t)(0x40u | (c->pad[k] & 1u));
        uint8_t bit = s->shift[k] & 1u;
        s->shift[k] = (uint8_t)(s->shift[k] >> 1 | 0x80u);
        return (uint8_t)(0x40u | bit);
    }
#ifdef CK_PICTURE
    if (a < 0x4000u && (a & 7u) == 7u) return read_data(c, cyc);
    /* Nothing answers there, and the bus still holds the address's upper byte, which
     * came last. If the index crossed a page it is the byte before, or what a first read found: not here.
     * https://www.nesdev.org/wiki/Open_bus_behavior */
    if (a >= 0x4020u && c->rom->open) return (uint8_t)(a >> 8);
#endif
    c->err = CK_UNMODELLED;
    c->r->err_addr = a;
    return 0;
}

static void write_ctrl(Ctx *c, uint8_t v, uint64_t cyc) {
    CkState *s = c->s;
    uint8_t was = s->ctrl;
    dots_to(s, 12u * cyc + 3u);
    if (s->frame == 0 || (s->frame == 1 && !(s->seen & 1u))) return; /* the chip still warms up */
#ifdef CK_PICTURE
    draw(c->rom, s, 12u * cyc + 7u);
    s->t = (uint16_t)((s->t & 0x73FFu) | (v & 3u) << 10);
#endif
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
    if (c->rom->mapper == 5) {
        if (a >= 0x5000u) { write_board(c, a, v, cyc); return; }
        if ((a & 0xE007u) == 0x2001u || a == 0x4014u) lines_to(s, 12u * cyc + 7u);
        if (a == 0x4014u) lose_count(s);
    }
    if (a >= 0x8000u) {
        /* Most boards have no protection from bus conflicts: https://www.nesdev.org/wiki/Bus_conflict */
        if (c->rom->conflicts) v &= rd(c, a, cyc);
        if (c->rom->mapper == 2) s->bank = v & 15u;
#ifdef CK_PICTURE
        if (c->rom->mapper == 3 && c->rom->chr_len > 0x2000u) { draw(c->rom, s, 12u * cyc + 7u); show_bank(c->rom, s, v); }
        if (c->rom->mapper == 7) {
            if (s->upper != (v >> 4 & 1u)) { draw(c->rom, s, 12u * cyc + 7u); s->upper = v >> 4 & 1u; }
            s->bank = v & 7u;
        }
        if (c->rom->mapper == 9 && a >= 0xA000u) {
            if (a < 0xB000u) { s->bank = v & 15u; return; }
            draw(c->rom, s, 12u * cyc + 7u);
            if (a < 0xF000u) s->banks[(a >> 12) - 11u] = v & 31u;
            else s->wires = (uint8_t)(1u + (v & 1u ? KIT_HORIZONTAL : KIT_VERTICAL));
        }
#endif
        return;
    }
    if (a < 0x4000u) {
#ifdef CK_PICTURE
        s->bus = v;
#endif
        if ((a & 7u) >= 6u) s->kept = 0; /* the chip's address moves */
        if ((a & 7u) == 0u) write_ctrl(c, v, cyc);
        else if ((a & 7u) == 1u) {
            dots_to(s, 12u * cyc + 7u);
#ifdef CK_PICTURE
            draw(c->rom, s, 12u * cyc + 7u);
#endif
            if (s->frame > 1 || (s->seen & 1u)) {
                if (!(v & 0x18u)) {
                    if (s->mask & 0x18u) s->kept = keeps_read(s, 12u * cyc + 7u);
                    lose_count(s);
                }
                /* the reads that tell a line begin in dot 337 of the one before */
                else if (!(s->mask & 0x18u)) s->resume = (uint8_t)lines_begun(s, 12u * cyc + 7u, s->kept ? 8 : 9);
                s->mask = v;
            }
        }
#ifdef CK_PICTURE
        else if (s->frame > 1 || (s->seen & 1u)) write_picture(c, a & 7u, v, cyc);
#endif
        return;
    }
    if (a == 0x4014u) {
        s->oam = 1;
#ifdef CK_PICTURE
        /* The processor stands still until the copy is done, so nothing can change what is copied. */
        draw(c->rom, s, 12u * cyc + 7u);
        if (v >= 0x20u || s->oam_at) { c->err = CK_UNMODELLED; c->r->err_addr = a; }
        else {
            memcpy(s->sprite, s->ram + (v & 7u) * 256u, 4);
            if (c->rom->mapper == 9) memcpy(s->sprites, s->ram + (v & 7u) * 256u, 256);
        }
#endif
    }
    else if (a == 0x4016u) {
        if ((v | s->strobe) & 1u) { s->shift[0] = c->pad[0]; s->shift[1] = c->pad[1]; }
        s->strobe = v & 1u;
    } else if (a == 0x4010u) {
        s->rate = v;
        if ((v & 0x80u) && (s->left || s->request != CK_NEVER)) { c->err = CK_UNMODELLED; c->r->err_addr = a; }
        dmc_ticks(s, cyc - 1u);
        s->period = RATE[v & 15u];
    } else if (a == 0x4012u) s->begin = (uint16_t)(0xC000u + v * 64u);
    else if (a == 0x4013u) s->length = (uint16_t)(v * 16u + 1u);
    else if (a == 0x4015u) {
        if ((v & 0x10u) && (s->rate & 0x80u)) { c->err = CK_UNMODELLED; c->r->err_addr = a; }
        write_4015(s, cyc, v);
    }
}

/* ---- instructions */

/* Cycles of the unofficial opcodes; 0: not one of them, or one that differs from console to console. */
#define UNSTABLE(op) ((op) == OP_JAM || (op) == OP_ANE || (op) == OP_LXA || (op) == OP_LAS || (op) == OP_SHA || (op) == OP_SHX || (op) == OP_SHY || (op) == OP_TAS)
#define ODD_ROW(code, name, mode, len, cycles, cross, access, tail, official) (official) || UNSTABLE(OP_##name) ? 0 : (cycles),
static const uint8_t UNOFFICIAL[256] = {KIT_OPS(ODD_ROW)};


#define RAMAT(ad) s->ram[(ad) & 0x7FFu]
/* The sample channel can stop the processor before the cycle that touches a register. */
/* A sample that stops the processor in the cycle of a read makes it read once more after the byte has come, and the
 * first read has let go of the MMC5's interrupt already. The byte may be the sample's last one, which the second read of
 * $4015 then knows: https://www.nesdev.org/wiki/DMA#Register_conflicts */
#define AGAIN(out, addr) do { if (ask < cyc) { uint64_t f_; uint32_t n_ = (uint32_t)(cyc - start), m_ = stall(s, op, start, n_, n_, 0, &f_); if (m_) { cyc += m_; (out) = rd(c, addr, cyc - 1u); } ask = dmc_next(s); } } while (0)
#define WAITS do { while (ask < cyc - 1u) { uint64_t f_; uint32_t n_ = (uint32_t)(cyc - start), m_ = stall(s, op, start, n_, n_ - 1u, 0, &f_); cyc += m_; ask = dmc_next(s); if (!m_) break; } } while (0)
#define RD(ad, out) do { uint16_t t_ = (ad); (out) = t_ < 0x2000u ? ram[t_ & 0x7FFu] : t_ >= 0x8000u ? win[t_ >> 13 & 3u][t_ & 0x1FFFu] : 0; \
        if (gap && t_ >= 0x8000u && (gap >> (t_ >> 13 & 3u) & 1u)) { c->err = CK_UNMODELLED; r->err_addr = t_; } \
        if (t_ >= 0x2000u && t_ < 0x8000u) { WAITS; (out) = rd(c, t_, cyc - 1u); if (t_ == 0x4015u || (five && t_ == 0x5204u)) AGAIN(out, t_); io = 1; } } while (0)
#define WR(ad, val) do { uint16_t t_ = (ad); uint8_t v_ = (val); \
        if (t_ < 0x2000u) { t_ &= 0x7FFu; NOTE(t_, cyc - 1u); if (r->watch && t_ >= r->watch_lo && t_ <= r->watch_hi) { SAVE; r->watch(r->user, s, at, t_, ram[t_], v_); } ram[t_] = v_; } \
        else { if (t_ < 0x8000u) WAITS; wr_io(c, t_, v_, cyc - 1u); windows(rom, s, win); gap = gaps(rom, s); io = 1; } } while (0)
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
/* The unofficial opcodes that do the same on every console. https://www.nesdev.org/wiki/CPU_unofficial_opcodes */
#define BOTH(o, len, A, X, Y) case o: A; RD(ad, m); X; WR(ad, m); Y; pc += len; break;
#define BOTH7(z, zx, ab, ax, ay, ix, iy, X, Y) BOTH(z, 2, A_ZP, X, Y) BOTH(zx, 2, A_ZX, X, Y) BOTH(ab, 3, A_AB, X, Y) \
        BOTH(ax, 3, A_AXW, X, Y) BOTH(ay, 3, A_AYW, X, Y) BOTH(ix, 2, A_IX, X, Y) BOTH(iy, 2, A_IYW, X, Y)
#define DO_LAX a = x = m; NZ(m)
#define DO_NONE (void)m
#define DO_ANC a &= m; NZ(a); cf = a >> 7
#define DO_ALR a &= m; cf = a & 1u; a >>= 1; NZ(a)
#define DO_ARR a = (uint8_t)((a & m) >> 1 | cf << 7); NZ(a); cf = (a >> 6) & 1u; vf = ((a >> 6) ^ (a >> 5)) & 1u
#define DO_AXS do { uint8_t t_ = a & x; cf = t_ >= m; x = (uint8_t)(t_ - m); NZ(x); } while (0)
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

/* INC r; CLC; LDA r; ADC f; STA r; JMP back, `k` times over. */
static void stir_more(uint32_t f, uint8_t *r, uint8_t *cf, uint64_t k) {
    if (!k) return;
    uint32_t v = (uint32_t)((*r + (k - 1u) * (f + 1u) + 1u) & 255u) + f;
    *r = (uint8_t)v;
    *cf = (uint8_t)(v >> 8);
}

/* ---- code where nothing is connected. Every read there finds the byte that the bus carried in the
 * cycle before, so each access counts, the idle ones of an instruction too.
 * https://www.nesdev.org/wiki/Open_bus_behavior and https://www.nesdev.org/6502_cpu.txt */
static uint8_t bus_read(Ctx *c, uint8_t *bus, uint16_t a, uint64_t cyc) {
    if (a >= 0x4020u && a < 0x8000u) return *bus;
    if (a >= 0x4000u && a < 0x4020u) {
        if (a == 0x4015u) { c->err = CK_UNMODELLED; c->r->err_addr = a; return 0; }
        if (a != 0x4016u && a != 0x4017u) return *bus;
        return *bus = (uint8_t)((*bus & 0xE0u) | (rd(c, a, cyc) & 0x1Fu));
    }
#ifdef CK_PICTURE
    /* A register that can only be written gives the byte that last went over the chip's own pins. */
    if (a >= 0x2000u && a < 0x4000u && (a & 7u) != 2u && (a & 7u) != 7u && (a & 7u) != 4u) return *bus = c->s->bus;
#endif
    return *bus = rd(c, a, cyc);
}
static void bus_write(Ctx *c, uint8_t *bus, uint16_t a, uint8_t v, uint64_t cyc) {
    CkRun *r = c->r;
    *bus = v;
    if (a >= 0x2000u) { wr_io(c, a, v, cyc); return; }
    a &= 0x7FFu;
    if (r->watch && a >= r->watch_lo && a <= r->watch_hi) r->watch(r->user, c->s, c->s->pc, a, c->s->ram[a], v);
    c->s->ram[a] = v;
}

/* One instruction. `*bus` is the byte that the cycle before left. Returns 1 for a taken branch in its page. */
static int open_step(Ctx *c, uint8_t *bus) {
    CkState *s = c->s;
    uint64_t t = s->cyc;
    uint16_t pc = s->pc, ad = 0;
    uint8_t p = s->p, lo, hi, v = 0;
    int early = 0;
#define GET(a) bus_read(c, bus, (uint16_t)(a), t++)
#define PUT(a, v) bus_write(c, bus, (uint16_t)(a), (uint8_t)(v), t++)
#define SETNZ(v) (p = (uint8_t)((p & ~(N | Z)) | ((v) & N) | ((v) ? 0 : Z)))
#define SETC(on) (p = (uint8_t)((p & ~C) | ((on) ? C : 0)))
    uint8_t op = GET(pc++), row = op >> 5, form = op & 0x1Fu, kind = op & 3u;
    c->r->opened++;
    if (form == 0x12u || (form == 2u && row < 4u) || op == 0x8Bu || op == 0xABu || op == 0x93u || (op >= 0x9Bu && op <= 0x9Fu && op != 0x9Du) || op == 0xBBu) { c->err = CK_BAD_OPCODE; c->r->err_addr = op; return 0; }
    if (form == 0x10u) {
        static const uint8_t FLAG[4] = {N, V, C, Z};
        int take = !(p & FLAG[row >> 1]) == !(row & 1u);
        lo = GET(pc++);
        if (take) {
            uint16_t to = (uint16_t)(pc + (int8_t)lo);
            GET(pc);
            if ((to ^ pc) & 0xFF00u) GET((pc & 0xFF00u) | (to & 0xFFu)); else early = 1;
            pc = to;
        }
    } else if (op == 0x00u) {
        GET(pc++); PUT(0x100u | s->s--, pc >> 8); PUT(0x100u | s->s--, pc); PUT(0x100u | s->s--, p | B | U);
        p |= I; lo = GET(0xFFFEu); hi = GET(0xFFFFu); pc = (uint16_t)(lo | hi << 8);
    } else if (op == 0x20u) {
        lo = GET(pc++); GET(0x100u | s->s); PUT(0x100u | s->s--, pc >> 8); PUT(0x100u | s->s--, pc); hi = GET(pc); pc = (uint16_t)(lo | hi << 8);
    } else if (op == 0x40u) {
        GET(pc); GET(0x100u | s->s); p = (uint8_t)((GET(0x100u | ++s->s) & ~B) | U); lo = GET(0x100u | ++s->s); hi = GET(0x100u | ++s->s); pc = (uint16_t)(lo | hi << 8);
    } else if (op == 0x60u) {
        GET(pc); GET(0x100u | s->s); lo = GET(0x100u | ++s->s); hi = GET(0x100u | ++s->s); pc = (uint16_t)(lo | hi << 8); GET(pc); pc++;
    } else if (op == 0x4Cu) { lo = GET(pc++); hi = GET(pc); pc = (uint16_t)(lo | hi << 8);
    } else if (op == 0x6Cu) {
        lo = GET(pc++); hi = GET(pc); ad = (uint16_t)(lo | hi << 8); lo = GET(ad); hi = GET((ad & 0xFF00u) | ((ad + 1u) & 0xFFu)); pc = (uint16_t)(lo | hi << 8);
    } else if ((form & 0x0Fu) == 8u || (form & 0x0Fu) == 0x0Au) {
        GET(pc);
        switch (op) {
        case 0x08: PUT(0x100u | s->s--, p | B | U); break;
        case 0x48: PUT(0x100u | s->s--, s->a); break;
        case 0x28: GET(0x100u | s->s); p = (uint8_t)((GET(0x100u | ++s->s) & ~B) | U); break;
        case 0x68: GET(0x100u | s->s); s->a = GET(0x100u | ++s->s); SETNZ(s->a); break;
        case 0x18: p &= (uint8_t)~C; break;
        case 0x38: p |= C; break;
        case 0x58: c->err = CK_UNMODELLED; break;
        case 0x78: p |= I; break;
        case 0xB8: p &= (uint8_t)~V; break;
        case 0xD8: p &= (uint8_t)~D; break;
        case 0xF8: p |= D; break;
        case 0x88: s->y--; SETNZ(s->y); break;
        case 0xC8: s->y++; SETNZ(s->y); break;
        case 0xCA: s->x--; SETNZ(s->x); break;
        case 0xE8: s->x++; SETNZ(s->x); break;
        case 0x98: s->a = s->y; SETNZ(s->a); break;
        case 0xA8: s->y = s->a; SETNZ(s->y); break;
        case 0x8A: s->a = s->x; SETNZ(s->a); break;
        case 0xAA: s->x = s->a; SETNZ(s->x); break;
        case 0xBA: s->x = s->s; SETNZ(s->x); break;
        case 0x9A: s->s = s->x; break;
        case 0x0A: SETC(s->a & 0x80u); s->a = (uint8_t)(s->a << 1); SETNZ(s->a); break;
        case 0x2A: v = p & C; SETC(s->a & 0x80u); s->a = (uint8_t)(s->a << 1 | v); SETNZ(s->a); break;
        case 0x4A: SETC(s->a & 1u); s->a >>= 1; SETNZ(s->a); break;
        case 0x6A: v = p & C; SETC(s->a & 1u); s->a = (uint8_t)(s->a >> 1 | v << 7); SETNZ(s->a); break;
        default: break; /* does nothing */
        }
    } else {
        int imm = form == 0u || form == 2u || form == 9u || form == 0x0Bu;
        int store = row == 4u && !imm, both = !imm && !store && row != 5u && kind >= 2u;
        uint8_t ix = (row == 4u || row == 5u) && kind >= 2u ? s->y : s->x;
        if (imm) v = GET(pc++);
        else if (form == 1u || form == 3u) { lo = GET(pc++); GET(lo); lo = (uint8_t)(lo + s->x); hi = lo; lo = GET(hi); hi = GET((uint8_t)(hi + 1u)); ad = (uint16_t)(lo | hi << 8); }
        else if (form >= 4u && form <= 7u) ad = GET(pc++);
        else if (form >= 0x14u && form <= 0x17u) { ad = GET(pc++); GET(ad); ad = (uint8_t)(ad + ix); }
        else {
            uint16_t base;
            uint8_t add = 0;
            if (form == 0x11u || form == 0x13u) { v = GET(pc++); lo = GET(v); hi = GET((uint8_t)(v + 1u)); add = s->y; }
            else { lo = GET(pc++); hi = GET(pc++); if (form >= 0x1Cu) add = ix; else if (form >= 0x10u) add = s->y; }
            base = (uint16_t)(lo | hi << 8);
            ad = (uint16_t)(base + add);
            if (form >= 0x10u && (store || both || ((ad ^ base) & 0xFF00u))) GET((base & 0xFF00u) | (ad & 0xFFu));
        }
        if (store) PUT(ad, kind == 0u ? s->y : kind == 1u ? s->a : kind == 2u ? s->x : s->a & s->x);
        else {
            if (!imm) v = GET(ad);
            if (both) {
                uint8_t in = p & C;
                PUT(ad, v);
                switch (row) {
                case 0: SETC(v & 0x80u); v = (uint8_t)(v << 1); break;
                case 1: SETC(v & 0x80u); v = (uint8_t)(v << 1 | in); break;
                case 2: SETC(v & 1u); v >>= 1; break;
                case 3: SETC(v & 1u); v = (uint8_t)(v >> 1 | in << 7); break;
                case 6: v--; break;
                default: v++; break;
                }
                PUT(ad, v);
                if (kind == 2u) SETNZ(v);
            }
            if (kind == 1u || (kind == 3u && !imm) || op == 0xEBu) {
                uint8_t w = row == 7u ? (uint8_t)~v : v;
                if (op == 0x89u) { }
                else if (row == 0u) { s->a |= v; SETNZ(s->a); }
                else if (row == 1u) { s->a &= v; SETNZ(s->a); }
                else if (row == 2u) { s->a ^= v; SETNZ(s->a); }
                else if (row == 5u) { s->a = v; if (kind == 3u) s->x = v; SETNZ(v); }
                else if (row == 6u) { SETC(s->a >= v); SETNZ((uint8_t)(s->a - v)); }
                else { unsigned sum = (unsigned)s->a + w + (p & C); p = (uint8_t)((p & ~V) | ((~(s->a ^ w) & (s->a ^ sum) & 0x80u) ? V : 0)); SETC(sum > 255u); s->a = (uint8_t)sum; SETNZ(s->a); }
            } else if (kind == 3u) {
                if (row <= 1u) { s->a &= v; SETNZ(s->a); SETC(s->a & 0x80u); }
                else if (row == 2u) { s->a &= v; SETC(s->a & 1u); s->a >>= 1; SETNZ(s->a); }
                else if (row == 3u) { s->a = (uint8_t)((s->a & v) >> 1 | (p & C) << 7); SETNZ(s->a); SETC(s->a & 0x40u); p = (uint8_t)((p & ~V) | (((s->a >> 6) ^ (s->a >> 5)) & 1u ? V : 0)); }
                else { uint8_t q = s->a & s->x; SETC(q >= v); s->x = (uint8_t)(q - v); SETNZ(s->x); }
            } else if (kind == 2u) { if (row == 5u) { s->x = v; SETNZ(v); }
            } else if (row == 5u) { s->y = v; SETNZ(v); }
            else if (op == 0x24u || op == 0x2Cu) p = (uint8_t)((p & ~(N | V | Z)) | (v & (N | V)) | (v & s->a ? 0 : Z));
            else if (op == 0xC0u || op == 0xC4u || op == 0xCCu) { SETC(s->y >= v); SETNZ((uint8_t)(s->y - v)); }
            else if (op == 0xE0u || op == 0xE4u || op == 0xECu) { SETC(s->x >= v); SETNZ((uint8_t)(s->x - v)); }
        }
    }
#undef GET
#undef PUT
#undef SETNZ
#undef SETC
    s->p = p;
    s->pc = pc;
    s->cyc = t;
    return early;
}

#define TOOK_IRQ 0x02 /* stands for the opcode, which this one can't be: it stops the processor */

/* Runs until an NMI is to be taken (1), the vertical blank has begun without one (0), or an error. */
static int run(Ctx *c) {
    const CkRom *rom = c->rom;
    CkState *s = c->s;
    CkRun *r = c->r;
    uint8_t *ram = s->ram;
    const uint8_t *win[4];
    uint8_t a = s->a, x = s->x, y = s->y, sp = s->s, m, op, ng, zr, vf, cf, pid, io = 0, early;
    uint32_t late = 0; /* cycles that a taken branch waited after it had looked for interrupts */
    uint16_t pc = s->pc, ad = 0, at, w_at[4], opened = 0;
    uint8_t w_old[4], ramcode[3], bus = 0;
    uint32_t nw, gap;
    int taken = 0;
    uint64_t cyc = s->cyc, n = 0, ask = dmc_next(s), start, stop, w_cyc[4], irq = CK_NEVER, irq_was;
    const int five = rom->mapper == 5;
    SETFLAGS(s->p);
    windows(rom, s, win);
    gap = gaps(rom, s);
    c->masked = pid & I;
    stop = quiet_until(c);
    if (five) irq = board_asks(s);
    for (;;) {
        const uint8_t *code;
        const uint8_t listened = pid;
        irq_was = irq;
        if (pc >= 0x8000u) {
            code = win[pc >> 13 & 3u] + (pc & 0x1FFFu);
            if (gap >> (pc >> 13 & 3u) & 1u) { c->err = CK_PC_OPEN; r->err_pc = pc; break; }
        }
        else {
            if (r->open_bus && pc >= 0x4020u) { /* rare, so it has a slow way of its own */
                if (s->oam) { cyc += sprite_dma(s, cyc); s->oam = 0; }
                if (pc != opened) bus = (uint8_t)(pc >> 8); /* whatever led here read this byte last */
                SAVE;
                at = pc;
                early = (uint8_t)open_step(c, &bus);
                late = 0;
                a = s->a, x = s->x, y = s->y, sp = s->s, pc = opened = s->pc, cyc = s->cyc;
                SETFLAGS(s->p);
                windows(rom, s, win);
                gap = gaps(rom, s);
                nw = 0, op = 0xEA, n++;
                if (c->err) { r->err_pc = at; break; }
                ask = dmc_next(s);
                stop = quiet_until(c);
                goto done;
            }
            if (!(r->allow_ram_code && pc < 0x2000u)) { c->err = CK_PC_OPEN; r->err_pc = pc; break; }
            code = 0;
        }
        if (!code || (pc & 0x1FFFu) > 0x1FFDu) {
            if (r->exec_ram && !code) r->exec_ram[pc & 0x7FFu]++;
            for (uint32_t i = 0; i < 3; i++) ramcode[i] = rd(c, (uint16_t)(pc + i), cyc);
            code = ramcode;
        }
        if (s->oam) { cyc += sprite_dma(s, cyc); s->oam = 0; ask = dmc_next(s); }
        at = pc;
        start = cyc;
        op = code[0];
        uint8_t cost = CYC[op];
        if (!cost && !(r->unofficial && (cost = UNOFFICIAL[op]))) { c->err = CK_BAD_OPCODE; r->err_pc = pc; r->err_addr = op; break; }
        n++;
        if (r->exec && pc >= 0x8000u) { uint32_t p = place(rom, s, pc); r->exec[p]++; if (r->exec_page) r->exec_page[p] = (uint8_t)(pc >> 13); }
        cyc += cost;
        early = 0;
        late = 0;
        nw = 0;
        if (ask <= start + 3u && (op == 0xAD || op == 0xBD || op == 0xB9) && ABS16 >> 8 == 0x40u && ((ABS16 + (op == 0xBD ? x : op == 0xB9 ? y : 0u)) & 0xFFFEu) == 0x4016u) {
            /* The read of a controller waits for the sample, so its port hears two reads, before and after
             * the byte is fetched. While the processor's address is there, the port also answers to the low
             * bits of the byte's own: https://www.nesdev.org/wiki/DMA#Register_conflicts */
            dmc_ticks(s, start + 3u);
            if (s->request == start + 3u && s->kind != 2 && !s->strobe) {
                uint32_t port = (OP1 + (op == 0xBD ? x : op == 0xB9 ? y : 0u)) & 1u, low5 = s->next & 0x1Fu;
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
            case 0x58: /* only the MMC5 has an interrupt here */
                if (!five) { c->err = CK_UNMODELLED; r->err_pc = pc; break; }
                pid &= (uint8_t)~I; io = 1; pc++; break;
            case 0x78: pid |= I; pc++; break;
            case 0xB8: vf = 0; pc++; break;
            case 0xD8: pid &= (uint8_t)~D; pc++; break;
            case 0xF8: pid |= D; pc++; break;
            case 0xEA: pc++; break;
            case 0x48: PUSH(a, cyc - 1u); pc++; break;
            case 0x08: PUSH(FLAGS | B, cyc - 1u); pc++; break;
            case 0x68: a = PULL; NZ(a); pc++; break;
            case 0x28: { uint8_t f = PULL; SETFLAGS(f); io |= (uint8_t)five; pc++; break; }
            BRANCH(0x10, !(ng & 0x80u)) BRANCH(0x30, ng & 0x80u) BRANCH(0x50, !vf) BRANCH(0x70, vf)
            BRANCH(0x90, !cf) BRANCH(0xB0, cf) BRANCH(0xD0, zr) BRANCH(0xF0, !zr)
            case 0x4C: {
                pc = ABS16;
                if (at < 0x8000u) break;
                uint8_t loop = rom->stirs[place(rom, s, at)];
                uint64_t till = stop < ask ? stop : ask;
                if (loop && till != CK_NEVER && till > cyc + 64u && !((pc ^ at) & 0xE000u)) {
                    static const uint8_t TURN[4] = {0, 12, 3, 19}, LONG[4] = {0, 4, 1, 6}, BACK[6] = {0, 2, 4, 6, 7, 9};
                    uint64_t k = (till - cyc - 40u) / TURN[loop];
                    if (loop == 1) stir(ram[code[-5]], &ram[code[-3]], &cf, k);
                    if (loop == 3) stir_more(ram[code[-3]], &ram[code[-1]], &cf, k);
                    cyc += TURN[loop] * k;
                    n += LONG[loop] * k;
                    if (r->exec) for (uint32_t i = 0, p = place(rom, s, at); i < LONG[loop]; i++) r->exec[p - BACK[i]] += (uint32_t)k;
                }
                break;
            }
            case 0x6C: { uint8_t lo, hi; ad = ABS16; RD(ad, lo); RD((uint16_t)((ad & 0xFF00u) | ((ad + 1u) & 0xFFu)), hi); pc = (uint16_t)(lo | hi << 8); break; }
            case 0x20: { uint16_t ret = (uint16_t)(pc + 2u); ad = ABS16; PUSH(ret >> 8, start + 3u); PUSH((uint8_t)ret, start + 4u); pc = ad; break; }
            case 0x60: { uint8_t lo = PULL; uint8_t hi = PULL; pc = (uint16_t)((lo | hi << 8) + 1u); break; }
            case 0x40: { uint8_t f = PULL; SETFLAGS(f); io |= (uint8_t)five; uint8_t lo = PULL; uint8_t hi = PULL; pc = (uint16_t)(lo | hi << 8); break; }
            case 0x00: {
                uint16_t ret = (uint16_t)(pc + 2u);
                PUSH(ret >> 8, start + 2u); PUSH((uint8_t)ret, start + 3u); PUSH(FLAGS | B, start + 4u);
                pid |= I;
                pc = (uint16_t)(win[3][0x1FFEu] | win[3][0x1FFFu] << 8);
                break;
            }
            /* unofficial, reached only if the caller allows them */
            BOTH7(0x07, 0x17, 0x0F, 0x1F, 0x1B, 0x03, 0x13, DO_ASL, DO_ORA)
            BOTH7(0x27, 0x37, 0x2F, 0x3F, 0x3B, 0x23, 0x33, DO_ROL, DO_AND)
            BOTH7(0x47, 0x57, 0x4F, 0x5F, 0x5B, 0x43, 0x53, DO_LSR, DO_EOR)
            BOTH7(0x67, 0x77, 0x6F, 0x7F, 0x7B, 0x63, 0x73, DO_ROR, DO_ADC)
            BOTH7(0xC7, 0xD7, 0xCF, 0xDF, 0xDB, 0xC3, 0xD3, DO_DEC, DO_CMP)
            BOTH7(0xE7, 0xF7, 0xEF, 0xFF, 0xFB, 0xE3, 0xF3, DO_INC, DO_SBC)
            LOADOP(0xA7, 2, A_ZP, DO_LAX) LOADOP(0xB7, 2, A_ZY, DO_LAX) LOADOP(0xAF, 3, A_AB, DO_LAX) LOADOP(0xBF, 3, A_AY, DO_LAX) LOADOP(0xA3, 2, A_IX, DO_LAX) LOADOP(0xB3, 2, A_IY, DO_LAX)
            STORE(0x87, 2, A_ZP, a & x) STORE(0x97, 2, A_ZY, a & x) STORE(0x8F, 3, A_AB, a & x) STORE(0x83, 2, A_IX, a & x)
            IMMOP(0x0B, DO_ANC) IMMOP(0x2B, DO_ANC) IMMOP(0x4B, DO_ALR) IMMOP(0x6B, DO_ARR) IMMOP(0xCB, DO_AXS) IMMOP(0xEB, DO_SBC)
            IMMOP(0x80, DO_NONE) IMMOP(0x82, DO_NONE) IMMOP(0x89, DO_NONE) IMMOP(0xC2, DO_NONE) IMMOP(0xE2, DO_NONE)
            LOADOP(0x04, 2, A_ZP, DO_NONE) LOADOP(0x44, 2, A_ZP, DO_NONE) LOADOP(0x64, 2, A_ZP, DO_NONE)
            LOADOP(0x14, 2, A_ZX, DO_NONE) LOADOP(0x34, 2, A_ZX, DO_NONE) LOADOP(0x54, 2, A_ZX, DO_NONE) LOADOP(0x74, 2, A_ZX, DO_NONE) LOADOP(0xD4, 2, A_ZX, DO_NONE) LOADOP(0xF4, 2, A_ZX, DO_NONE)
            LOADOP(0x0C, 3, A_AB, DO_NONE) LOADOP(0x1C, 3, A_AX, DO_NONE) LOADOP(0x3C, 3, A_AX, DO_NONE) LOADOP(0x5C, 3, A_AX, DO_NONE) LOADOP(0x7C, 3, A_AX, DO_NONE) LOADOP(0xDC, 3, A_AX, DO_NONE) LOADOP(0xFC, 3, A_AX, DO_NONE)
            case 0x1A: case 0x3A: case 0x5A: case 0x7A: case 0xDA: case 0xFA: pc++; break;
            default: c->err = CK_BAD_OPCODE; r->err_pc = at; r->err_addr = op; break;
        }
        if (c->err) { r->err_pc = at; break; }
        if (cyc > ask) {
            cyc += stalls(s, op, start, cyc, w_cyc, nw, early ? &late : NULL);
            ask = dmc_next(s);
        }
        if (io) {
            io = 0;
            if (c->sound) { /* AND #$10 or AND #0 has to follow */
                const uint8_t *next = win[pc >> 13 & 3u] + (pc & 0x1FFFu);
                c->sound = 0;
                if (op != 0xAD || pc < 0x8000u || (pc & 0x1FFFu) == 0x1FFFu || next[0] != 0x29 || (next[1] & ~0x10u)) { c->err = CK_UNMODELLED; r->err_addr = 0x4015u; }
            }
            if (c->err) { r->err_pc = at; break; }
            ask = dmc_next(s);
            c->masked = pid & I;
            stop = quiet_until(c);
            if (five) irq = board_asks(s);
        }
    done:
        if (cyc <= stop) continue;
        if (s->frame && !(s->seen & 2u)) { dots_to(s, 12u * (cyc - 1u) + 7u); plan(c); }
        if (five) { lines_to(s, 12u * (cyc - 1u) + 7u); irq = board_asks(s); }
        for (uint32_t i = 0; i < nw; i++)
            if (w_cyc[i] > c->cut && r->late < 8) { r->late_at[r->late] = w_at[i]; r->late_old[r->late++] = w_old[i]; }
        uint64_t seen = nmi_seen(c);
        if (seen != CK_NEVER && seen + 2u + early + late <= cyc) {
            if (op == TOOK_IRQ) { c->err = CK_UNMODELLED; r->err_pc = at; r->err_addr = 0xFFFEu; break; } /* one could take the other's vector */
            taken = 1;
            break;
        }
        if (five && op != TOOK_IRQ) {
            /* The line is looked at before the last cycle, so an instruction that lets go of it there comes too late,
             * and one that changes the flag still goes by the old one. https://www.nesdev.org/wiki/CPU_interrupts */
            uint8_t flag = op == 0x58 || op == 0x78 || op == 0x28 ? listened : pid;
            if (!(flag & I) && ((irq_was != CK_NEVER && irq_was + 2u + early + late <= cyc) || (irq != CK_NEVER && irq + 2u + early + late <= cyc))) {
                if (s->oam) { cyc += sprite_dma(s, cyc); s->oam = 0; }
                at = pc, start = cyc, nw = 0, early = 0, late = 0, op = TOOK_IRQ;
                PUSH(pc >> 8, start + 2u); PUSH((uint8_t)pc, start + 3u); PUSH(FLAGS, start + 4u);
                pid |= I;
                pc = (uint16_t)(win[3][0x1FFEu] | win[3][0x1FFFu] << 8);
                cyc += 7u;
                cyc += stalls(s, 0x00, start, cyc, w_cyc, nw, NULL);
                ask = dmc_next(s);
                c->masked = 1;
                stop = quiet_until(c);
                goto done;
            }
        }
        if (seen > cyc - 1u && c->see <= cyc - 1u) break;
        c->masked = pid & I;
        stop = quiet_until(c);
    }
    SAVE;
    r->instrs += n;
    return taken;
}

static void take_nmi(Ctx *c) {
    CkState *s = c->s;
    uint64_t at;
    if (s->oam) { s->cyc += sprite_dma(s, s->cyc); s->oam = 0; }
    at = s->cyc;
    if (c->rom->mapper == 5) { lines_to(s, 12u * at + 7u); lose_count(s); }
    s->ram[0x100u | s->s--] = (uint8_t)(s->pc >> 8);
    s->ram[0x100u | s->s--] = (uint8_t)s->pc;
    s->ram[0x100u | s->s--] = (uint8_t)((s->p & ~B) | U);
    s->p |= I;
    s->pc = (uint16_t)(rd(c, 0xFFFAu, at) | rd(c, 0xFFFBu, at) << 8);
    s->cyc += 7u;
    s->cyc += stalls(s, 0x00, at, s->cyc, NULL, 0, NULL);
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
#ifdef CK_PICTURE
    draw_to(c->rom, s, 241 * (int32_t)LINE);
    s->drawn = TOP;
    s->fetched = -2;
    s->past = 0;
#endif
    if (c->rom->mapper == 5) lines_to(s, done_at(s->vbl));
    s->mmc5_line = s->resume = s->in_frame = s->counter = 0;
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
    s->asked = CK_NEVER;
    s->mode = 3; /* the last page stands at the top, whatever the mode: https://www.nesdev.org/wiki/MMC5#Mapper_state */
    memset(s->page, 0xFF, sizeof s->page);
#ifdef CK_PICTURE
    s->blind = rom->mapper == 5;
    s->wires = rom->mapper == 7 ? 0 : (uint8_t)(1u + rom->wires);
    s->fixed = rom->chr_len != 0;
    memset(s->found, 0xFF, sizeof s->found);
    if (rom->mapper == 9) s->wires = 1u + KIT_VERTICAL; /* the board's own switch, and what it is at power-on nobody knows */
    else if (s->fixed) show_bank(rom, s, 0);
#endif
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
    if (s->asked != CK_NEVER) s->asked = s->asked >= by ? s->asked - by : 0;
    s->starts = s->starts > by ? s->starts - by : 0;
    s->stops = s->stops > by ? s->stops - by : 0;
    s->loaded = s->loaded > by ? s->loaded - by : 0;
    s->frame = 2u + (s->frame & 1u);
}

int ck_load(const char *path, CkRom *rom, char *err, size_t errlen) {
    memset(rom, 0, sizeof *rom);
    KitImage im;
    const char *why;
    uint8_t *d = kit_load(path, &im, &why);
    if (!d) { snprintf(err, errlen, "%s", why); return -1; }
    int ok = im.mapper == 0 || im.mapper == 2 || im.mapper == 3 || im.mapper == 5;
#ifdef CK_PICTURE
    ok = (ok && im.wires != KIT_FOUR) || (im.mapper == 7 && im.prg_len >= 0x8000u) || (im.mapper == 9 && im.prg_len == 0x20000u && im.chr_len);
#endif
    ok = ok && im.prg_len >= 0x4000u && im.prg_len <= 0x40000u && !(im.prg_len & (im.prg_len - 1u)) && im.chr_len <= CK_MAX_CHR && im.chr_len % 0x2000u == 0;
    if (ok) {
        rom->mapper = (uint8_t)im.mapper;
        rom->prg_len = (uint32_t)im.prg_len;
        rom->chr_len = (uint32_t)im.chr_len;
        memcpy(rom->prg, d + im.prg_at, im.prg_len);
        if (im.mapper == 9) {
            const uint8_t *from = d + im.prg_at, *end = from + im.prg_len;
            for (uint32_t b = 0; b < 16; b++) {
                memcpy(rom->prg + b * 0x4000u, from + b * 0x2000u % im.prg_len, 0x2000u);
                memcpy(rom->prg + b * 0x4000u + 0x2000u, end - 0x6000u, 0x2000u);
            }
            memcpy(rom->prg + 0x40000u, end - 0x4000u, 0x4000u);
            rom->prg_len = 0x44000u;
        }
        memcpy(rom->chr, d + im.chr_at, im.chr_len);
        rom->wires = im.wires;
        rom->open = im.mapper == 7 || (im.nes2 && !im.prg_ram && !im.prg_nvram);
        /* Submapper 0 is taken as `ratnes` does: AxROM without conflicts, the others with them. */
        rom->conflicts = im.mapper == 7 ? im.submapper == 2 : im.mapper && im.mapper != 9 && im.mapper != 5 && im.submapper != 1;
    } else snprintf(err, errlen, "mapper %u with %llu bytes of PRG is not supported", im.mapper, (unsigned long long)im.prg_len);
    free(d);
    if (!ok) return -1;
    for (uint32_t p = 9; p + 2u < rom->prg_len; p++) {
        /* An MMC5 can put a page into any window: there only the place in the page is compared, and `run` looks at the rest. */
        const uint8_t *q = rom->prg + p - 6;
        uint32_t in = rom->mapper == 5 ? 0x1FFFu : 0x3FFFu;
        int high = rom->mapper == 7 ? (p & 0x4000u) != 0 : p >= rom->prg_len - 0x4000u;
        uint32_t cpu = rom->mapper == 5 ? p & in : (p & in) + (high ? 0xC000u : 0x8000u), to = q[7] | (uint32_t)q[8] << 8;
        if (rom->mapper == 5) to &= in;
        if ((p & in) > in - 2u || q[6] != 0x4C) continue;
        if (to == cpu) rom->stirs[p] = 2;
        else if ((p & in) >= 6u && q[0] == 0xA5 && q[2] == 0x65 && q[4] == 0x85 && q[3] == q[5] && q[1] != q[3] && to + 6u == cpu) rom->stirs[p] = 1;
        else if ((p & in) >= 9u && q[-3] == 0xE6 && q[-1] == 0x18 && q[0] == 0xA5 && q[2] == 0x65 && q[4] == 0x85 && q[-2] == q[1] && q[1] == q[5] && q[3] != q[5] && to + 9u == cpu) rom->stirs[p] = 3;
    }
    return 0;
}

const char *ck_error(CkError e) {
    static const char *const T[] = {"ok", "unofficial opcode", "code outside ROM", "no NMI", "not modelled"};
    return T[e];
}
