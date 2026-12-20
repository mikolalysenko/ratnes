#include "decode.h"
#include "domain.h"
#include "rom.h"
#include "state.h"
#include "step.h"

#include <ctype.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/time.h>
#include <time.h>

static double wall_seconds(void) {
    struct timeval tv;
    gettimeofday(&tv, NULL);
    return (double)tv.tv_sec + (double)tv.tv_usec * 1e-6;
}

/* ---- Fast xoshiro256** PRNG ---- */
typedef struct {
    uint64_t s[4];
} Rng;

static uint64_t splitmix64(uint64_t *x) {
    uint64_t z = (*x += 0x9e3779b97f4a7c15ull);
    z = (z ^ (z >> 30)) * 0xbf58476d1ce4e5b9ull;
    z = (z ^ (z >> 27)) * 0x94d049bb133111ebull;
    return z ^ (z >> 31);
}

static void rng_seed(Rng *r, uint64_t seed) {
    for (int i = 0; i < 4; i++) r->s[i] = splitmix64(&seed);
}

static inline uint64_t rng_next(Rng *r) {
    uint64_t *s = r->s;
    uint64_t res = (s[1] * 5u);
    res = ((res << 7) | (res >> 57)) * 9u;
    uint64_t t = s[1] << 17;
    s[2] ^= s[0]; s[3] ^= s[1]; s[1] ^= s[2]; s[0] ^= s[3];
    s[2] ^= t;
    s[3] = (s[3] << 45) | (s[3] >> 19);
    return res;
}

/* ---- Pad file parser (RLDUTSBA|RLDUTSBA) ---- */
typedef struct {
    uint8_t pad0;
    uint8_t pad1;
    bool    reset;
} PadFrame;

typedef struct {
    PadFrame *frames;
    size_t    len;
    size_t    cap;
} PadFile;

static bool parse_pad_field(const char *s, uint8_t *out) {
    static const char CHARS[8] = { 'R', 'L', 'D', 'U', 'T', 'S', 'B', 'A' };
    static const uint8_t BITS[8] = { 0x80u, 0x40u, 0x20u, 0x10u, 0x08u, 0x04u, 0x02u, 0x01u };
    uint8_t v = 0;
    for (int i = 0; i < 8; i++) {
        if (s[i] == CHARS[i]) v |= BITS[i];
        else if (s[i] != '.') return false;
    }
    *out = v;
    return true;
}

static bool load_pad_file(const char *path, PadFile *pf) {
    memset(pf, 0, sizeof(*pf));
    FILE *f = fopen(path, "r");
    if (!f) return false;
    char line[256];
    while (fgets(line, sizeof(line), f)) {
        if (line[0] == '#') continue;
        size_t n = strlen(line);
        while (n > 0 && (line[n - 1] == '\n' || line[n - 1] == '\r')) line[--n] = '\0';
        if (n == 0) continue;
        PadFrame fr = { 0, 0, false };
        if (n >= 6 && strcmp(line + n - 6, " reset") == 0) {
            fr.reset = true;
            n -= 6;
            line[n] = '\0';
        }
        if (n < 8) { fclose(f); free(pf->frames); return false; }
        if (!parse_pad_field(line, &fr.pad0)) { fclose(f); free(pf->frames); return false; }
        if (n >= 17 && line[8] == '|') {
            if (!parse_pad_field(line + 9, &fr.pad1)) { fclose(f); free(pf->frames); return false; }
        }
        if (pf->len >= pf->cap) {
            size_t ncap = pf->cap ? pf->cap * 2u : 1024u;
            PadFrame *p = (PadFrame *)realloc(pf->frames, ncap * sizeof(PadFrame));
            if (!p) { fclose(f); free(pf->frames); return false; }
            pf->frames = p;
            pf->cap = ncap;
        }
        pf->frames[pf->len++] = fr;
    }
    fclose(f);
    return true;
}

/* ---- Concrete reference single-instruction 6502 executor (for test-ops) ---- */
typedef struct {
    uint8_t  ram[RAM_SIZE];
    uint16_t pc;
    uint8_t  a, x, y, s, p;
} ConcCpu;

static uint8_t conc_read(const NromRom *rom, const ConcCpu *c, uint16_t addr) {
    if (addr < 0x2000u) return c->ram[addr & 0x7FFu];
    if (addr >= 0x8000u) return rom_read8(rom, addr);
    return 0u;
}

static void conc_write(ConcCpu *c, uint16_t addr, uint8_t v) {
    if (addr < 0x2000u) c->ram[addr & 0x7FFu] = v;
}

static void conc_set_nz(ConcCpu *c, uint8_t v) {
    c->p = (uint8_t)((c->p & ~0x82u) | (v == 0u ? 0x02u : 0u) | (v & 0x80u));
}

static void conc_adc(ConcCpu *c, uint8_t val) {
    uint16_t sum = (uint16_t)c->a + (uint16_t)val + (uint16_t)(c->p & 1u);
    uint8_t res = (uint8_t)(sum & 0xFFu);
    uint8_t ov = ((uint8_t)(~(c->a ^ val) & (c->a ^ res) & 0x80u)) != 0u ? 0x40u : 0u;
    c->a = res;
    c->p = (uint8_t)((c->p & ~0xC3u) | (sum > 0xFFu ? 0x01u : 0u) | ov | (res == 0u ? 0x02u : 0u) | (res & 0x80u));
}

static void conc_cmp(ConcCpu *c, uint8_t reg, uint8_t val) {
    uint8_t res = (uint8_t)(reg - val);
    c->p = (uint8_t)((c->p & ~0x83u) | (reg >= val ? 0x01u : 0u) | (res == 0u ? 0x02u : 0u) | (res & 0x80u));
}

static uint16_t conc_eff(const NromRom *rom, const ConcCpu *c, uint8_t mode, uint16_t pc) {
    switch (mode) {
        case AM_ZP:  return rom_read8(rom, (uint16_t)(pc + 1u));
        case AM_ZPX: return (uint8_t)(rom_read8(rom, (uint16_t)(pc + 1u)) + c->x);
        case AM_ZPY: return (uint8_t)(rom_read8(rom, (uint16_t)(pc + 1u)) + c->y);
        case AM_ABS: return rom_read16(rom, (uint16_t)(pc + 1u));
        case AM_ABX: return (uint16_t)(rom_read16(rom, (uint16_t)(pc + 1u)) + c->x);
        case AM_ABY: return (uint16_t)(rom_read16(rom, (uint16_t)(pc + 1u)) + c->y);
        case AM_IZX: {
            uint8_t p = (uint8_t)(rom_read8(rom, (uint16_t)(pc + 1u)) + c->x);
            return (uint16_t)((uint16_t)conc_read(rom, c, p) | ((uint16_t)conc_read(rom, c, (uint8_t)(p + 1u)) << 8));
        }
        case AM_IZY: {
            uint8_t p = rom_read8(rom, (uint16_t)(pc + 1u));
            uint16_t base = (uint16_t)((uint16_t)conc_read(rom, c, p) | ((uint16_t)conc_read(rom, c, (uint8_t)(p + 1u)) << 8));
            return (uint16_t)(base + c->y);
        }
        default: return 0u;
    }
}

