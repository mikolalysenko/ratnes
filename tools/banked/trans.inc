/* trans.inc: runs what translate.py has made of a program; banked.c includes it if BK_TRANSLATED names
 * that file. A block is a function that goes on to the next one by a jump, with the registers in its
 * arguments: nz is the value that the flags N and Z come from (bit 8 means N too), t counts cycles in
 * its low 40 bits and instructions above them. At a place without a block, after a write that switches
 * NMI on, and after a write into the translated part of cartridge RAM it leaves, and the interpreter
 * goes on. The picture is brought up to date only when a register is used, for nothing else sees it. */
#define ARGS uint8_t *ram, Ctx *c, uint32_t a, uint32_t x, uint32_t y, uint32_t nz, uint32_t cf, uint64_t t
#define PASS ram, c, a, x, y, nz, cf, t
#define USES uint32_t m = 0, ad = 0, by = 0, over = 0; (void)m; (void)ad; (void)by; (void)over
#if defined(__clang__) || (defined(__GNUC__) && __GNUC__ >= 15)
#define TAIL __attribute__((musttail)) return
#elif defined(__OPTIMIZE__)
#define TAIL return /* a jump all the same, with -O2 */
#else
#error "translated code needs -O2, or a compiler that knows musttail"
#endif
#define CYCLES ((1ull << 40) - 1u)
#define TIME(n_, cy_) t += ((uint64_t)(n_) << 40) + (cy_)

#undef NZ /* fast.inc has its own */
#define NZ(v_) nz = (v_)
#define SETFLAGS_(f_) do { nz = ((f_) & Z ? 0u : 1u) | ((uint32_t)(f_) & N) << 1; c->vf = ((f_) >> 6) & 1u; cf = (f_) & C; c->pid = (f_); } while (0)
#define FLAGS_ (uint8_t)((nz & 0x180u ? N : 0u) | (uint32_t)c->vf << 6 | U | (c->pid & (D | I)) | (nz & 0xFFu ? 0u : Z) | cf)
#define LOWEST do { if (c->sp < c->lowest) c->lowest = c->sp; } while (0)
#define PUSH_(v_) do { ram[0x100u | c->sp] = (uint8_t)(v_); c->sp--; LOWEST; } while (0)
#define PULL_ (c->sp++, ram[0x100u | c->sp])
#define ZPW_(z_) (ram[(z_)] | (uint32_t)ram[((z_) + 1u) & 0xFFu] << 8)

#define DO_ORA_ a |= m; NZ(a)
#define DO_AND_ a &= m; NZ(a)
#define DO_EOR_ a ^= m; NZ(a)
#define DO_LDA_ a = m; NZ(a)
#define DO_LDX_ x = m; NZ(x)
#define DO_LDY_ y = m; NZ(y)
#define DO_ADC_ do { const uint32_t t_ = a + m + cf; c->vf = (uint8_t)((~(a ^ m) & (a ^ t_) & 0x80u) >> 7); cf = t_ >> 8; a = t_ & 0xFFu; NZ(a); } while (0)
#define DO_SBC_ m ^= 0xFFu; DO_ADC_
#define COMPARE(r_) cf = (r_) >= m; NZ(((r_) - m) & 0xFFu)
#define DO_CMP_ COMPARE(a)
#define DO_CPX_ COMPARE(x)
#define DO_CPY_ COMPARE(y)
#define DO_BIT_ nz = (m & a) | (m & 0x80u) << 1; c->vf = (m >> 6) & 1u

#define GO(pc_) do { const uint32_t to_ = (pc_); c->pc = (uint16_t)to_; TAIL t_blocks[c->index[to_ >> 13][to_ & 0x1FFFu]](PASS); } while (0)
#define LIMIT(pc_) if (__builtin_expect((t >> 40) > c->r->max_instrs, 0)) { c->pc = (uint16_t)(pc_); TAIL limit(PASS); }
#define CALL(hi_, lo_) do { const uint8_t s_ = c->sp; ram[0x100u | s_] = (hi_); ram[0x100u | (uint8_t)(s_ - 1u)] = (lo_); c->sp = (uint8_t)(s_ - 2u); LOWEST; } while (0)
#define BACK do { const uint8_t s_ = c->sp; ad = ((ram[0x100u | (uint8_t)(s_ + 1u)] | (uint32_t)ram[0x100u | (uint8_t)(s_ + 2u)] << 8) + 1u) & 0xFFFFu; \
        c->sp = (uint8_t)(s_ + 2u); LIMIT(ad); GO(ad); } while (0)
#define RETURN do { m = PULL_; SETFLAGS_(m); ad = PULL_; ad |= (uint32_t)PULL_ << 8; c->pc = (uint16_t)ad; if (c->sp == c->s->idle_s) TAIL finish(PASS); LIMIT(ad); GO(ad); } while (0)
#define T_OPEN (T_MAPPER ? 0x6000u : 0x8000u) /* from here on every address is memory */
#define READ(ad_, own_) ((ad_) < 0x2000u ? ram[(ad_) & 0x7FFu] : (ad_) >= T_OPEN ? c->map[(ad_) >> 13][(ad_) & 0x1FFFu] : io_rd(c, (uint16_t)(ad_), t, (own_)))
#define WRITE(ad_, v_, own_, next_) do { const uint32_t w_ = (ad_) - 0x6000u; \
        if ((ad_) < 0x2000u) ram[(ad_) & 0x7FFu] = (uint8_t)(v_); \
        else if (T_MAPPER && w_ < 0x2000u && not_code(w_, T_LO, T_HI)) ram[BK_RAM + w_] = (uint8_t)(v_); \
        else { t = io_wr(c, (uint16_t)(ad_), (uint8_t)(v_), t, (own_)); if (c->hand) { c->pc = (uint16_t)(next_); TAIL leave(PASS); } } } while (0)

