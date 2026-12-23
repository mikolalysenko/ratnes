/* fast.inc: the plain instruction loop, included by banked.c. It does what one() does, for a step
 * without counters or a watch: registers in local variables, flags kept as the values they come
 * from, and the program read through a map of 8 KiB pages. It hands over to one() as soon as the
 * step switches NMI on. tests/test_banked.py runs both and compares. */

#define RD(ad, out) do { uint16_t t_ = (ad); \
        if (t_ < 0x2000u) (out) = ram[t_ & 0x7FFu]; \
        else if (t_ >= 0x6000u) (out) = map[t_ >> 13] ? map[t_ >> 13][t_ & 0x1FFFu] : (uint8_t)(t_ >> 8); \
        else { r->cycles = cyc; (out) = rd(c, t_); cyc = r->cycles; next = (uint64_t)(c->blanks + 1u) * FRAME_CYCLES; } } while (0)
#define WR(ad, val) do { uint16_t t_ = (ad); uint8_t v_ = (val); \
        if (t_ < 0x2000u) ram[t_ & 0x7FFu] = v_; \
        else { r->cycles = cyc; wr(c, t_, v_); cyc = r->cycles; next = (uint64_t)(c->blanks + 1u) * FRAME_CYCLES; \
               if (t_ >= 0x8000u) pages(rom, s, map); \
               if (c->enabled) hand = 1; } } while (0)
#define NZ(val) (ng = zr = (val))
#define OP1 code[(uint16_t)(pc + 1u) & 0x1FFFu]
#define OP2 code[(uint16_t)(pc + 2u) & 0x1FFFu]
#define ZPW(z) ((uint16_t)(ram[(uint8_t)(z)] | ram[(uint8_t)((z) + 1u)] << 8))
#define E_IMM (uint16_t)(pc + 1u)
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
#define BRANCH(o, cond) case o: { uint16_t n_ = (uint16_t)(pc + 2u); \
        if (cond) { uint16_t to_ = (uint16_t)(n_ + (int8_t)OP1); cyc += 1u + (((to_ ^ n_) & 0xFF00u) != 0); pc = to_; } else pc = n_; break; }
#define PUSH(v) do { ram[0x100u | sp] = (v); sp--; if (sp < low) low = sp; } while (0)
#define PULL (sp++, ram[0x100u | sp])
#define FLAGS (uint8_t)((ng & 0x80u) | (uint8_t)(vf << 6) | U | (pid & (D | I)) | (zr ? 0 : Z) | cf)
#define SETFLAGS(v) do { uint8_t f_ = (v); ng = f_; zr = (uint8_t)!(f_ & Z); vf = (f_ >> 6) & 1u; cf = f_ & 1u; pid = f_; } while (0)

static void pages(const BkRom *rom, const BkState *s, const uint8_t *map[8]) {
    map[3] = wram_on(rom, s) ? s->wram : 0;
    for (uint32_t i = 4; i < 8; i++) map[i] = rom->prg + prg_offset(rom, s, (uint16_t)(i << 13));
}

/* Runs until the RTI that ends the step (returns 1), an error, or a place where one() has to go on (0). */
static int fast(Ctx *c, BkError *err) {
    const BkRom *rom = c->rom;
    BkState *s = c->s;
    BkRun *r = c->r;
    uint8_t *ram = s->ram;
    const uint8_t *map[8] = {0};
    uint8_t a = s->a, x = s->x, y = s->y, sp = s->s, low = r->min_s, m, op, ng, zr, vf, cf, pid;
    uint16_t pc = s->pc, ad = 0;
    uint64_t cyc = r->cycles, next = (uint64_t)(c->blanks + 1u) * FRAME_CYCLES, n = r->instrs, max = r->max_instrs;
    int hand = 0, done = 0;
    pages(rom, s, map);
    SETFLAGS(s->p);
    while (!hand) {
        const uint8_t *code = pc >= 0x6000u ? map[pc >> 13] : 0;
        if (!code || (pc & 0x1FFFu) > 0x1FFCu) break; /* RAM, open bus or the end of a page: the other loop */
        op = code[pc & 0x1FFFu];
        if (MODE[op] == BAD || op == 0x00) break;
        n++;
        cyc += CYC[op];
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
            case 0x9A: sp = x; if (sp < low) low = sp; pc++; break;
            case 0xE8: x++; NZ(x); pc++; break;
            case 0xC8: y++; NZ(y); pc++; break;
            case 0xCA: x--; NZ(x); pc++; break;
            case 0x88: y--; NZ(y); pc++; break;
            case 0x18: cf = 0; pc++; break;
            case 0x38: cf = 1; pc++; break;
            case 0x58: pid &= (uint8_t)~I; pc++; break;
            case 0x78: pid |= I; pc++; break;
            case 0xB8: vf = 0; pc++; break;
            case 0xD8: pid &= (uint8_t)~D; pc++; break;
            case 0xF8: pid |= D; pc++; break;
            case 0xEA: pc++; break;
            case 0x48: PUSH(a); pc++; break;
            case 0x08: PUSH(FLAGS | B | U); pc++; break;
            case 0x68: a = PULL; NZ(a); pc++; break;
            case 0x28: { uint8_t f = PULL; SETFLAGS(f); pc++; break; }
            BRANCH(0x10, !(ng & 0x80u)) BRANCH(0x30, ng & 0x80u) BRANCH(0x50, !vf) BRANCH(0x70, vf)
            BRANCH(0x90, !cf) BRANCH(0xB0, cf) BRANCH(0xD0, zr) BRANCH(0xF0, !zr)
            case 0x4C: pc = ABS16; break;
            case 0x6C: { uint8_t lo, hi; ad = ABS16; RD(ad, lo); RD((uint16_t)((ad & 0xFF00u) | ((ad + 1u) & 0xFFu)), hi); pc = (uint16_t)(lo | hi << 8); break; }
            case 0x20: { uint16_t ret = (uint16_t)(pc + 2u); ad = ABS16; PUSH(ret >> 8); PUSH((uint8_t)ret); pc = ad; break; }
            case 0x60: { uint8_t lo = PULL; uint8_t hi = PULL; pc = (uint16_t)((lo | hi << 8) + 1u); break; }
            case 0x40: { uint8_t f = PULL; SETFLAGS(f); uint8_t lo = PULL; uint8_t hi = PULL; pc = (uint16_t)(lo | hi << 8); if (sp == s->idle_s) hand = done = 1; break; }
        }
        if (cyc >= next && !done) { r->cycles = cyc; picture(c); next = (uint64_t)(c->blanks + 1u) * FRAME_CYCLES; }
        if (n > max) { *err = BK_STEP_LIMIT; r->err_pc = pc; break; }
    }
    s->a = a; s->x = x; s->y = y; s->s = sp; s->pc = pc; s->p = FLAGS;
    r->cycles = cyc; r->instrs = n; r->min_s = low;
    return done;
}