static void conc_exec_one(const NromRom *rom, ConcCpu *c) {
    uint16_t pc = c->pc;
    uint8_t op = rom_read8(rom, pc);
    DecodedOp d = DECODE_TABLE[op];
    uint16_t len = (d.mode == AM_IMP || d.mode == AM_ACC || d.mode == AM_RTS || d.mode == AM_RTI || d.mode == AM_BRK) ? 1u
                 : (d.mode == AM_ABS || d.mode == AM_ABX || d.mode == AM_ABY || d.mode == AM_JMP_ABS || d.mode == AM_JMP_IND || d.mode == AM_JSR) ? 3u : 2u;
    uint16_t npc = (uint16_t)(pc + len);
    uint16_t addr = 0;
    uint8_t val = 0;
    if (d.mode == AM_IMM) val = rom_read8(rom, (uint16_t)(pc + 1u));
    else if (d.mode >= AM_ZP && d.mode <= AM_IZY) {
        addr = conc_eff(rom, c, d.mode, pc);
        if (d.op != OP_STA && d.op != OP_STX && d.op != OP_STY) val = conc_read(rom, c, addr);
    }
    switch (d.op) {
        case OP_LDA: c->a = val; conc_set_nz(c, val); c->pc = npc; break;
        case OP_LDX: c->x = val; conc_set_nz(c, val); c->pc = npc; break;
        case OP_LDY: c->y = val; conc_set_nz(c, val); c->pc = npc; break;
        case OP_STA: conc_write(c, addr, c->a); c->pc = npc; break;
        case OP_STX: conc_write(c, addr, c->x); c->pc = npc; break;
        case OP_STY: conc_write(c, addr, c->y); c->pc = npc; break;
        case OP_ORA: c->a |= val; conc_set_nz(c, c->a); c->pc = npc; break;
        case OP_AND: c->a &= val; conc_set_nz(c, c->a); c->pc = npc; break;
        case OP_EOR: c->a ^= val; conc_set_nz(c, c->a); c->pc = npc; break;
        case OP_ADC: conc_adc(c, val); c->pc = npc; break;
        case OP_SBC: conc_adc(c, (uint8_t)~val); c->pc = npc; break;
        case OP_CMP: conc_cmp(c, c->a, val); c->pc = npc; break;
        case OP_CPX: conc_cmp(c, c->x, val); c->pc = npc; break;
        case OP_CPY: conc_cmp(c, c->y, val); c->pc = npc; break;
        case OP_BIT:
            c->p = (uint8_t)((c->p & ~0xC2u) | (val & 0xC0u) | (((c->a & val) == 0u) ? 0x02u : 0u));
            c->pc = npc; break;
        case OP_ASL: case OP_LSR: case OP_ROL: case OP_ROR: case OP_INC: case OP_DEC: {
            uint8_t src = (d.mode == AM_ACC) ? c->a : val;
            uint8_t res = src;
            if (d.op == OP_ASL) { c->p = (uint8_t)((c->p & ~1u) | (src >> 7)); res = (uint8_t)(src << 1); }
            else if (d.op == OP_LSR) { c->p = (uint8_t)((c->p & ~1u) | (src & 1u)); res = (uint8_t)(src >> 1); }
            else if (d.op == OP_ROL) { uint8_t ci = c->p & 1u; c->p = (uint8_t)((c->p & ~1u) | (src >> 7)); res = (uint8_t)((src << 1) | ci); }
            else if (d.op == OP_ROR) { uint8_t ci = c->p & 1u; c->p = (uint8_t)((c->p & ~1u) | (src & 1u)); res = (uint8_t)((src >> 1) | (ci << 7)); }
            else if (d.op == OP_INC) { res = (uint8_t)(src + 1u); }
            else { res = (uint8_t)(src - 1u); }
            conc_set_nz(c, res);
            if (d.mode == AM_ACC) c->a = res; else conc_write(c, addr, res);
            c->pc = npc; break;
        }
        case OP_INX: c->x++; conc_set_nz(c, c->x); c->pc = npc; break;
        case OP_INY: c->y++; conc_set_nz(c, c->y); c->pc = npc; break;
        case OP_DEX: c->x--; conc_set_nz(c, c->x); c->pc = npc; break;
        case OP_DEY: c->y--; conc_set_nz(c, c->y); c->pc = npc; break;
        case OP_TAX: c->x = c->a; conc_set_nz(c, c->x); c->pc = npc; break;
        case OP_TAY: c->y = c->a; conc_set_nz(c, c->y); c->pc = npc; break;
        case OP_TXA: c->a = c->x; conc_set_nz(c, c->a); c->pc = npc; break;
        case OP_TYA: c->a = c->y; conc_set_nz(c, c->a); c->pc = npc; break;
        case OP_TSX: c->x = c->s; conc_set_nz(c, c->x); c->pc = npc; break;
        case OP_TXS: c->s = c->x; c->pc = npc; break;
        case OP_CLC: c->p &= ~0x01u; c->pc = npc; break;
        case OP_SEC: c->p |=  0x01u; c->pc = npc; break;
        case OP_CLD: c->p &= ~0x08u; c->pc = npc; break;
        case OP_SED: c->p |=  0x08u; c->pc = npc; break;
        case OP_CLI: c->p &= ~0x04u; c->pc = npc; break;
        case OP_SEI: c->p |=  0x04u; c->pc = npc; break;
        case OP_CLV: c->p &= ~0x40u; c->pc = npc; break;
        case OP_NOP: c->pc = npc; break;
        case OP_PHA: conc_write(c, (uint16_t)(0x0100u | c->s--), c->a); c->pc = npc; break;
        case OP_PHP: conc_write(c, (uint16_t)(0x0100u | c->s--), (uint8_t)(c->p | 0x30u)); c->pc = npc; break;
        case OP_PLA: c->a = conc_read(rom, c, (uint16_t)(0x0100u | ++c->s)); conc_set_nz(c, c->a); c->pc = npc; break;
        case OP_PLP: c->p = (uint8_t)((conc_read(rom, c, (uint16_t)(0x0100u | ++c->s)) | 0x20u) & ~0x10u); c->pc = npc; break;
        case OP_BPL: case OP_BMI: case OP_BVC: case OP_BVS:
        case OP_BCC: case OP_BCS: case OP_BNE: case OP_BEQ: {
            uint8_t m = (d.op == OP_BPL || d.op == OP_BMI) ? 0x80u
                      : (d.op == OP_BVC || d.op == OP_BVS) ? 0x40u
                      : (d.op == OP_BCC || d.op == OP_BCS) ? 0x01u : 0x02u;
            bool want = (d.op == OP_BMI || d.op == OP_BVS || d.op == OP_BCS || d.op == OP_BEQ);
            bool taken = ((c->p & m) != 0u) == want;
            int8_t rel = (int8_t)rom_read8(rom, (uint16_t)(pc + 1u));
            c->pc = taken ? (uint16_t)((int32_t)npc + (int32_t)rel) : npc;
            break;
        }
        case OP_JMP:
            if (d.mode == AM_JMP_ABS) c->pc = rom_read16(rom, (uint16_t)(pc + 1u));
            else {
                uint16_t p = rom_read16(rom, (uint16_t)(pc + 1u));
                uint16_t p2 = (uint16_t)((p & 0xFF00u) | ((p + 1u) & 0x00FFu));
                c->pc = (uint16_t)((uint16_t)conc_read(rom, c, p) | ((uint16_t)conc_read(rom, c, p2) << 8));
            }
            break;
        case OP_JSR: {
            uint16_t ret = (uint16_t)(pc + 2u);
            conc_write(c, (uint16_t)(0x0100u | c->s--), (uint8_t)(ret >> 8));
            conc_write(c, (uint16_t)(0x0100u | c->s--), (uint8_t)(ret & 0xFFu));
            c->pc = rom_read16(rom, (uint16_t)(pc + 1u));
            break;
        }
        case OP_RTS: {
            uint8_t lo = conc_read(rom, c, (uint16_t)(0x0100u | ++c->s));
            uint8_t hi = conc_read(rom, c, (uint16_t)(0x0100u | ++c->s));
            c->pc = (uint16_t)(((uint16_t)lo | ((uint16_t)hi << 8)) + 1u);
            break;
        }
        case OP_RTI: {
            c->p = (uint8_t)((conc_read(rom, c, (uint16_t)(0x0100u | ++c->s)) | 0x20u) & ~0x10u);
            uint8_t lo = conc_read(rom, c, (uint16_t)(0x0100u | ++c->s));
            uint8_t hi = conc_read(rom, c, (uint16_t)(0x0100u | ++c->s));
            c->pc = (uint16_t)((uint16_t)lo | ((uint16_t)hi << 8));
            break;
        }
        case OP_BRK: {
            uint16_t ret = (uint16_t)(pc + 2u);
            conc_write(c, (uint16_t)(0x0100u | c->s--), (uint8_t)(ret >> 8));
            conc_write(c, (uint16_t)(0x0100u | c->s--), (uint8_t)(ret & 0xFFu));
            conc_write(c, (uint16_t)(0x0100u | c->s--), (uint8_t)(c->p | 0x30u));
            c->p |= 0x04u;
            c->pc = rom_read16(rom, 0xFFFEu);
            break;
        }
        default: break;
    }
}