typedef int Block(ARGS);
static inline int not_code(uint32_t w, uint32_t lo, uint32_t hi) { return w < lo || w >= hi; }

static void put_back(ARGS) {
    BkState *s = c->s;
    s->a = (uint8_t)a; s->x = (uint8_t)x; s->y = (uint8_t)y; s->s = c->sp; s->pc = c->pc; s->p = FLAGS_;
    c->r->in_blocks += (t >> 40) - c->r->instrs;
    c->r->cycles = t & CYCLES; c->r->instrs = t >> 40; c->r->min_s = c->lowest;
    (void)ram;
}
static int leave(ARGS) { put_back(PASS); picture(c); return 0; }
static int finish(ARGS) { put_back(PASS); return 1; }
static int limit(ARGS) { put_back(PASS); c->err = BK_STEP_LIMIT; c->r->err_pc = c->pc; return 0; }
static uint32_t io_rd(Ctx *c, uint16_t ad, uint64_t t, uint32_t own) {
    c->r->cycles = (t & CYCLES) - own; /* vertical blanks that began before this instruction */
    picture(c);
    c->r->cycles = t & CYCLES;
    return rd(c, ad);
}
static uint64_t io_wr(Ctx *c, uint16_t ad, uint8_t v, uint64_t t, uint32_t own);

#include BK_TRANSLATED

/* Which bank is in now; the translation knows only 16 KiB at $8000 and the last bank at $C000. */
static void banks(Ctx *c) {
    const BkState *s = c->s;
    if (!T_MAPPER) return;
    if (!wram_on(c->rom, s) || ((s->m_ctrl >> 2) & 3u) != 3u) { c->hand = c->off = 1; return; }
    const uint32_t b = prg_offset(c->rom, s, 0x8000u);
    c->low = c->rom->prg + b;
    for (uint32_t i = 0; i < 2; i++) { c->map[4u + i] = c->low + i * 0x2000u; c->index[4u + i] = t_index + b + i * 0x2000u; }
}
static uint64_t io_wr(Ctx *c, uint16_t ad, uint8_t v, uint64_t t, uint32_t own) {
    c->r->cycles = (t & CYCLES) - own;
    picture(c);
    c->r->cycles = t & CYCLES;
    wr(c, ad, v);
    if (ad >= 0x8000u) { if (!c->s->m_count) banks(c); }
    else if (ad >= 0x6000u) { if (T_MAPPER) c->hand = c->off = 1; }
    else if (c->enabled) c->hand = 1;
    return (t & ~CYCLES) | c->r->cycles;
}
static int right_program(const BkRom *rom) {
    static const BkRom *known;
    static int right;
    if (known == rom) return right;
    uint64_t h = 1469598103934665603ull;
    for (uint32_t i = 0; i < rom->prg_len; i += 8u) {
        uint64_t v = 0;
        for (int j = 7; j >= 0; j--) v = v << 8 | rom->prg[i + (uint32_t)j];
        h = (h ^ v) * 1099511628211ull;
        h ^= h >> 29;
    }
    right = rom->mapper == T_MAPPER && rom->prg_len == T_PRG && h == T_SUM;
    known = rom;
    return right;
}
/* Runs from the state on until the RTI that ends the step (returns 1), or a place where the interpreter has to go on (0). */
static int translated(Ctx *c, BkError *err) {
    static const uint16_t none[0x2000];
    BkState *s = c->s;
    BkRun *r = c->r;
    if (!c->ready) {
        c->off = 1;
        if (r->max_instrs >= 1u << 23 || !right_program(c->rom)) return 0; /* t has 24 bits for the instructions */
        for (uint32_t i = 0; t_spans[i][1]; i++) if (memcmp(s->wram + t_spans[i][0], t_wram + t_spans[i][0], t_spans[i][1])) return 0;
        c->off = 0;
        for (uint32_t i = 0; i < 8; i++) { c->map[i] = i == 3u ? s->wram : i < 4u ? 0 : c->rom->prg + (i - 4u) * 0x2000u % T_PRG; c->index[i] = i < 4u ? none : t_index + (i - 4u) * 0x2000u % T_PRG; }
        if (T_MAPPER) {
            c->index[3] = t_index + T_PRG;
            for (uint32_t i = 6; i < 8; i++) { c->map[i] = c->rom->prg + T_PRG - (8u - i) * 0x2000u; c->index[i] = t_index + T_PRG - (8u - i) * 0x2000u; }
        }
        c->prg = c->rom->prg;
        c->ready = 1;
        banks(c);
        if (c->off) return 0;
    }
    uint32_t nz, cf;
    const uint32_t f = s->p;
    SETFLAGS_(f);
    c->hand = 0;
    c->err = BK_OK;
    c->sp = s->s;
    c->lowest = r->min_s;
    c->pc = s->pc;
    const int end = t_blocks[c->index[s->pc >> 13][s->pc & 0x1FFFu]](s->ram, c, s->a, s->x, s->y, nz, cf, r->instrs << 40 | r->cycles);
    *err = c->err;
    return end;
}