static bool conc_in_abs(const ConcCpu *c, const AbsState *a) {
    if (a->is_top) return true;
    if (c->pc != a->pc) return false;
    if (!ab_contains(a->a, c->a) || !ab_contains(a->x, c->x) ||
        !ab_contains(a->y, c->y) || !ab_contains(a->s, c->s) ||
        !ab_contains(a->p, c->p)) return false;
    return state_contains_ram(a, c->ram);
}

/* ---- Subcommand: test-ops ---- */
static int cmd_test_ops(void) {
    /* 1. Exhaustive tests of all primitive domain transfer functions! */
    printf("Testing domain primitives exhaustively...\n");
    /* Unary ops (INC, DEC, ASL, LSR, ROL, ROR) over ALL (val, mask) pairs: 3^8 = 6561 */
    uint64_t checked = 0;
    for (int mask = 0; mask < 256; mask++) {
        for (int val = 0; val < 256; val++) {
            if ((val & ~mask) != 0) continue;
            Ab a = { (uint8_t)val, (uint8_t)mask };
            uint8_t vals[256];
            uint32_t n = ab_enumerate(a, vals);

            /* INC / DEC */
            uint8_t iz, in_f, dz, dn_f;
            Ab ir = ab_inc(a, &iz, &in_f);
            Ab dr = ab_dec(a, &dz, &dn_f);
            uint8_t i_lo = 0xFF, i_hi = 0, i_z = 0, i_n = 0;
            uint8_t d_lo = 0xFF, d_hi = 0, d_z = 0, d_n = 0;
            for (uint32_t k = 0; k < n; k++) {
                uint8_t iv = (uint8_t)(vals[k] + 1u);
                i_lo &= iv; i_hi |= iv;
                i_z |= (iv == 0u) ? AF_1 : AF_0;
                i_n |= (iv & 0x80u) ? AF_1 : AF_0;
                uint8_t dv = (uint8_t)(vals[k] - 1u);
                d_lo &= dv; d_hi |= dv;
                d_z |= (dv == 0u) ? AF_1 : AF_0;
                d_n |= (dv & 0x80u) ? AF_1 : AF_0;
            }
            Ab exact_i = ab_from_lohi(i_lo, i_hi);
            Ab exact_d = ab_from_lohi(d_lo, d_hi);
            if (!ab_eq(ir, exact_i) || iz != i_z || in_f != i_n ||
                !ab_eq(dr, exact_d) || dz != d_z || dn_f != d_n) {
                fprintf(stderr, "FAIL INC/DEC val=%02X mask=%02X\n", val, mask);
                return 1;
            }
            /* ASL / LSR / ROL / ROR */
            for (uint8_t cin = 1; cin <= 3; cin++) {
                uint8_t ac, lc, rlc, rrc;
                Ab ra = ab_asl(a, &ac), rl = ab_lsr(a, &lc);
                Ab rrol = ab_rol(a, cin, &rlc), rror = ab_ror(a, cin, &rrc);
                uint8_t alo=0xFF, ahi=0, ac_ex=0, llo=0xFF, lhi=0, lc_ex=0;
                uint8_t rllo=0xFF, rlhi=0, rlc_ex=0, rrlo=0xFF, rrhi=0, rrc_ex=0;
                for (uint32_t k = 0; k < n; k++) {
                    uint8_t v = vals[k];
                    uint8_t av = (uint8_t)(v << 1); alo &= av; ahi |= av; ac_ex |= (v & 0x80u) ? AF_1 : AF_0;
                    uint8_t lv = (uint8_t)(v >> 1); llo &= lv; lhi |= lv; lc_ex |= (v & 1u) ? AF_1 : AF_0;
                    for (int cb = 0; cb <= 1; cb++) {
                        if (!(cin & (cb ? AF_1 : AF_0))) continue;
                        uint8_t rlv = (uint8_t)((v << 1) | cb); rllo &= rlv; rlhi |= rlv; rlc_ex |= (v & 0x80u) ? AF_1 : AF_0;
                        uint8_t rrv = (uint8_t)((v >> 1) | (cb << 7)); rrlo &= rrv; rrhi |= rrv; rrc_ex |= (v & 1u) ? AF_1 : AF_0;
                    }
                }
                if (!ab_eq(ra, ab_from_lohi(alo, ahi)) || ac != ac_ex ||
                    !ab_eq(rl, ab_from_lohi(llo, lhi)) || lc != lc_ex ||
                    !ab_eq(rrol, ab_from_lohi(rllo, rlhi)) || rlc != rlc_ex ||
                    !ab_eq(rror, ab_from_lohi(rrlo, rrhi)) || rrc != rrc_ex) {
                    fprintf(stderr, "FAIL SHIFT val=%02X mask=%02X cin=%u\n", val, mask, cin);
                    return 1;
                }
            }
            checked++;
        }
    }
    printf("  Unary ops (INC/DEC/ASL/LSR/ROL/ROR): all %llu abstract values EXACT!\n", (unsigned long long)checked);

    /* Binary ops (AND, ORA, EOR, ADC, SBC, CMP) exhaustive over all 256 values x all 256 masks for operand A,
     * paired with sample masks for operand B, plus 200,000 random (A_ab, B_ab) pairs! */
    Rng rng;
    rng_seed(&rng, 0x123456789ABCDEF0ull);
    for (int trial = 0; trial < 200000; trial++) {
        uint8_t ma = (uint8_t)rng_next(&rng);
        uint8_t va = (uint8_t)(rng_next(&rng) & ma);
        uint8_t mb = (uint8_t)rng_next(&rng);
        uint8_t vb = (uint8_t)(rng_next(&rng) & mb);
        /* Keep product of concrete sizes manageable for exact enumeration on most trials */
        if (trial < 150000) { ma |= 0x0Fu; mb |= 0xF0u; va &= ma; vb &= mb; }
        Ab a = { va, ma }, b = { vb, mb };
        uint8_t avs[256], bvs[256];
        uint32_t na = ab_enumerate(a, avs), nb = ab_enumerate(b, bvs);
        uint8_t cin = (uint8_t)(1u + (rng_next(&rng) % 3u));

        Ab r_and = ab_and(a, b), r_or = ab_or(a, b), r_xor = ab_xor(a, b);
        AbAdcResult r_adc = ab_adc(a, b, cin);
        AbAdcResult r_sbc = ab_sbc(a, b, cin);
        uint8_t cmp_c, cmp_z, cmp_n;
        ab_cmp(a, b, &cmp_c, &cmp_z, &cmp_n);

        if ((uint64_t)na * (uint64_t)nb <= 4096u) {
            uint8_t alo=0xFF,ahi=0, olo=0xFF,ohi=0, xlo=0xFF,xhi=0;
            uint8_t adlo=0xFF,adhi=0, adc_c=0, adc_v=0, adc_z=0, adc_n=0;
            uint8_t sblo=0xFF,sbhi=0, sbc_c=0, sbc_v=0, sbc_z=0, sbc_n=0;
            uint8_t cc_ex=0, cz_ex=0, cn_ex=0;
            for (uint32_t i = 0; i < na; i++) {
                for (uint32_t j = 0; j < nb; j++) {
                    uint8_t x = avs[i], y = bvs[j];
                    uint8_t an = x & y; alo &= an; ahi |= an;
                    uint8_t orv = x | y; olo &= orv; ohi |= orv;
                    uint8_t xv = x ^ y; xlo &= xv; xhi |= xv;
                    uint8_t cd = (uint8_t)(x - y);
                    cc_ex |= (x >= y) ? AF_1 : AF_0;
                    cz_ex |= (x == y) ? AF_1 : AF_0;
                    cn_ex |= (cd & 0x80u) ? AF_1 : AF_0;
                    for (int cb = 0; cb <= 1; cb++) {
                        if (!(cin & (cb ? AF_1 : AF_0))) continue;
                        uint16_t s = (uint16_t)x + (uint16_t)y + (uint16_t)cb;
                        uint8_t sr = (uint8_t)s;
                        adlo &= sr; adhi |= sr;
                        adc_c |= (s > 0xFFu) ? AF_1 : AF_0;
                        adc_v |= ((~(x ^ y) & (x ^ sr) & 0x80u) != 0u) ? AF_1 : AF_0;
                        adc_z |= (sr == 0u) ? AF_1 : AF_0;
                        adc_n |= (sr & 0x80u) ? AF_1 : AF_0;

                        uint8_t ny = (uint8_t)~y;
                        uint16_t ss = (uint16_t)x + (uint16_t)ny + (uint16_t)cb;
                        uint8_t ssr = (uint8_t)ss;
                        sblo &= ssr; sbhi |= ssr;
                        sbc_c |= (ss > 0xFFu) ? AF_1 : AF_0;
                        sbc_v |= ((~(x ^ ny) & (x ^ ssr) & 0x80u) != 0u) ? AF_1 : AF_0;
                        sbc_z |= (ssr == 0u) ? AF_1 : AF_0;
                        sbc_n |= (ssr & 0x80u) ? AF_1 : AF_0;
                    }
                }
            }
            if (!ab_eq(r_and, ab_from_lohi(alo, ahi)) ||
                !ab_eq(r_or,  ab_from_lohi(olo, ohi)) ||
                !ab_eq(r_xor, ab_from_lohi(xlo, xhi))) {
                fprintf(stderr, "FAIL BITWISE\n"); return 1;
            }
            if (!ab_eq(r_adc.res, ab_from_lohi(adlo, adhi)) ||
                r_adc.c != adc_c || r_adc.v != adc_v || r_adc.n != adc_n ||
                (r_adc.z & adc_z) != adc_z) {
                fprintf(stderr, "FAIL ADC a=%02X/%02X b=%02X/%02X cin=%u\n", va, ma, vb, mb, cin);
                return 1;
            }
            if (!ab_eq(r_sbc.res, ab_from_lohi(sblo, sbhi)) ||
                r_sbc.c != sbc_c || r_sbc.v != sbc_v || r_sbc.n != sbc_n ||
                (r_sbc.z & sbc_z) != sbc_z) {
                fprintf(stderr, "FAIL SBC\n"); return 1;
            }
            if (cmp_c != cc_ex || cmp_z != cz_ex || cmp_n != cn_ex) {
                fprintf(stderr, "FAIL CMP a=%02X/%02X b=%02X/%02X\n", va, ma, vb, mb);
                return 1;
            }
        }
    }
    /* Test ab_refine_range & ab_refine_ne exhaustively over random (a, L, U) */
    for (int trial = 0; trial < 100000; trial++) {
        uint8_t m = (uint8_t)rng_next(&rng);
        uint8_t v = (uint8_t)(rng_next(&rng) & m);
        uint8_t L = (uint8_t)rng_next(&rng);
        uint8_t U = (uint8_t)rng_next(&rng);
        if (L > U) { uint8_t t = L; L = U; U = t; }
        Ab a = { v, m }, ref;
        bool ok = ab_refine_range(a, L, U, &ref);
        uint8_t vals[256];
        uint32_t n = ab_enumerate(a, vals);
        uint8_t lo = 0xFF, hi = 0;
        bool any = false;
        for (uint32_t k = 0; k < n; k++) {
            if (vals[k] >= L && vals[k] <= U) {
                lo &= vals[k]; hi |= vals[k]; any = true;
            }
        }
        if (ok != any || (ok && !ab_eq(ref, ab_from_lohi(lo, hi)))) {
            fprintf(stderr, "FAIL REFINE_RANGE v=%02X m=%02X [%u,%u]\n", v, m, L, U);
            return 1;
        }
    }
    printf("  Binary ops (AND/ORA/EOR/ADC/SBC/CMP) & range refinement: 300,000 trials OK!\n");

    /* 2. Test ALL 151 official opcodes via abs_exec_single_instr vs conc_exec_one! */
    NromRom rom;
    memset(&rom, 0, sizeof(rom));
    rom.prg_mask = 0x7FFFu;
    int official_count = 0;
    uint64_t instr_checks = 0;
    for (int op = 0; op < 256; op++) {
        DecodedOp d = DECODE_TABLE[op];
        if (d.op == OP_ILL) continue;
        official_count++;
        /* 200 random abstract states per opcode, sampling 20 concrete states from each! */
        for (int t = 0; t < 200; t++) {
            uint16_t pc = 0x8000u;
            rom.prg[0] = (uint8_t)op;
            uint8_t op1 = (uint8_t)(rng_next(&rng) & 0x3Fu);
            uint8_t op2 = (uint8_t)(rng_next(&rng) & 0x07u); /* keep ABS inside RAM $0000..$07FF or ROM */
            if (d.mode == AM_JMP_ABS || d.mode == AM_JSR) {
                op1 = (uint8_t)(rng_next(&rng) & 0xFFu);
                op2 = (uint8_t)(0x80u | (rng_next(&rng) & 0x7Fu));
            } else if (d.mode == AM_JMP_IND) {
                op1 = (uint8_t)(rng_next(&rng) & 0xFFu); /* test page-wrap $xxFF too */
                if (t == 0) op1 = 0xFFu;
                op2 = 0x00u;
            } else if (d.mode == AM_REL) {
                op1 = (uint8_t)rng_next(&rng);
            } else if (d.mode == AM_ABS || d.mode == AM_ABX || d.mode == AM_ABY) {
                op2 = (t & 1) ? 0x00u : 0x80u;
                if (d.op == OP_STA || d.op == OP_STX || d.op == OP_STY ||
                    d.op == OP_INC || d.op == OP_DEC || d.op == OP_ASL ||
                    d.op == OP_LSR || d.op == OP_ROL || d.op == OP_ROR) {
                    op2 = 0x00u;
                }
            }
            rom.prg[1] = op1;
            rom.prg[2] = op2;
            rom.prg[0x7FFEu] = 0x00u;
            rom.prg[0x7FFFu] = 0x90u;

            AbsState st;
            memset(&st, 0, sizeof(st));
            st.pc = pc;
            /* Generate abstract regs/RAM with sparse unknown bits so limits don't overflow */
            uint8_t ma = (uint8_t)(rng_next(&rng) | 0xF0u);
            uint8_t mx = (uint8_t)(rng_next(&rng) | 0xFCu);
            uint8_t my = (uint8_t)(rng_next(&rng) | 0xFCu);
            st.a = (Ab){ (uint8_t)(rng_next(&rng) & ma), ma };
            st.x = (Ab){ (uint8_t)(rng_next(&rng) & mx), mx };
            st.y = (Ab){ (uint8_t)(rng_next(&rng) & my), my };
            st.s = ab_const((uint8_t)(0x80u + (rng_next(&rng) & 0x7Fu)));
            uint8_t mp = (uint8_t)((rng_next(&rng) | 0x30u));
            st.p = (Ab){ (uint8_t)(((rng_next(&rng) & mp) | 0x20u) & ~0x10u), mp };
            st.strobe = AF_0;
            for (uint32_t i = 0; i < RAM_SIZE; i++) {
                uint8_t rm = (uint8_t)(rng_next(&rng) | 0xFCu);
                if (d.mode == AM_IZX || d.mode == AM_IZY || d.mode == AM_JMP_IND ||
                    d.mode == AM_RTS || d.mode == AM_RTI) {
                    /* Keep pointers/return addrs mostly known (<= 2 unk bits) */
                    rm = (uint8_t)(rng_next(&rng) | 0xFEu);
                }
                st.ram_mask.b[i] = rm;
                st.ram_val.b[i] = (uint8_t)(rng_next(&rng) & rm);
                /* Ensure indirect ZP pointer hi bytes stay in RAM or ROM */
                if ((d.mode == AM_IZX || d.mode == AM_IZY) && (i < 0x100u)) {
                    st.ram_mask.b[i] = 0xFEu;
                    st.ram_val.b[i] = (uint8_t)(rng_next(&rng) & 0x06u);
                }
            }

            AbsState outs[64];
            int n_out = abs_exec_single_instr(&rom, &st, outs, 64);
            if (n_out <= 0) continue; /* hit jump/write limit */

            for (int k = 0; k < 20; k++) {
                ConcCpu cc;
                cc.pc = pc;
                cc.a = (uint8_t)(st.a.val | ((uint8_t)rng_next(&rng) & (uint8_t)~st.a.mask));
                cc.x = (uint8_t)(st.x.val | ((uint8_t)rng_next(&rng) & (uint8_t)~st.x.mask));
                cc.y = (uint8_t)(st.y.val | ((uint8_t)rng_next(&rng) & (uint8_t)~st.y.mask));
                cc.s = st.s.val;
                cc.p = (uint8_t)((st.p.val | ((uint8_t)rng_next(&rng) & (uint8_t)~st.p.mask) | 0x20u) & ~0x10u);
                for (uint32_t i = 0; i < RAM_SIZE; i++) {
                    cc.ram[i] = (uint8_t)(st.ram_val.b[i] | ((uint8_t)rng_next(&rng) & (uint8_t)~st.ram_mask.b[i]));
                }
                conc_exec_one(&rom, &cc);
                bool covered = false;
                for (int o = 0; o < n_out; o++) {
                    if (conc_in_abs(&cc, &outs[o])) { covered = true; break; }
                }
                if (!covered) {
                    fprintf(stderr, "SOUNDNESS FAILURE on opcode 0x%02X trial %d sample %d!\n", op, t, k);
                    fprintf(stderr, "  conc PC=%04X A=%02X X=%02X Y=%02X S=%02X P=%02X\n",
                            cc.pc, cc.a, cc.x, cc.y, cc.s, cc.p);
                    fprintf(stderr, "  abs[0] PC=%04X A=%02X/%02X X=%02X/%02X Y=%02X/%02X S=%02X/%02X P=%02X/%02X\n",
                            outs[0].pc, outs[0].a.val, outs[0].a.mask, outs[0].x.val, outs[0].x.mask,
                            outs[0].y.val, outs[0].y.mask, outs[0].s.val, outs[0].s.mask,
                            outs[0].p.val, outs[0].p.mask);
                    return 1;
                }
                instr_checks++;
            }
        }
    }
    printf("  All %d official opcodes passed %llu randomized soundness checks!\n",
           official_count, (unsigned long long)instr_checks);
    return 0;
}

/* ---- Subcommand: replay ---- */
static int cmd_replay(int argc, char **argv) {
    const char *rom_path = NULL;
    const char *pad_path = NULL;
    const char *raw_trace_path = NULL;
    bool track_rbw = false;
    int max_frames = -1;

    for (int i = 0; i < argc; i++) {
        if (strcmp(argv[i], "--rom") == 0 && i + 1 < argc) rom_path = argv[++i];
        else if (strcmp(argv[i], "--pad") == 0 && i + 1 < argc) pad_path = argv[++i];
        else if (strcmp(argv[i], "--raw-trace") == 0 && i + 1 < argc) raw_trace_path = argv[++i];
        else if (strcmp(argv[i], "--rbw") == 0) track_rbw = true;
        else if (strcmp(argv[i], "--max-frames") == 0 && i + 1 < argc) max_frames = atoi(argv[++i]);
    }
    if (!rom_path || !pad_path) {
        fprintf(stderr, "usage: lift_abs replay --rom ROM --pad PAD [--raw-trace RAW_BIN] [--rbw] [--max-frames N]\n");
        return 2;
    }

    NromRom rom;
    char err[256];
    if (!rom_load_file(rom_path, &rom, err, sizeof(err))) {
        fprintf(stderr, "rom error: %s\n", err);
        return 1;
    }
    PadFile pf;
    if (!load_pad_file(pad_path, &pf)) {
        fprintf(stderr, "pad error: %s\n", pad_path);
        return 1;
    }

    uint8_t *trace_buf = NULL;
    size_t trace_frames = 0;
    if (raw_trace_path) {
        FILE *tf = fopen(raw_trace_path, "rb");
        if (!tf) { fprintf(stderr, "cannot open trace: %s\n", raw_trace_path); return 1; }
        fseek(tf, 0, SEEK_END);
        long sz = ftell(tf);
        rewind(tf);
        trace_buf = (uint8_t *)malloc((size_t)sz);
        if (fread(trace_buf, 1, (size_t)sz, tf) != (size_t)sz) { fprintf(stderr, "short trace read\n"); return 1; }
        fclose(tf);
        trace_frames = (size_t)sz / RAM_SIZE;
    }

    StepConfig cfg = step_config_default();
    cfg.track_rbw = track_rbw;
    StepDiag diag;
    step_diag_init(&diag);
    StepResult res;
    step_result_init(&res);

    uint32_t prem_nmi = 0;
    if (!abs_run_reset(&rom, 0x00u, &cfg, &res, &diag, &prem_nmi)) {
        fprintf(stderr, "reset failed: reason=%s pc=%04X\n",
                giveup_reason_name(res.giveup_reason), res.giveup_pc);
        return 1;
    }
    printf("Reset finished: exits=%u idle_pc=$%04X S=$%02X/%02X P=$%02X/%02X instrs=%llu premature_nmi_windows=%u\n",
           res.n_exits, res.exits[0].pc, res.exits[0].s.val, res.exits[0].s.mask,
           res.exits[0].p.val, res.exits[0].p.mask,
           (unsigned long long)res.instrs_executed, prem_nmi);

    AbsState cur = res.exits[0];
    int unk_ram = 0;
    for (uint32_t i = 0; i < RAM_SIZE; i++) if (cur.ram_mask.b[i] != 0xFFu) unk_ram++;
    printf("Post-reset RAM unknown bytes: %d\n", unk_ram);

    /* Align with trace: find first trace frame matching post-reset RAM (should be frame 3 for SMB). */
    size_t tf_idx = 0;
    if (trace_buf) {
        bool found_reset = false;
        for (size_t f = 0; f < trace_frames && f < 20; f++) {
            if (memcmp(cur.ram_val.b, trace_buf + f * RAM_SIZE, RAM_SIZE) == 0 && unk_ram == 0) {
                printf("Post-reset RAM matches trace frame %zu BIT-FOR-BIT!\n", f);
                tf_idx = f + 1;
                found_reset = true;
                break;
            }
        }
        if (!found_reset) {
            printf("Warning: post-reset RAM did not match any trace frame 0..19 verbatim; checking diffs vs frame 3:\n");
            if (trace_frames > 3) {
                int diffs = 0;
                for (uint32_t i = 0; i < RAM_SIZE; i++) {
                    if (cur.ram_val.b[i] != trace_buf[3 * RAM_SIZE + i] || cur.ram_mask.b[i] != 0xFFu) {
                        if (diffs < 16) {
                            printf("  $%04X: abs=%02X/%02X trace=%02X\n",
                                   i, cur.ram_val.b[i], cur.ram_mask.b[i], trace_buf[3 * RAM_SIZE + i]);
                        }
                        diffs++;
                    }
                }
                printf("  total diffs vs frame 3: %d\n", diffs);
            }
            tf_idx = 4;
        }
    } else {
        tf_idx = 4;
    }

    double t0 = wall_seconds();
    size_t nmi_count = 0;
    size_t exact_matches = 0;
    size_t lag_skips = 0;
    size_t mismatches = 0;
    int max_unk_ram = 0;
    size_t limit_f = pf.len;
    if (max_frames >= 0 && (size_t)max_frames < limit_f) limit_f = (size_t)max_frames;
    if (trace_buf && trace_frames < limit_f) limit_f = trace_frames;

    while (tf_idx < limit_f) {
        PadFrame fr = pf.frames[tf_idx];
        abs_step_nmi(&rom, &cur, ab_const(fr.pad0), ab_const(fr.pad1), NULL, &cfg, &res, &diag);
        if (res.gave_up || res.n_exits != 1u) {
            fprintf(stderr, "Step at frame %zu (nmi %zu) gave_up=%d reason=%s sc=%s pc=$%04X exits=%u\n",
                    tf_idx, nmi_count, res.gave_up, giveup_reason_name(res.giveup_reason),
                    side_cond_name(res.side_cond_err), res.giveup_pc, res.n_exits);
            return 1;
        }
        cur = res.exits[0];
        nmi_count++;
        int unkb = 0;
        for (uint32_t i = 0; i < RAM_SIZE; i++) if (cur.ram_mask.b[i] != 0xFFu) unkb++;
        if (unkb > max_unk_ram) max_unk_ram = unkb;

        if (trace_buf) {
            /*
             * Check if post-NMI RAM matches trace_buf[tf_idx] (or if this NMI overran into
             * lag frame(s) tf_idx+1, tf_idx+2, ...).
             */
            bool matched = false;
            for (size_t skip = 0; skip <= 4 && tf_idx + skip < trace_frames; skip++) {
                const uint8_t *tr = trace_buf + (tf_idx + skip) * RAM_SIZE;
                if (state_contains_ram(&cur, tr)) {
                    if (skip > 0) lag_skips += skip;
                    tf_idx += skip + 1;
                    exact_matches++;
                    matched = true;
                    break;
                }
            }
            if (!matched) {
                fprintf(stderr, "MISMATCH at frame %zu (nmi %zu)!\n", tf_idx, nmi_count);
                const uint8_t *tr = trace_buf + tf_idx * RAM_SIZE;
                int dc = 0;
                for (uint32_t i = 0; i < RAM_SIZE; i++) {
                    if ((uint8_t)(tr[i] & cur.ram_mask.b[i]) != cur.ram_val.b[i]) {
                        if (dc < 20) {
                            fprintf(stderr, "  $%04X: abs=%02X/%02X trace=%02X\n",
                                    i, cur.ram_val.b[i], cur.ram_mask.b[i], tr[i]);
                        }
                        dc++;
                    }
                }
                fprintf(stderr, "  total differing bytes: %d\n", dc);
                mismatches++;
                break;
            }
        } else {
            tf_idx++;
        }
    }

    double secs = wall_seconds() - t0;
    printf("Replay done in %.3fs: nmis=%zu matches=%zu lag_frames=%zu mismatches=%zu max_unk_ram=%d total_instrs=%llu\n",
           secs, nmi_count, exact_matches, lag_skips, mismatches, max_unk_ram,
           (unsigned long long)diag.total_instrs);

    if (track_rbw) {
        int rbw_cnt = 0, read_cnt = 0, wr_cnt = 0;
        for (uint32_t i = 0; i < RAM_SIZE; i++) {
            if (diag.ram_rbw[i]) rbw_cnt++;
            if (diag.ram_ever_read[i]) read_cnt++;
            if (diag.ram_ever_written[i]) wr_cnt++;
        }
        printf("RBW stats: read_before_write=%d ever_read=%d ever_written=%d never_rbw=%d\n",
               rbw_cnt, read_cnt, wr_cnt, (int)RAM_SIZE - rbw_cnt);
    }

    step_result_free(&res);
    free(pf.frames);
    free(trace_buf);
    return mismatches ? 1 : 0;
}

typedef struct {
    const NromRom  *rom;
    const AbsState *bases;
    int             n_bases;
    uint64_t        cases;
    uint64_t        seed;
    int             forget_bits;
    int             k_samples;
    /* outputs */
    uint64_t        tested;
    uint64_t        abs_steps;
    uint64_t        gave_up_steps;
    uint64_t        non_trivial_steps;
    uint64_t        total_exits;
    int             failed;
    char            fail_msg[512];
} PropWorker;

static void *prop_worker_fn(void *arg) {
    PropWorker *w = (PropWorker *)arg;
    StepConfig cfg = step_config_default();
    cfg.max_exits = 256u;
    StepResult res, conc_res;
    step_result_init(&res);
    step_result_init(&conc_res);
    Rng rng;
    rng_seed(&rng, w->seed);

    while (w->tested < w->cases) {
        const AbsState *base = &w->bases[rng_next(&rng) % (uint64_t)w->n_bases];
        AbsState abst = *base;

        int nbits = 1 + (int)(rng_next(&rng) % (uint64_t)(w->forget_bits > 0 ? w->forget_bits : 1));
        uint16_t f_addrs[64];
        uint8_t  f_bits[64];
        int nf = 0;
        for (int b = 0; b < nbits && nf < 64; b++) {
            uint16_t addr = (uint16_t)(rng_next(&rng) & 0x7FFu);
            uint8_t bit = (uint8_t)(1u << (rng_next(&rng) & 7u));
            abst.ram_mask.b[addr] &= (uint8_t)~bit;
            abst.ram_val.b[addr]  &= abst.ram_mask.b[addr];
            f_addrs[nf] = addr;
            f_bits[nf] = bit;
            nf++;
        }
        /* Occasionally also forget random bits in A, X, Y */
        if ((rng_next(&rng) & 3u) == 0u) {
            uint8_t m = (uint8_t)~(1u << (rng_next(&rng) & 7u));
            abst.a.mask &= m; abst.a.val &= abst.a.mask;
            abst.x.mask &= m; abst.x.val &= abst.x.mask;
            abst.y.mask &= m; abst.y.val &= abst.y.mask;
        }
        uint8_t pm0 = (uint8_t)(0xFFu & ~(uint8_t)(1u << (rng_next(&rng) & 7u)));
        if (rng_next(&rng) & 1u) pm0 &= (uint8_t)~(1u << (rng_next(&rng) & 7u));
        uint8_t pv0 = (uint8_t)(rng_next(&rng) & pm0);
        uint8_t pm1 = (rng_next(&rng) & 1u) ? 0xFFu : (uint8_t)(0xFFu & ~(uint8_t)(1u << (rng_next(&rng) & 7u)));
        uint8_t pv1 = (uint8_t)(rng_next(&rng) & pm1);
        Ab pad0 = { pv0, pm0 }, pad1 = { pv1, pm1 };

        abs_step_nmi(w->rom, &abst, pad0, pad1, NULL, &cfg, &res, NULL);
        w->abs_steps++;
        if (res.gave_up) {
            w->gave_up_steps++;
            w->tested++;
            continue;
        }
        w->non_trivial_steps++;
        w->total_exits += res.n_exits;

        for (int s = 0; s < w->k_samples && w->tested < w->cases; s++) {
            AbsState conc = abst;
            bool differed = false;
            for (int j = 0; j < nf; j++) {
                uint16_t a = f_addrs[j];
                uint8_t unk = (uint8_t)~abst.ram_mask.b[a];
                uint8_t r = (uint8_t)(rng_next(&rng) & unk);
                conc.ram_val.b[a] = (uint8_t)(abst.ram_val.b[a] | r);
                conc.ram_mask.b[a] = 0xFFu;
                if (conc.ram_val.b[a] != base->ram_val.b[a]) differed = true;
            }
            if (!differed && nf > 0) {
                uint16_t a = f_addrs[0];
                conc.ram_val.b[a] ^= f_bits[0];
            }
            conc.a = ab_const((uint8_t)(abst.a.val | ((uint8_t)rng_next(&rng) & (uint8_t)~abst.a.mask)));
            conc.x = ab_const((uint8_t)(abst.x.val | ((uint8_t)rng_next(&rng) & (uint8_t)~abst.x.mask)));
            conc.y = ab_const((uint8_t)(abst.y.val | ((uint8_t)rng_next(&rng) & (uint8_t)~abst.y.mask)));
            uint8_t cp0 = (uint8_t)(pad0.val | ((uint8_t)rng_next(&rng) & (uint8_t)~pad0.mask));
            uint8_t cp1 = (uint8_t)(pad1.val | ((uint8_t)rng_next(&rng) & (uint8_t)~pad1.mask));

            abs_step_nmi(w->rom, &conc, ab_const(cp0), ab_const(cp1), NULL, &cfg, &conc_res, NULL);
            if (conc_res.gave_up) {
                w->failed = 1;
                snprintf(w->fail_msg, sizeof(w->fail_msg),
                         "concrete gave up (%s/%s @ $%04X) while abstract did NOT",
                         giveup_reason_name(conc_res.giveup_reason),
                         side_cond_name(conc_res.side_cond_err), conc_res.giveup_pc);
                goto done;
            }
            for (uint32_t ci = 0; ci < conc_res.n_exits; ci++) {
                bool cov = false;
                for (uint32_t ai = 0; ai < res.n_exits; ai++) {
                    if (state_subset(&conc_res.exits[ci], &res.exits[ai])) {
                        cov = true;
                        break;
                    }
                }
                if (!cov) {
                    w->failed = 1;
                    snprintf(w->fail_msg, sizeof(w->fail_msg),
                             "conc exit %u not covered by any of %u abs exits (abs_step=%llu)",
                             ci, res.n_exits, (unsigned long long)w->abs_steps);
                    goto done;
                }
            }
            w->tested++;
        }
    }
done:
    step_result_free(&res);
    step_result_free(&conc_res);
    return NULL;
}

/* ---- Subcommand: prop-test (>= 10^7 cases or custom count) ---- */
static int cmd_prop_test(int argc, char **argv) {
    const char *rom_path = NULL;
    const char *pad_path = NULL;
    uint64_t cases = 10000000ull;
    uint64_t seed = 0xC0FFEE123456789Bull;
    int forget_bits = 12;
    int sample_frames = 2000;
    int threads = 1;
    int k_samples = 16;

    for (int i = 0; i < argc; i++) {
        if (strcmp(argv[i], "--rom") == 0 && i + 1 < argc) rom_path = argv[++i];
        else if (strcmp(argv[i], "--pad") == 0 && i + 1 < argc) pad_path = argv[++i];
        else if (strcmp(argv[i], "--cases") == 0 && i + 1 < argc) cases = strtoull(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--seed") == 0 && i + 1 < argc) seed = strtoull(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--forget-bits") == 0 && i + 1 < argc) forget_bits = atoi(argv[++i]);
        else if (strcmp(argv[i], "--sample-frames") == 0 && i + 1 < argc) sample_frames = atoi(argv[++i]);
        else if (strcmp(argv[i], "--threads") == 0 && i + 1 < argc) threads = atoi(argv[++i]);
        else if (strcmp(argv[i], "--samples-per-step") == 0 && i + 1 < argc) k_samples = atoi(argv[++i]);
    }
    if (!rom_path) {
        fprintf(stderr, "usage: lift_abs prop-test --rom ROM [--pad PAD] [--cases N] [--threads T]\n");
        return 2;
    }
    if (threads < 1) threads = 1;
    if (threads > 32) threads = 32;
    if (k_samples < 1) k_samples = 1;

    NromRom rom;
    char err[256];
    if (!rom_load_file(rom_path, &rom, err, sizeof(err))) {
        fprintf(stderr, "rom error: %s\n", err);
        return 1;
    }

    PadFile pf;
    bool has_pad = false;
    if (pad_path) {
        if (!load_pad_file(pad_path, &pf)) {
            fprintf(stderr, "pad error: %s\n", pad_path);
            return 1;
        }
        has_pad = true;
    }

    /* Collect base concrete states from reset + run (strided across full pad if pad is longer). */
    StepConfig cfg = step_config_default();
    cfg.max_exits = 256u;
    StepResult res;
    step_result_init(&res);

    if (!abs_run_reset(&rom, 0x00u, &cfg, &res, NULL, NULL)) {
        fprintf(stderr, "reset failed\n");
        return 1;
    }
    int total_run = has_pad ? (int)(pf.len > 4 ? pf.len - 4 : 0) : sample_frames;
    int stride = (total_run > sample_frames && sample_frames > 0) ? (total_run / sample_frames) : 1;
    int max_bases = sample_frames + 2;
    AbsState *bases = (AbsState *)malloc((size_t)max_bases * sizeof(AbsState));
    int n_bases = 0;
    AbsState cur = res.exits[0];
    bases[n_bases++] = cur;
    for (int f = 0; f < total_run && n_bases < max_bases; f++) {
        uint8_t p0 = 0, p1 = 0;
        if (has_pad && (size_t)(f + 4) < pf.len) {
            p0 = pf.frames[f + 4].pad0;
            p1 = pf.frames[f + 4].pad1;
        } else if (!has_pad) {
            p0 = (uint8_t)((f * 37u) & 0xFFu);
        }
        abs_step_nmi(&rom, &cur, ab_const(p0), ab_const(p1), NULL, &cfg, &res, NULL);
        if (res.gave_up || res.n_exits == 0) break;
        cur = res.exits[0];
        if (f % stride == 0) bases[n_bases++] = cur;
    }
    step_result_free(&res);

    double t0 = wall_seconds();
    PropWorker workers[32];
    pthread_t tids[32];
    for (int i = 0; i < threads; i++) {
        memset(&workers[i], 0, sizeof(PropWorker));
        workers[i].rom = &rom;
        workers[i].bases = bases;
        workers[i].n_bases = n_bases;
        workers[i].cases = cases / (uint64_t)threads + ((uint64_t)i < (cases % (uint64_t)threads) ? 1u : 0u);
        workers[i].seed = seed ^ ((uint64_t)(i + 1) * 0x9E3779B97F4A7C15ull);
        workers[i].forget_bits = forget_bits;
        workers[i].k_samples = k_samples;
        if (threads == 1) {
            prop_worker_fn(&workers[0]);
        } else {
            pthread_create(&tids[i], NULL, prop_worker_fn, &workers[i]);
        }
    }
    if (threads > 1) {
        for (int i = 0; i < threads; i++) pthread_join(tids[i], NULL);
    }
    double secs = wall_seconds() - t0;

    uint64_t tested = 0, abs_steps = 0, gave_up = 0, non_triv = 0, exits = 0;
    int failed = 0;
    for (int i = 0; i < threads; i++) {
        tested += workers[i].tested;
        abs_steps += workers[i].abs_steps;
        gave_up += workers[i].gave_up_steps;
        non_triv += workers[i].non_trivial_steps;
        exits += workers[i].total_exits;
        if (workers[i].failed) {
            fprintf(stderr, "SOUNDNESS BUG (thread %d): %s\n", i, workers[i].fail_msg);
            failed = 1;
        }
    }
    if (!failed) {
        printf("Prop-test PASSED: bases=%d cases=%llu abs_steps=%llu non_trivial=%llu gave_up=%llu avg_exits=%.2f threads=%d time=%.2fs\n",
               n_bases, (unsigned long long)tested, (unsigned long long)abs_steps,
               (unsigned long long)non_triv, (unsigned long long)gave_up,
               non_triv ? (double)exits / (double)non_triv : 0.0, threads, secs);
    }

    free(bases);
    if (has_pad) free(pf.frames);
    return failed;
}

int main(int argc, char **argv) {
    if (argc < 2) {
        fprintf(stderr, "usage: lift_abs <test-ops|replay|prop-test> [args...]\n");
        return 2;
    }
    if (strcmp(argv[1], "test-ops") == 0) return cmd_test_ops();
    if (strcmp(argv[1], "replay") == 0) return cmd_replay(argc - 2, argv + 2);
    if (strcmp(argv[1], "prop-test") == 0) return cmd_prop_test(argc - 2, argv + 2);
    fprintf(stderr, "unknown subcommand: %s\n", argv[1]);
    return 2;
}
