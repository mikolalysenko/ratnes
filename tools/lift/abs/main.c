#include "cert.h"
#include "cert_gen.h"
#include "decode.h"
#include "domain.h"
#include "lift.h"
#include "rom.h"
#include "state.h"
#include "step.h"

#include <ctype.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/time.h>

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

/* ---- Conversion between tools/lift/exact LiftState and AbsState ---- */
static void lift_to_abs(const LiftState *ls, AbsState *as) {
    memset(as, 0, sizeof(*as));
    state_set_concrete_ram(as, ls->ram);
    as->pc = ls->pc;
    as->a = ab_const(ls->a);
    as->x = ab_const(ls->x);
    as->y = ab_const(ls->y);
    as->s = ab_const(ls->s);
    as->p = ab_const((uint8_t)((ls->p | 0x20u) & ~0x10u));
    as->shift[0] = ab_const(ls->shift[0]);
    as->shift[1] = ab_const(ls->shift[1]);
    as->strobe = ls->strobe ? AF_1 : AF_0;
}

static bool lift_in_abs(const LiftState *ls, const AbsState *as) {
    if (as->is_top) return true;
    if (ls->pc != as->pc) return false;
    if (!ab_contains(as->a, ls->a) || !ab_contains(as->x, ls->x) ||
        !ab_contains(as->y, ls->y) || !ab_contains(as->s, ls->s) ||
        !ab_contains(as->p, ls->p)) return false;
    if (!ab_contains(as->shift[0], ls->shift[0]) || !ab_contains(as->shift[1], ls->shift[1])) return false;
    uint8_t sb = ls->strobe ? AF_1 : AF_0;
    if ((as->strobe & sb) == 0u) return false;
    return state_contains_ram(as, ls->ram);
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

static Ab make_exact_ab_from_set(const uint8_t *vals, uint32_t n) {
    uint8_t kb_lo = 0xFFu, kb_hi = 0x00u, mn = 0xFFu, mx = 0x00u;
    for (uint32_t i = 0; i < n; i++) {
        uint8_t v = vals[i];
        kb_lo &= v; kb_hi |= v;
        if (v < mn) mn = v;
        if (v > mx) mx = v;
    }
    Ab kb = ab_from_lohi(kb_lo, kb_hi);
    Ab out;
    if (!ab_reduce(kb.val, kb.mask, mn, mx, &out)) return kb;
    return out;
}

static uint8_t sample_from_ab(Ab a, Rng *rng) {
    if (ab_is_known(a)) return a.val;
    if (ab_is_pure_kb(a)) {
        return (uint8_t)(a.val | ((uint8_t)rng_next(rng) & (uint8_t)~a.mask));
    }
    uint8_t vals[256];
    uint32_t n = ab_enumerate(a, vals);
    return vals[rng_next(rng) % n];
}

/* ---- Subcommand: test-ops ---- */
static int cmd_test_ops(void) {
    printf("Testing domain primitives exhaustively...\n");
    uint64_t checked = 0;
    for (int mask = 0; mask < 256; mask++) {
        for (int val = 0; val < 256; val++) {
            if ((val & ~mask) != 0) continue;
            Ab a = ab_from_kb((uint8_t)val, (uint8_t)mask);
            uint8_t vals[256];
            uint32_t n = ab_enumerate(a, vals);

            uint8_t iz, in_f, dz, dn_f;
            Ab ir = ab_inc(a, &iz, &in_f);
            Ab dr = ab_dec(a, &dz, &dn_f);
            uint8_t ivs[256], dvs[256];
            uint8_t i_z = 0, i_n = 0, d_z = 0, d_n = 0;
            for (uint32_t k = 0; k < n; k++) {
                ivs[k] = (uint8_t)(vals[k] + 1u);
                i_z |= (ivs[k] == 0u) ? AF_1 : AF_0;
                i_n |= (ivs[k] & 0x80u) ? AF_1 : AF_0;
                dvs[k] = (uint8_t)(vals[k] - 1u);
                d_z |= (dvs[k] == 0u) ? AF_1 : AF_0;
                d_n |= (dvs[k] & 0x80u) ? AF_1 : AF_0;
            }
            Ab ex_i = make_exact_ab_from_set(ivs, n);
            Ab ex_d = make_exact_ab_from_set(dvs, n);
            if (!ab_is_canonical(ir) || !ab_subset(ex_i, ir) || iz != i_z || in_f != i_n ||
                !ab_is_canonical(dr) || !ab_subset(ex_d, dr) || dz != d_z || dn_f != d_n) {
                fprintf(stderr, "FAIL INC/DEC val=%02X mask=%02X\n", val, mask);
                return 1;
            }
            for (uint8_t cin = 1; cin <= 3; cin++) {
                uint8_t ac, lc, rlc, rrc;
                Ab ra = ab_asl(a, &ac), rl = ab_lsr(a, &lc);
                Ab rrol = ab_rol(a, cin, &rlc), rror = ab_ror(a, cin, &rrc);
                uint8_t ac_ex = 0, lc_ex = 0, rlc_ex = 0, rrc_ex = 0;
                for (uint32_t k = 0; k < n; k++) {
                    uint8_t v = vals[k];
                    uint8_t av = (uint8_t)(v << 1); ac_ex |= (v & 0x80u) ? AF_1 : AF_0;
                    uint8_t lv = (uint8_t)(v >> 1); lc_ex |= (v & 1u) ? AF_1 : AF_0;
                    if (!ab_contains(ra, av) || !ab_contains(rl, lv)) {
                        fprintf(stderr, "FAIL ASL/LSR SOUNDNESS val=%02X mask=%02X\n", val, mask);
                        return 1;
                    }
                    for (int cb = 0; cb <= 1; cb++) {
                        if (!(cin & (cb ? AF_1 : AF_0))) continue;
                        uint8_t rlv = (uint8_t)((v << 1) | cb); rlc_ex |= (v & 0x80u) ? AF_1 : AF_0;
                        uint8_t rrv = (uint8_t)((v >> 1) | (cb << 7)); rrc_ex |= (v & 1u) ? AF_1 : AF_0;
                        if (!ab_contains(rrol, rlv) || !ab_contains(rror, rrv)) {
                            fprintf(stderr, "FAIL ROL/ROR SOUNDNESS val=%02X mask=%02X cin=%u\n", val, mask, cin);
                            return 1;
                        }
                    }
                }
                if (!ab_is_canonical(ra) || ac != ac_ex ||
                    !ab_is_canonical(rl) || lc != lc_ex ||
                    !ab_is_canonical(rrol) || rlc != rlc_ex ||
                    !ab_is_canonical(rror) || rrc != rrc_ex) {
                    fprintf(stderr, "FAIL SHIFT val=%02X mask=%02X cin=%u\n", val, mask, cin);
                    return 1;
                }
            }
            checked++;
        }
    }
    printf("  Unary ops (INC/DEC/ASL/LSR/ROL/ROR): all %llu abstract values SOUND & CANONICAL!\n",
           (unsigned long long)checked);

    Rng rng;
    rng_seed(&rng, 0x123456789ABCDEF0ull);
    uint64_t bin_exhaustive = 0, bin_sampled = 0;
    for (int trial = 0; trial < 200000; trial++) {
        Ab a, b;
        if (trial & 1) {
            /* Interval + known-bits reduced product pair */
            uint8_t la = (uint8_t)rng_next(&rng), ha = (uint8_t)rng_next(&rng);
            if (la > ha) { uint8_t t = la; la = ha; ha = t; }
            uint8_t ma = (uint8_t)(rng_next(&rng) & 0x0Fu);
            uint8_t va = (uint8_t)(la & ma);
            if (!ab_reduce(va, ma, la, ha, &a)) a = ab_from_interval(la, ha);

            uint8_t lb = (uint8_t)rng_next(&rng), hb = (uint8_t)rng_next(&rng);
            if (lb > hb) { uint8_t t = lb; lb = hb; hb = t; }
            uint8_t mb = (uint8_t)(rng_next(&rng) & 0x0Fu);
            uint8_t vb = (uint8_t)(lb & mb);
            if (!ab_reduce(vb, mb, lb, hb, &b)) b = ab_from_interval(lb, hb);
        } else {
            uint8_t ma = (uint8_t)rng_next(&rng);
            uint8_t va = (uint8_t)(rng_next(&rng) & ma);
            uint8_t mb = (uint8_t)rng_next(&rng);
            uint8_t vb = (uint8_t)(rng_next(&rng) & mb);
            if (trial < 150000) { ma |= 0x0Fu; mb |= 0xF0u; va &= ma; vb &= mb; }
            a = ab_from_kb(va, ma);
            b = ab_from_kb(vb, mb);
        }
        uint8_t avs[256], bvs[256];
        uint32_t na = ab_enumerate(a, avs), nb = ab_enumerate(b, bvs);
        uint8_t cin = (uint8_t)(1u + (rng_next(&rng) % 3u));

        Ab r_and = ab_and(a, b), r_or = ab_or(a, b), r_xor = ab_xor(a, b);
        AbAdcResult r_adc = ab_adc(a, b, cin);
        AbAdcResult r_sbc = ab_sbc(a, b, cin);
        uint8_t cmp_c, cmp_z, cmp_n;
        ab_cmp(a, b, &cmp_c, &cmp_z, &cmp_n);

        if (!ab_is_canonical(r_and) || !ab_is_canonical(r_or) || !ab_is_canonical(r_xor) ||
            !ab_is_canonical(r_adc.res) || !ab_is_canonical(r_sbc.res)) {
            fprintf(stderr, "FAIL NON-CANONICAL BINARY RESULT\n"); return 1;
        }

        uint8_t adc_c=0, adc_v=0, adc_z=0, adc_n=0;
        uint8_t sbc_c=0, sbc_v=0, sbc_z=0, sbc_n=0;
        uint8_t cc_ex=0, cz_ex=0, cn_ex=0;
        bool is_exh = ((uint64_t)na * (uint64_t)nb <= 4096u);
        uint32_t n_pairs = is_exh ? (na * nb) : 256u;
        if (is_exh) bin_exhaustive++; else bin_sampled++;
        for (uint32_t p = 0; p < n_pairs; p++) {
            uint8_t x = is_exh ? avs[p / nb] : avs[rng_next(&rng) % na];
            uint8_t y = is_exh ? bvs[p % nb] : bvs[rng_next(&rng) % nb];
            if (!ab_contains(r_and, (uint8_t)(x & y)) ||
                !ab_contains(r_or,  (uint8_t)(x | y)) ||
                !ab_contains(r_xor, (uint8_t)(x ^ y))) {
                fprintf(stderr, "FAIL BITWISE SOUNDNESS\n"); return 1;
            }
            uint8_t cd = (uint8_t)(x - y);
            cc_ex |= (x >= y) ? AF_1 : AF_0;
            cz_ex |= (x == y) ? AF_1 : AF_0;
            cn_ex |= (cd & 0x80u) ? AF_1 : AF_0;
            for (int cb = 0; cb <= 1; cb++) {
                if (!(cin & (cb ? AF_1 : AF_0))) continue;
                uint16_t s = (uint16_t)x + (uint16_t)y + (uint16_t)cb;
                uint8_t sr = (uint8_t)s;
                if (!ab_contains(r_adc.res, sr)) { fprintf(stderr, "FAIL ADC RES\n"); return 1; }
                adc_c |= (s > 0xFFu) ? AF_1 : AF_0;
                adc_v |= ((~(x ^ y) & (x ^ sr) & 0x80u) != 0u) ? AF_1 : AF_0;
                adc_z |= (sr == 0u) ? AF_1 : AF_0;
                adc_n |= (sr & 0x80u) ? AF_1 : AF_0;

                uint8_t ny = (uint8_t)~y;
                uint16_t ss = (uint16_t)x + (uint16_t)ny + (uint16_t)cb;
                uint8_t ssr = (uint8_t)ss;
                if (!ab_contains(r_sbc.res, ssr)) { fprintf(stderr, "FAIL SBC RES\n"); return 1; }
                sbc_c |= (ss > 0xFFu) ? AF_1 : AF_0;
                sbc_v |= ((~(x ^ ny) & (x ^ ssr) & 0x80u) != 0u) ? AF_1 : AF_0;
                sbc_z |= (ssr == 0u) ? AF_1 : AF_0;
                sbc_n |= (ssr & 0x80u) ? AF_1 : AF_0;
            }
        }
        if ((r_adc.c & adc_c) != adc_c || (r_adc.v & adc_v) != adc_v ||
            (r_adc.n & adc_n) != adc_n || (r_adc.z & adc_z) != adc_z) {
            fprintf(stderr, "FAIL ADC FLAGS\n"); return 1;
        }
        if ((r_sbc.c & sbc_c) != sbc_c || (r_sbc.v & sbc_v) != sbc_v ||
            (r_sbc.n & sbc_n) != sbc_n || (r_sbc.z & sbc_z) != sbc_z) {
            fprintf(stderr, "FAIL SBC FLAGS\n"); return 1;
        }
        if ((cmp_c & cc_ex) != cc_ex || (cmp_z & cz_ex) != cz_ex || (cmp_n & cn_ex) != cn_ex) {
            fprintf(stderr, "FAIL CMP FLAGS\n"); return 1;
        }
    }
    for (int trial = 0; trial < 100000; trial++) {
        uint8_t m = (uint8_t)rng_next(&rng);
        uint8_t v = (uint8_t)(rng_next(&rng) & m);
        uint8_t L = (uint8_t)rng_next(&rng);
        uint8_t U = (uint8_t)rng_next(&rng);
        if (L > U) { uint8_t t = L; L = U; U = t; }
        Ab a = ab_from_kb(v, m), ref;
        bool ok = ab_refine_range(a, L, U, &ref);
        uint8_t vals[256], kept[256];
        uint32_t n = ab_enumerate(a, vals), nk = 0;
        for (uint32_t k = 0; k < n; k++) {
            if (vals[k] >= L && vals[k] <= U) kept[nk++] = vals[k];
        }
        if (ok != (nk > 0u) || (ok && (!ab_is_canonical(ref) || !ab_eq(ref, make_exact_ab_from_set(kept, nk))))) {
            fprintf(stderr, "FAIL REFINE_RANGE\n"); return 1;
        }
    }
    printf("  Binary ops (AND/ORA/EOR/ADC/SBC/CMP): %llu exhaustive + %llu sampled trials + 100,000 range refine OK!\n",
           (unsigned long long)bin_exhaustive, (unsigned long long)bin_sampled);

    NromRom rom;
    memset(&rom, 0, sizeof(rom));
    rom.prg_mask = 0x7FFFu;
    int official_count = 0;
    uint64_t instr_checks = 0;
    uint64_t unk_sp_checks = 0;
    for (int op = 0; op < 256; op++) {
        DecodedOp d = DECODE_TABLE[op];
        if (d.op == OP_ILL) continue;
        official_count++;
        for (int t = 0; t < 200; t++) {
            uint16_t pc = 0x8000u;
            rom.prg[0] = (uint8_t)op;
            uint8_t op1 = (uint8_t)(rng_next(&rng) & 0x3Fu);
            uint8_t op2 = (uint8_t)(rng_next(&rng) & 0x07u);
            if (d.mode == AM_JMP_ABS || d.mode == AM_JSR) {
                op1 = (uint8_t)(rng_next(&rng) & 0xFFu);
                op2 = (uint8_t)(0x80u | (rng_next(&rng) & 0x7Fu));
            } else if (d.mode == AM_JMP_IND) {
                op1 = (t == 0) ? 0xFFu : (uint8_t)(rng_next(&rng) & 0xFFu);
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
            rom.prg[1] = op1; rom.prg[2] = op2;
            rom.prg[0x7FFEu] = 0x00u; rom.prg[0x7FFFu] = 0x90u;

            AbsState st;
            memset(&st, 0, sizeof(st));
            st.pc = pc;
            uint8_t ma = (uint8_t)(rng_next(&rng) | 0xF0u);
            uint8_t mx = (uint8_t)(rng_next(&rng) | 0xFCu);
            uint8_t my = (uint8_t)(rng_next(&rng) | 0xFCu);
            st.a = ab_from_kb((uint8_t)(rng_next(&rng) & ma), ma);
            st.x = ab_from_kb((uint8_t)(rng_next(&rng) & mx), mx);
            st.y = ab_from_kb((uint8_t)(rng_next(&rng) & my), my);
            if (t & 1) {
                uint8_t la = (uint8_t)(rng_next(&rng) & 0x0Fu), ha = (uint8_t)(la + (rng_next(&rng) & 0x07u));
                st.a = ab_from_interval(la, ha);
            }
            if ((t & 3) == 0) {
                /* Unknown stack pointer S (including carry-widening non-power-of-2 sets) */
                if ((t & 7) == 0) {
                    uint8_t base_s = (uint8_t)(rng_next(&rng) & 0xFCu);
                    st.s = ab_from_kb((uint8_t)(base_s | 0x01u), 0xFDu); /* {base+1, base+3} */
                } else {
                    uint8_t ms = (uint8_t)(rng_next(&rng) | 0xFCu);
                    st.s = ab_from_kb((uint8_t)(rng_next(&rng) & ms), ms);
                }
            } else {
                st.s = ab_const((uint8_t)(0x80u + (rng_next(&rng) & 0x7Fu)));
            }
            uint8_t mp = (uint8_t)(rng_next(&rng) | 0x30u);
            st.p = ab_from_kb((uint8_t)(((rng_next(&rng) & mp) | 0x20u) & ~0x10u), mp);
            st.shift[0] = ab_top();
            st.shift[1] = ab_top();
            st.strobe = AF_0;
            for (uint32_t i = 0; i < RAM_SIZE; i++) {
                uint8_t rm = (uint8_t)(rng_next(&rng) | 0xFCu);
                if (d.mode == AM_IZX || d.mode == AM_IZY || d.mode == AM_JMP_IND ||
                    d.mode == AM_RTS || d.mode == AM_RTI) {
                    rm = (uint8_t)(rng_next(&rng) | 0xFEu);
                }
                Ab rb = ab_from_kb((uint8_t)(rng_next(&rng) & rm), rm);
                if ((d.mode == AM_IZX || d.mode == AM_IZY) && (i < 0x100u)) {
                    rb = ab_from_kb((uint8_t)(rng_next(&rng) & 0x06u), 0xFEu);
                }
                state_ram_set(&st, (uint16_t)i, rb);
            }
            AbsState outs[64];
            int n_out = abs_exec_single_instr(&rom, &st, outs, 64);
            if (n_out <= 0) continue;
            bool s_unk = !ab_is_known(st.s);
            for (int k = 0; k < 20; k++) {
                ConcCpu cc;
                cc.pc = pc;
                cc.a = sample_from_ab(st.a, &rng);
                cc.x = sample_from_ab(st.x, &rng);
                cc.y = sample_from_ab(st.y, &rng);
                cc.s = sample_from_ab(st.s, &rng);
                cc.p = (uint8_t)((sample_from_ab(st.p, &rng) | 0x20u) & ~0x10u);
                for (uint32_t i = 0; i < RAM_SIZE; i++) {
                    cc.ram[i] = sample_from_ab(state_ram_get(&st, (uint16_t)i), &rng);
                }
                conc_exec_one(&rom, &cc);
                bool covered = false;
                for (int o = 0; o < n_out; o++) {
                    if (conc_in_abs(&cc, &outs[o])) { covered = true; break; }
                }
                if (!covered) {
                    fprintf(stderr, "SOUNDNESS FAILURE on opcode 0x%02X trial %d sample %d (s_unk=%d)!\n",
                            op, t, k, s_unk ? 1 : 0);
                    fprintf(stderr, "  conc: pc=%04X A=%02X X=%02X Y=%02X S=%02X P=%02X\n",
                            cc.pc, cc.a, cc.x, cc.y, cc.s, cc.p);
                    fprintf(stderr, "  abs0: pc=%04X A=%02X/%02X[%02X,%02X] S=%02X/%02X[%02X,%02X] P=%02X/%02X[%02X,%02X]\n",
                            outs[0].pc,
                            outs[0].a.val, outs[0].a.mask, outs[0].a.lo, outs[0].a.hi,
                            outs[0].s.val, outs[0].s.mask, outs[0].s.lo, outs[0].s.hi,
                            outs[0].p.val, outs[0].p.mask, outs[0].p.lo, outs[0].p.hi);
                    return 1;
                }
                instr_checks++;
                if (s_unk) unk_sp_checks++;
            }
        }
    }

    /* Dedicated exhaustive unknown-S checks on PHA/PHP/PLA/PLP (covers carry-widening S sets). */
    const uint8_t stack_ops[4] = { 0x48u, 0x08u, 0x68u, 0x28u };
    const Ab sp_cases[6] = {
        ab_from_kb(0x01u, 0xFDu),          /* {0x01, 0x03}: +1 -> {0x02, 0x04} (widens to 4 vals) */
        ab_from_kb(0xFEu, 0xFEu),          /* {0xFE, 0xFF}: +1 wraps to {0xFF, 0x00} */
        ab_from_kb(0x00u, 0xFEu),          /* {0x00, 0x01}: -1 wraps to {0xFF, 0x00} */
        ab_from_kb(0xF0u, 0xF8u),          /* 8 values */
        ab_from_interval(0x10u, 0x15u),    /* 6-value interval */
        ab_from_kb(0xFDu, 0xFDu),          /* {0xFD, 0xFF}: +1 -> {0xFE, 0x00} */
    };
    uint64_t stack_exh_checks = 0;
    for (int oi = 0; oi < 4; oi++) {
        rom.prg[0] = stack_ops[oi];
        for (int ci = 0; ci < 6; ci++) {
            AbsState st;
            memset(&st, 0, sizeof(st));
            st.pc = 0x8000u;
            st.a = ab_const(0xA5u);
            st.s = sp_cases[ci];
            st.p = ab_const(0x24u);
            for (uint32_t i = 0; i < RAM_SIZE; i++) {
                state_ram_set(&st, (uint16_t)i, ab_const((uint8_t)(i ^ 0x5Au)));
            }
            AbsState outs[16];
            int n_out = abs_exec_single_instr(&rom, &st, outs, 16);
            if (n_out <= 0) {
                fprintf(stderr, "FAIL stack op 0x%02X case %d gave 0 outputs\n", stack_ops[oi], ci);
                return 1;
            }
            uint8_t svals[256];
            uint32_t ns = ab_enumerate(st.s, svals);
            for (uint32_t si = 0; si < ns; si++) {
                ConcCpu cc;
                memset(&cc, 0, sizeof(cc));
                cc.pc = 0x8000u;
                cc.a = 0xA5u;
                cc.s = svals[si];
                cc.p = 0x24u;
                for (uint32_t i = 0; i < RAM_SIZE; i++) cc.ram[i] = (uint8_t)(i ^ 0x5Au);
                conc_exec_one(&rom, &cc);
                bool covered = false;
                for (int o = 0; o < n_out; o++) {
                    if (conc_in_abs(&cc, &outs[o])) { covered = true; break; }
                }
                if (!covered) {
                    fprintf(stderr, "FAIL unknown-S stack op 0x%02X case %d s=%02X\n",
                            stack_ops[oi], ci, svals[si]);
                    return 1;
                }
                stack_exh_checks++;
            }
        }
    }

    /* Dedicated I/O single-instruction checks ($2000..$3FFF, $4016/$4017, dummy read, RMW). */
    {
        AbsState st, outs[16];
        bool uflag = false;
        /* 1. LDA $2000..$2007 and mirror $3FFF must return Top (unconstrained oracle byte). */
        const uint16_t ppu_addrs[9] = { 0x2000u, 0x2001u, 0x2002u, 0x2003u, 0x2004u,
                                        0x2005u, 0x2006u, 0x2007u, 0x3FFFu };
        for (int i = 0; i < 9; i++) {
            memset(&st, 0, sizeof(st));
            st.pc = 0x8000u; st.s = ab_const(0xFFu); st.p = ab_const(0x24u);
            rom.prg[0] = 0xADu; /* LDA abs */
            rom.prg[1] = (uint8_t)(ppu_addrs[i] & 0xFFu);
            rom.prg[2] = (uint8_t)(ppu_addrs[i] >> 8);
            int n = abs_exec_single_instr_io(&rom, &st, ab_top(), ab_top(), false, outs, 16, &uflag);
            if (n != 1 || uflag || !ab_eq(outs[0].a, ab_top())) {
                fprintf(stderr, "FAIL I/O read $%04X did not return Top\n", ppu_addrs[i]);
                return 1;
            }
        }
        /* 2. STA $4016 sets strobe and reloads shift registers on strobe=1. */
        memset(&st, 0, sizeof(st));
        st.pc = 0x8000u; st.s = ab_const(0xFFu); st.p = ab_const(0x24u);
        st.a = ab_const(0x01u); st.strobe = AF_0;
        rom.prg[0] = 0x8Du; rom.prg[1] = 0x16u; rom.prg[2] = 0x40u; /* STA $4016 */
        int n = abs_exec_single_instr_io(&rom, &st, ab_const(0x5Au), ab_const(0xA5u), false, outs, 16, &uflag);
        if (n != 1 || outs[0].strobe != AF_1 || !ab_eq(outs[0].shift[0], ab_const(0x5Au)) ||
            !ab_eq(outs[0].shift[1], ab_const(0xA5u))) {
            fprintf(stderr, "FAIL STA $4016 strobe=1\n"); return 1;
        }
        /* 3. LDA $4016 with strobe=0 shifts shift[0] right with 1 shifted into bit 7. */
        st = outs[0]; st.pc = 0x8000u; st.strobe = AF_0;
        rom.prg[0] = 0xADu; rom.prg[1] = 0x16u; rom.prg[2] = 0x40u; /* LDA $4016 */
        n = abs_exec_single_instr_io(&rom, &st, ab_const(0x5Au), ab_const(0xA5u), false, outs, 16, &uflag);
        if (n != 1 || !ab_eq(outs[0].shift[0], ab_const(0xADu)) || (outs[0].a.val & 0x1Fu) != 0x00u ||
            (outs[0].a.mask & 0x1Fu) != 0x1Fu || (outs[0].a.mask & 0xE0u) != 0x00u) {
            fprintf(stderr, "FAIL LDA $4016 shift\n"); return 1;
        }
        /* 4. Indexed dummy read: STA $4016,X (X=0) and page-crossing LDA $40F0,X (X=$26 -> unfixed $4016)
         * both shift shift[0]! */
        memset(&st, 0, sizeof(st));
        st.pc = 0x8000u; st.s = ab_const(0xFFu); st.p = ab_const(0x24u);
        st.x = ab_const(0x00u); st.a = ab_const(0x00u); st.strobe = AF_0;
        st.shift[0] = ab_const(0x5Au); st.shift[1] = ab_const(0xFFu);
        rom.prg[0] = 0x9Du; rom.prg[1] = 0x16u; rom.prg[2] = 0x40u; /* STA $4016,X */
        n = abs_exec_single_instr_io(&rom, &st, ab_const(0x00u), ab_const(0x00u), false, outs, 16, &uflag);
        if (n != 1 || !ab_eq(outs[0].shift[0], ab_const(0xADu))) {
            fprintf(stderr, "FAIL STA $4016,X dummy read did not shift shift[0]\n"); return 1;
        }
        memset(&st, 0, sizeof(st));
        st.pc = 0x8000u; st.s = ab_const(0xFFu); st.p = ab_const(0x24u);
        st.x = ab_const(0x26u); st.strobe = AF_0;
        st.shift[0] = ab_const(0x5Au); st.shift[1] = ab_const(0xFFu);
        rom.prg[0] = 0xBDu; rom.prg[1] = 0xF0u; rom.prg[2] = 0x40u; /* LDA $40F0,X -> unfixed $4016 */
        n = abs_exec_single_instr_io(&rom, &st, ab_const(0x00u), ab_const(0x00u), false, outs, 16, &uflag);
        if (n != 1 || !ab_eq(outs[0].shift[0], ab_const(0xADu))) {
            fprintf(stderr, "FAIL LDA $40F0,X page-cross dummy read did not shift shift[0]\n"); return 1;
        }
        /* 5. RMW dummy write: LSR $2000 and INC $4016 and weak STA $2000,X must flag unsafe. */
        memset(&st, 0, sizeof(st));
        st.pc = 0x8000u; st.s = ab_const(0xFFu); st.p = ab_const(0x24u);
        rom.prg[0] = 0x4Eu; rom.prg[1] = 0x00u; rom.prg[2] = 0x20u; /* LSR $2000 */
        uflag = false;
        (void)abs_exec_single_instr_io(&rom, &st, ab_top(), ab_top(), true, outs, 16, &uflag);
        if (!uflag) { fprintf(stderr, "FAIL LSR $2000 did not flag unsafe\n"); return 1; }

        rom.prg[0] = 0xEEu; rom.prg[1] = 0x16u; rom.prg[2] = 0x40u; /* INC $4016 */
        uflag = false;
        (void)abs_exec_single_instr_io(&rom, &st, ab_top(), ab_top(), true, outs, 16, &uflag);
        if (!uflag) { fprintf(stderr, "FAIL INC $4016 did not flag unsafe\n"); return 1; }

        st.x = ab_from_kb(0x00u, 0xFEu); /* {0, 1} */
        st.a = ab_const(0x00u);
        rom.prg[0] = 0x9Du; rom.prg[1] = 0x00u; rom.prg[2] = 0x20u; /* STA $2000,X */
        uflag = false;
        (void)abs_exec_single_instr_io(&rom, &st, ab_top(), ab_top(), true, outs, 16, &uflag);
        if (!uflag) { fprintf(stderr, "FAIL weak STA $2000,X did not flag unsafe\n"); return 1; }
    }
    printf("  All %d official opcodes passed %llu checks (%llu with unknown S), %llu exhaustive stack checks, and I/O checks!\n",
           official_count, (unsigned long long)instr_checks,
           (unsigned long long)unk_sp_checks, (unsigned long long)stack_exh_checks);
    printf("TEST_OPS_OK\n");
    return 0;
}

/* ---- Subcommand: replay-exact (all-bits-known vs tools/lift/exact) ---- */
static int cmd_replay_exact(int argc, char **argv) {
    const char *rom_path = NULL;
    const char *step_pad_path = NULL;
    int max_steps = -1;
    bool intra_join = false;
    bool allow_unk = false;

    for (int i = 0; i < argc; i++) {
        if (strcmp(argv[i], "--rom") == 0 && i + 1 < argc) rom_path = argv[++i];
        else if (strcmp(argv[i], "--step-pad") == 0 && i + 1 < argc) step_pad_path = argv[++i];
        else if (strcmp(argv[i], "--max-steps") == 0 && i + 1 < argc) max_steps = atoi(argv[++i]);
        else if (strcmp(argv[i], "--intra-join") == 0) intra_join = true;
        else if (strcmp(argv[i], "--allow-unk") == 0) allow_unk = true;
    }
    if (!rom_path || !step_pad_path) {
        fprintf(stderr, "usage: lift_abs replay-exact --rom ROM --step-pad STEP_PAD [--max-steps N] [--intra-join] [--allow-unk]\n");
        return 2;
    }

    NromRom rom;
    LiftRom lrom;
    char err[256];
    if (!rom_load_file(rom_path, &rom, err, sizeof(err))) { fprintf(stderr, "rom: %s\n", err); return 1; }
    if (lift_load_rom(rom_path, &lrom, err, sizeof(err)) != 0) { fprintf(stderr, "exact rom: %s\n", err); return 1; }
    PadFile pf;
    if (!load_pad_file(step_pad_path, &pf)) { fprintf(stderr, "pad: %s\n", step_pad_path); return 1; }

    LiftConfig lcfg = lift_default_config();
    LiftState lst;
    if (lift_init(&lrom, &lcfg, &lst, NULL) != LIFT_OK) { fprintf(stderr, "exact init failed\n"); return 1; }

    StepConfig cfg = step_config_default();
    cfg.track_rbw = true;
    cfg.intra_join = intra_join;
    StepDiag diag;
    step_diag_init(&diag);
    StepResult res;
    step_result_init(&res);

    uint32_t prem_nmi = 0;
    if (!abs_run_reset(&rom, 0x00u, &cfg, &res, &diag, &prem_nmi)) {
        fprintf(stderr, "abs reset failed: gave_up=%d unsafe=%d\n", res.gave_up, res.has_unsafe);
        return 1;
    }
    bool found_reset = false;
    AbsState cur;
    memset(&cur, 0, sizeof(cur));
    for (uint32_t e = 0; e < res.n_exits; e++) {
        if (res.exits[e].pc == lst.pc && lift_in_abs(&lst, &res.exits[e]) &&
            memcmp(res.exits[e].ram_val.b, lst.ram, RAM_SIZE) == 0) {
            cur = res.exits[e];
            found_reset = true;
            break;
        }
    }
    if (!found_reset) {
        fprintf(stderr, "RESET MISMATCH vs tools/lift/exact (exits=%u)!\n", res.n_exits);
        return 1;
    }

    size_t limit = pf.len;
    if (max_steps >= 0 && (size_t)max_steps < limit) limit = (size_t)max_steps;

    double t0 = wall_seconds();
    size_t matched = 0;
    int max_unk_ram = 0;
    for (size_t s = 0; s < limit; s++) {
        PadFrame fr = pf.frames[s];
        LiftError le = lift_step(&lrom, &lcfg, &lst, fr.pad0, fr.pad1, NULL);
        if (le != LIFT_OK) {
            fprintf(stderr, "exact step %zu error: %s\n", s, lift_error_name(le));
            return 1;
        }
        abs_step_nmi(&rom, &cur, ab_const(fr.pad0), ab_const(fr.pad1), NULL, &cfg, &res, &diag);
        if (res.gave_up || res.has_unsafe || res.n_exits == 0u || (!allow_unk && res.n_exits != 1u)) {
            fprintf(stderr, "abs step %zu failed: gave_up=%d(%s) unsafe=%d(%s/%s) pc=$%04X exits=%u\n",
                    s, res.gave_up, giveup_reason_name(res.giveup_reason),
                    res.has_unsafe, unsafe_reason_name(res.unsafe_reason),
                    side_cond_name(res.side_cond_err),
                    res.has_unsafe ? res.unsafe_pc : res.giveup_pc, res.n_exits);
            return 1;
        }
        int found_idx = -1;
        for (uint32_t e = 0; e < res.n_exits; e++) {
            if (lift_in_abs(&lst, &res.exits[e])) {
                found_idx = (int)e;
                break;
            }
        }
        if (found_idx < 0) {
            fprintf(stderr, "SOUNDNESS MISMATCH vs tools/lift/exact at step %zu (exits=%u)!\n",
                    s, res.n_exits);
            return 1;
        }
        cur = res.exits[found_idx];
        int unkb = 0;
        for (uint32_t i = 0; i < RAM_SIZE; i++) if (cur.ram_mask.b[i] != 0xFFu) unkb++;
        if (unkb > max_unk_ram) max_unk_ram = unkb;

        if (!allow_unk &&
            (memcmp(cur.ram_val.b, lst.ram, RAM_SIZE) != 0 || cur.pc != lst.pc ||
             cur.s.val != lst.s || cur.p.val != lst.p || unkb != 0)) {
            fprintf(stderr, "MISMATCH vs tools/lift/exact at step %zu (unkb=%d)!\n", s, unkb);
            int dc = 0;
            for (uint32_t i = 0; i < RAM_SIZE; i++) {
                if (cur.ram_val.b[i] != lst.ram[i] || cur.ram_mask.b[i] != 0xFFu) {
                    if (dc < 16) fprintf(stderr, "  $%04X: abs=%02X/%02X exact=%02X\n",
                                         i, cur.ram_val.b[i], cur.ram_mask.b[i], lst.ram[i]);
                    dc++;
                }
            }
            return 1;
        }
        matched++;
    }
    double secs = wall_seconds() - t0;
    int rbw = 0;
    for (uint32_t i = 0; i < RAM_SIZE; i++) if (diag.ram_rbw[i]) rbw++;
    printf("REPLAY_EXACT_OK steps=%zu/%zu max_unk_ram=%d giveups=%llu unsafes=%llu rbw_bytes=%d never_rbw=%d instrs=%llu time=%.3fs\n",
           matched, limit, max_unk_ram,
           (unsigned long long)diag.total_giveups, (unsigned long long)diag.total_unsafes,
           rbw, (int)RAM_SIZE - rbw, (unsigned long long)diag.total_instrs, secs);

    step_result_free(&res);
    free(pf.frames);
    return 0;
}

/* ---- Subcommand: prop-test (time-bounded, tools/lift/exact as concrete oracle!) ---- */
typedef struct {
    const NromRom   *rom;
    const LiftRom   *lrom;
    const LiftState *bases;
    int              n_bases;
    uint64_t         max_cases;
    double           deadline;
    uint64_t         seed;
    int              forget_bits;
    int              k_samples;
    bool             intra_join;
    /* outputs */
    uint64_t         tested;
    uint64_t         abs_steps;
    uint64_t         non_trivial;
    uint64_t         gave_up_counts[16];
    uint64_t         unsafe_counts[16];
    uint64_t         exact_err_counts[16];
    uint64_t         total_exits;
    int              failed;
    char             fail_msg[512];
} PropWorker;

static void *prop_worker_fn(void *arg) {
    PropWorker *w = (PropWorker *)arg;
    StepConfig cfg = step_config_default();
    cfg.max_exits = 128u;
    cfg.max_paths = 512u;
    cfg.max_instrs = 60000u;
    cfg.max_total_instrs = 400000ull;
    cfg.intra_join = w->intra_join;
    LiftConfig lcfg = lift_default_config();

    StepResult res;
    step_result_init(&res);
    Rng rng;
    rng_seed(&rng, w->seed);

    while (w->tested < w->max_cases) {
        if ((w->abs_steps & 15u) == 0u && wall_seconds() >= w->deadline) break;

        const LiftState *base_ls = &w->bases[rng_next(&rng) % (uint64_t)w->n_bases];
        AbsState abst;
        lift_to_abs(base_ls, &abst);

        int nbits = 1 + (int)(rng_next(&rng) % (uint64_t)(w->forget_bits > 0 ? w->forget_bits : 1));
        uint16_t f_addrs[64];
        uint8_t  f_bits[64];
        int nf = 0;
        for (int b = 0; b < nbits && nf < 64; b++) {
            uint16_t addr = (uint16_t)(rng_next(&rng) & 0x7FFu);
            uint8_t bit = (uint8_t)(1u << (rng_next(&rng) & 7u));
            Ab cur_b = state_ram_get(&abst, addr);
            Ab next_b = ab_from_kb(cur_b.val, (uint8_t)(cur_b.mask & (uint8_t)~bit));
            state_ram_set(&abst, addr, next_b);
            f_addrs[nf] = addr;
            f_bits[nf] = bit;
            nf++;
        }
        /* Occasionally also forget random bits in A, X, Y */
        if ((rng_next(&rng) & 3u) == 0u) {
            uint8_t m = (uint8_t)~(1u << (rng_next(&rng) & 7u));
            abst.a = ab_from_kb(abst.a.val, (uint8_t)(abst.a.mask & m));
            abst.x = ab_from_kb(abst.x.val, (uint8_t)(abst.x.mask & m));
            abst.y = ab_from_kb(abst.y.val, (uint8_t)(abst.y.mask & m));
        }
        /* Abstract controller inputs with 1..3 unknown bits */
        uint8_t pm0 = 0xFFu, pm1 = 0xFFu;
        pm0 &= (uint8_t)~(1u << (rng_next(&rng) & 7u));
        if (rng_next(&rng) & 1u) pm0 &= (uint8_t)~(1u << (rng_next(&rng) & 7u));
        if (rng_next(&rng) & 1u) pm1 &= (uint8_t)~(1u << (rng_next(&rng) & 7u));
        Ab pad0 = ab_from_kb((uint8_t)(rng_next(&rng) & pm0), pm0);
        Ab pad1 = ab_from_kb((uint8_t)(rng_next(&rng) & pm1), pm1);

        abs_step_nmi(w->rom, &abst, pad0, pad1, NULL, &cfg, &res, NULL);
        w->abs_steps++;

        if (res.has_unsafe) {
            w->unsafe_counts[res.unsafe_reason < 16 ? res.unsafe_reason : 0]++;
            w->tested++;
            continue;
        }
        if (res.gave_up) {
            w->gave_up_counts[res.giveup_reason < 16 ? res.giveup_reason : 0]++;
            w->tested++;
            continue;
        }
        w->non_trivial++;
        w->total_exits += res.n_exits;

        for (int s = 0; s < w->k_samples && w->tested < w->max_cases; s++) {
            LiftState conc = *base_ls;
            bool differed = false;
            for (int j = 0; j < nf; j++) {
                uint16_t a = f_addrs[j];
                uint8_t unk = (uint8_t)~abst.ram_mask.b[a];
                uint8_t r = (uint8_t)(rng_next(&rng) & unk);
                conc.ram[a] = (uint8_t)(abst.ram_val.b[a] | r);
                if (conc.ram[a] != base_ls->ram[a]) differed = true;
            }
            if (!differed && nf > 0) {
                conc.ram[f_addrs[0]] ^= f_bits[0];
            }
            conc.a = (uint8_t)(abst.a.val | ((uint8_t)rng_next(&rng) & (uint8_t)~abst.a.mask));
            conc.x = (uint8_t)(abst.x.val | ((uint8_t)rng_next(&rng) & (uint8_t)~abst.x.mask));
            conc.y = (uint8_t)(abst.y.val | ((uint8_t)rng_next(&rng) & (uint8_t)~abst.y.mask));
            uint8_t cp0 = (uint8_t)(pad0.val | ((uint8_t)rng_next(&rng) & (uint8_t)~pad0.mask));
            uint8_t cp1 = (uint8_t)(pad1.val | ((uint8_t)rng_next(&rng) & (uint8_t)~pad1.mask));

            /* Concrete oracle: tools/lift/exact lift_step! */
            LiftError le = lift_step(w->lrom, &lcfg, &conc, cp0, cp1, NULL);
            if (le != LIFT_OK) {
                w->exact_err_counts[le < 16 ? le : 0]++;
                /* If concrete failed a safety check (not step_limit on a random loop?), abstract MUST have flagged unsafe or given up! */
                if (le != LIFT_ERR_STEP_LIMIT) {
                    w->failed = 1;
                    snprintf(w->fail_msg, sizeof(w->fail_msg),
                             "exact oracle returned %s while abstract returned %u clean safe exits",
                             lift_error_name(le), res.n_exits);
                    goto done;
                }
                w->tested++;
                continue;
            }
            bool cov = false;
            for (uint32_t ai = 0; ai < res.n_exits; ai++) {
                if (lift_in_abs(&conc, &res.exits[ai])) { cov = true; break; }
            }
            if (!cov) {
                w->failed = 1;
                int dc = 0;
                uint16_t first_a = 0xFFFFu;
                uint8_t fc = 0, fav = 0, fam = 0;
                for (uint32_t a = 0; a < RAM_SIZE; a++) {
                    if ((uint8_t)(conc.ram[a] & res.exits[0].ram_mask.b[a]) != res.exits[0].ram_val.b[a]) {
                        if (first_a == 0xFFFFu) {
                            first_a = (uint16_t)a;
                            fc = conc.ram[a];
                            fav = res.exits[0].ram_val.b[a];
                            fam = res.exits[0].ram_mask.b[a];
                        }
                        dc++;
                    }
                }
                snprintf(w->fail_msg, sizeof(w->fail_msg),
                         "exact successor NOT covered by %u abs exits (ram_diffs=%d first=$%04X conc=%02X abs0=%02X/%02X PC=%04X/%04X)",
                         res.n_exits, dc, first_a, fc, fav, fam, conc.pc, res.exits[0].pc);
                goto done;
            }
            w->tested++;
        }
    }
done:
    step_result_free(&res);
    return NULL;
}

static int cmd_prop_test(int argc, char **argv) {
    const char *rom_path = NULL;
    const char *step_pad_path = NULL;
    uint64_t cases = 100000000ull;
    double max_seconds = 30.0;
    uint64_t seed = 0xC0FFEE123456789Bull;
    int forget_bits = 12;
    int sample_steps = 500;
    int threads = 4;
    int k_samples = 16;
    bool intra_join = false;

    for (int i = 0; i < argc; i++) {
        if (strcmp(argv[i], "--rom") == 0 && i + 1 < argc) rom_path = argv[++i];
        else if (strcmp(argv[i], "--step-pad") == 0 && i + 1 < argc) step_pad_path = argv[++i];
        else if (strcmp(argv[i], "--cases") == 0 && i + 1 < argc) cases = strtoull(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--max-seconds") == 0 && i + 1 < argc) max_seconds = atof(argv[++i]);
        else if (strcmp(argv[i], "--seed") == 0 && i + 1 < argc) seed = strtoull(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--forget-bits") == 0 && i + 1 < argc) forget_bits = atoi(argv[++i]);
        else if (strcmp(argv[i], "--sample-steps") == 0 && i + 1 < argc) sample_steps = atoi(argv[++i]);
        else if (strcmp(argv[i], "--threads") == 0 && i + 1 < argc) threads = atoi(argv[++i]);
        else if (strcmp(argv[i], "--samples-per-step") == 0 && i + 1 < argc) k_samples = atoi(argv[++i]);
        else if (strcmp(argv[i], "--intra-join") == 0) intra_join = true;
    }
    if (!rom_path) {
        fprintf(stderr, "usage: lift_abs prop-test --rom ROM [--step-pad STEP_PAD] [--cases N] [--max-seconds S] [--threads T]\n");
        return 2;
    }
    if (threads < 1) threads = 1;
    if (threads > 4) threads = 4; /* respect <= 4 cores rule */
    if (k_samples < 1) k_samples = 1;

    NromRom rom;
    LiftRom lrom;
    char err[256];
    if (!rom_load_file(rom_path, &rom, err, sizeof(err))) { fprintf(stderr, "rom: %s\n", err); return 1; }
    if (lift_load_rom(rom_path, &lrom, err, sizeof(err)) != 0) { fprintf(stderr, "exact rom: %s\n", err); return 1; }

    PadFile pf;
    bool has_pad = false;
    if (step_pad_path) {
        if (!load_pad_file(step_pad_path, &pf)) { fprintf(stderr, "pad: %s\n", step_pad_path); return 1; }
        has_pad = true;
    }

    LiftConfig lcfg = lift_default_config();
    LiftState cur;
    if (lift_init(&lrom, &lcfg, &cur, NULL) != LIFT_OK) { fprintf(stderr, "exact init failed\n"); return 1; }

    int total_run = has_pad ? (int)pf.len : sample_steps;
    int stride = (total_run > sample_steps && sample_steps > 0) ? (total_run / sample_steps) : 1;
    LiftState *bases = (LiftState *)malloc((size_t)(sample_steps + 2) * sizeof(LiftState));
    int n_bases = 0;
    bases[n_bases++] = cur;
    for (int f = 0; f < total_run && n_bases < sample_steps + 1; f++) {
        uint8_t p0 = has_pad ? pf.frames[f].pad0 : (uint8_t)((f * 37u) & 0xFFu);
        uint8_t p1 = has_pad ? pf.frames[f].pad1 : 0u;
        if (lift_step(&lrom, &lcfg, &cur, p0, p1, NULL) != LIFT_OK) break;
        if (f % stride == 0) bases[n_bases++] = cur;
    }

    double t0 = wall_seconds();
    double deadline = t0 + max_seconds;
    PropWorker workers[4];
    pthread_t tids[4];
    for (int i = 0; i < threads; i++) {
        memset(&workers[i], 0, sizeof(PropWorker));
        workers[i].rom = &rom;
        workers[i].lrom = &lrom;
        workers[i].bases = bases;
        workers[i].n_bases = n_bases;
        workers[i].max_cases = cases / (uint64_t)threads + ((uint64_t)i < (cases % (uint64_t)threads) ? 1u : 0u);
        workers[i].deadline = deadline;
        workers[i].seed = seed ^ ((uint64_t)(i + 1) * 0x9E3779B97F4A7C15ull);
        workers[i].forget_bits = forget_bits;
        workers[i].k_samples = k_samples;
        workers[i].intra_join = intra_join;
        if (threads == 1) prop_worker_fn(&workers[0]);
        else pthread_create(&tids[i], NULL, prop_worker_fn, &workers[i]);
    }
    if (threads > 1) {
        for (int i = 0; i < threads; i++) pthread_join(tids[i], NULL);
    }
    double secs = wall_seconds() - t0;

    uint64_t tested = 0, abs_steps = 0, non_triv = 0, exits = 0;
    uint64_t g_sum[16] = {0}, u_sum[16] = {0};
    uint64_t g_tot = 0, u_tot = 0;
    int failed = 0;
    for (int i = 0; i < threads; i++) {
        tested += workers[i].tested;
        abs_steps += workers[i].abs_steps;
        non_triv += workers[i].non_trivial;
        exits += workers[i].total_exits;
        for (int r = 0; r < 16; r++) {
            g_sum[r] += workers[i].gave_up_counts[r]; g_tot += workers[i].gave_up_counts[r];
            u_sum[r] += workers[i].unsafe_counts[r];  u_tot += workers[i].unsafe_counts[r];
        }
        if (workers[i].failed) {
            fprintf(stderr, "SOUNDNESS BUG (thread %d): %s\n", i, workers[i].fail_msg);
            failed = 1;
        }
    }
    if (!failed) {
        printf("PROP_TEST_OK bases=%d cases=%llu abs_steps=%llu non_trivial=%llu giveups=%llu unsafes=%llu avg_exits=%.2f threads=%d time=%.2fs\n",
               n_bases, (unsigned long long)tested, (unsigned long long)abs_steps,
               (unsigned long long)non_triv, (unsigned long long)g_tot, (unsigned long long)u_tot,
               non_triv ? (double)exits / (double)non_triv : 0.0, threads, secs);
        printf("  Give-up breakdown:");
        for (int r = 1; r <= (int)GIVEUP_TOTAL_INSTR_LIMIT; r++) {
            if (g_sum[r]) printf(" %s=%llu", giveup_reason_name((GiveUpReason)r), (unsigned long long)g_sum[r]);
        }
        printf("\n  Unsafe breakdown:");
        for (int r = 1; r <= (int)UNSAFE_SIDE_COND; r++) {
            if (u_sum[r]) printf(" %s=%llu", unsafe_reason_name((UnsafeReason)r), (unsigned long long)u_sum[r]);
        }
        printf("\n");
    }

    free(bases);
    if (has_pad) free(pf.frames);
    return failed;
}

/* ---- Exact 65,536-button sweep helper using tools/lift/exact (4 threads) ---- */
typedef struct {
    uint64_t h1;
    uint64_t h2;
    uint8_t  ram[RAM_SIZE];
} ExactKey;

static uint64_t hash_ram_masked(const uint8_t ram[RAM_SIZE], const uint8_t mask[RAM_SIZE], uint64_t seed) {
    uint64_t h = 14695981039346656037ull ^ seed;
    for (uint32_t i = 0; i < RAM_SIZE; i++) {
        uint8_t v = (uint8_t)(ram[i] & mask[i]);
        h ^= v;
        h *= 1099511628211ull;
    }
    return h;
}

typedef struct {
    const LiftRom   *lrom;
    const LiftState *base;
    const uint8_t   *mask_all;
    const uint8_t   *mask_keep;
    int              p1_lo;
    int              p1_hi;
    uint64_t        *h_all;
    uint64_t        *h_keep;
} SweepWorker;

static void *sweep_worker_fn(void *arg) {
    SweepWorker *w = (SweepWorker *)arg;
    for (int p1 = w->p1_lo; p1 < w->p1_hi; p1++) {
        for (int p2 = 0; p2 < 256; p2++) {
            LiftState st = *w->base;
            lift_step_fast(w->lrom, &st, (uint8_t)p1, (uint8_t)p2);
            uint32_t idx = (uint32_t)(p1 * 256 + p2);
            w->h_all[idx] = hash_ram_masked(st.ram, w->mask_all, 0x1111111111111111ull);
            if (w->mask_keep) {
                w->h_keep[idx] = hash_ram_masked(st.ram, w->mask_keep, 0x2222222222222222ull);
            }
        }
    }
    return NULL;
}

static int cmp_u64(const void *a, const void *b) {
    uint64_t x = *(const uint64_t *)a, y = *(const uint64_t *)b;
    return (x > y) - (x < y);
}

static uint32_t count_unique_u64(uint64_t *arr, uint32_t n) {
    qsort(arr, n, sizeof(uint64_t), cmp_u64);
    uint32_t u = 1;
    for (uint32_t i = 1; i < n; i++) if (arr[i] != arr[i - 1]) u++;
    return u;
}

/* ---- Subcommand: branch-sweep (Task 2 branching factor vs exact 65,536 sweep) ---- */
static int cmd_branch_sweep(int argc, char **argv) {
    const char *rom_path = NULL;
    const char *step_pad_path = NULL;
    const char *keep_path = NULL;
    const char *watch_path = NULL;
    const char *steps_csv = NULL;
    int threads = 4;

    for (int i = 0; i < argc; i++) {
        if (strcmp(argv[i], "--rom") == 0 && i + 1 < argc) rom_path = argv[++i];
        else if (strcmp(argv[i], "--step-pad") == 0 && i + 1 < argc) step_pad_path = argv[++i];
        else if (strcmp(argv[i], "--keep") == 0 && i + 1 < argc) keep_path = argv[++i];
        else if (strcmp(argv[i], "--watch") == 0 && i + 1 < argc) watch_path = argv[++i];
        else if (strcmp(argv[i], "--steps") == 0 && i + 1 < argc) steps_csv = argv[++i];
        else if (strcmp(argv[i], "--threads") == 0 && i + 1 < argc) threads = atoi(argv[++i]);
    }
    if (!rom_path || !step_pad_path || !steps_csv) {
        fprintf(stderr, "usage: lift_abs branch-sweep --rom ROM --step-pad STEP_PAD --steps S1,S2,... [--keep FILE] [--watch FILE] [--threads T]\n");
        return 2;
    }
    if (threads < 1) threads = 1;
    if (threads > 4) threads = 4;

    uint32_t want[128];
    uint32_t n_want = 0;
    char *csv_dup = strdup(steps_csv);
    for (char *tok = strtok(csv_dup, ","); tok && n_want < 128u; tok = strtok(NULL, ",")) {
        want[n_want++] = (uint32_t)strtoul(tok, NULL, 10);
    }
    free(csv_dup);
    /* Sort want steps ascending */
    for (uint32_t i = 0; i < n_want; i++) {
        for (uint32_t j = i + 1; j < n_want; j++) {
            if (want[j] < want[i]) { uint32_t t = want[i]; want[i] = want[j]; want[j] = t; }
        }
    }

    NromRom rom;
    LiftRom lrom;
    char err[256];
    if (!rom_load_file(rom_path, &rom, err, sizeof(err))) { fprintf(stderr, "rom: %s\n", err); return 1; }
    if (lift_load_rom(rom_path, &lrom, err, sizeof(err)) != 0) { fprintf(stderr, "exact rom: %s\n", err); return 1; }
    PadFile pf;
    if (!load_pad_file(step_pad_path, &pf)) { fprintf(stderr, "pad: %s\n", step_pad_path); return 1; }

    KeepMask keep;
    keep_mask_all(&keep);
    bool use_keep = false;
    if (keep_path) {
        if (!keep_mask_load(keep_path, &keep)) { fprintf(stderr, "cannot load keep: %s\n", keep_path); return 1; }
        use_keep = true;
    }

    WatchList watch;
    memset(&watch, 0, sizeof(watch));
    if (watch_path && !watch_list_load(watch_path, &watch)) {
        fprintf(stderr, "cannot load watch list: %s\n", watch_path);
        return 1;
    }

    /* Default projection when --keep is omitted: keep all RAM, forget scratch regs/ports. */
    KeepMask default_proj;
    keep_mask_all(&default_proj);
    default_proj.a = default_proj.x = default_proj.y = 0u;
    default_proj.ports = 0u;

    uint8_t all_ff[RAM_SIZE];
    memset(all_ff, 0xFF, RAM_SIZE);
    uint64_t *h_all  = (uint64_t *)malloc(65536u * sizeof(uint64_t));
    uint64_t *h_keep = (uint64_t *)malloc(65536u * sizeof(uint64_t));

    LiftConfig lcfg = lift_default_config();
    LiftState lst;
    lift_init(&lrom, &lcfg, &lst, NULL);

    StepConfig cfg = step_config_default();
    cfg.max_exits = 1024u;
    cfg.max_paths = 8192u;
    cfg.max_total_instrs = 10000000ull;
    StepResult res_raw, res_keep;
    step_result_init(&res_raw);
    step_result_init(&res_keep);

    printf("| Step | Exact 65536 (full RAM) | Exact 65536 (proj) | Abs exits (raw) | Abs exits (proj) | Abs ms | Status |\n");
    printf("|---:|---:|---:|---:|---:|---:|---|\n");

    uint32_t cur_s = 0;
    double t_start = wall_seconds();
    for (uint32_t wi = 0; wi < n_want; wi++) {
        uint32_t target = want[wi];
        while (cur_s < target && cur_s < pf.len) {
            lift_step(&lrom, &lcfg, &lst, pf.frames[cur_s].pad0, pf.frames[cur_s].pad1, NULL);
            cur_s++;
        }
        AbsState ast;
        lift_to_abs(&lst, &ast);

        const KeepMask *proj = use_keep ? &keep : &default_proj;

        double ta = wall_seconds();
        abs_step_nmi(&rom, &ast, ab_top(), ab_top(), NULL, &cfg, &res_raw, NULL);
        double abs_ms = (wall_seconds() - ta) * 1000.0;

        abs_step_nmi(&rom, &ast, ab_top(), ab_top(), proj, &cfg, &res_keep, NULL);

        /* Exact 65,536-button sweep via tools/lift/exact on up to 4 threads */
        SweepWorker sw[4];
        pthread_t tids[4];
        for (int t = 0; t < threads; t++) {
            sw[t].lrom = &lrom;
            sw[t].base = &lst;
            sw[t].mask_all = all_ff;
            sw[t].mask_keep = proj->ram.b;
            sw[t].p1_lo = (256 * t) / threads;
            sw[t].p1_hi = (256 * (t + 1)) / threads;
            sw[t].h_all = h_all;
            sw[t].h_keep = h_keep;
            if (threads == 1) sweep_worker_fn(&sw[0]);
            else pthread_create(&tids[t], NULL, sweep_worker_fn, &sw[t]);
        }
        if (threads > 1) {
            for (int t = 0; t < threads; t++) pthread_join(tids[t], NULL);
        }
        uint32_t ex_all  = count_unique_u64(h_all, 65536u);
        uint32_t ex_keep = count_unique_u64(h_keep, 65536u);

        char status[64];
        if (res_raw.has_unsafe) snprintf(status, sizeof(status), "UNSAFE:%s@$%04X", unsafe_reason_name(res_raw.unsafe_reason), res_raw.unsafe_pc);
        else if (res_raw.gave_up) snprintf(status, sizeof(status), "GIVEUP:%s@$%04X", giveup_reason_name(res_raw.giveup_reason), res_raw.giveup_pc);
        else snprintf(status, sizeof(status), "OK");

        printf("| %u | %u | %u | %u | %u | %.2f | %s |",
               target, ex_all, ex_keep, res_raw.n_exits, res_keep.n_exits, abs_ms, status);
        if (watch.len > 0u) watch_list_print_ram(&watch, lst.ram);
        printf("\n");
        fflush(stdout);
    }
    printf("BRANCH_SWEEP_DONE samples=%u time=%.2fs\n", n_want, wall_seconds() - t_start);

    free(h_all); free(h_keep);
    step_result_free(&res_raw); step_result_free(&res_keep);
    free(pf.frames);
    return 0;
}

/* ---- Subcommand: forget-find (Task 2 automated forget-set discovery) ---- */
typedef struct {
    uint16_t pc;
    uint8_t  opcode;
    uint8_t  is_unsafe;
    uint8_t  reason;
    uint32_t step_idx;
    uint32_t exits;
} ForceInfo;

typedef struct {
    const NromRom   *rom;
    const LiftState *samples;
    const PadFrame  *sample_pads;
    const PadFrame  *sample_pads_next;
    uint32_t         idx_lo;
    uint32_t         idx_hi;
    const KeepMask  *km;
    bool             free_pads;
    uint32_t         max_allowed_exits;
    const StepConfig *cfg;
    bool             ok;
    ForceInfo        fail;
} KeepTestWorker;

static void *keep_test_worker_fn(void *arg) {
    KeepTestWorker *w = (KeepTestWorker *)arg;
    StepResult res;
    step_result_init(&res);
    w->ok = true;
    for (uint32_t i = w->idx_lo; i < w->idx_hi; i++) {
        AbsState st;
        lift_to_abs(&w->samples[i], &st);
        state_apply_keep(&st, w->km);

        Ab p0 = w->free_pads ? ab_top() : ab_const(w->sample_pads[i].pad0);
        Ab p1 = w->free_pads ? ab_top() : ab_const(w->sample_pads[i].pad1);

        abs_step_nmi(w->rom, &st, p0, p1, w->km, w->cfg, &res, NULL);
        if (res.has_unsafe) {
            w->fail.pc = res.unsafe_pc;
            w->fail.opcode = res.unsafe_opcode;
            w->fail.is_unsafe = 1u;
            w->fail.reason = (uint8_t)res.unsafe_reason;
            w->fail.step_idx = i;
            w->fail.exits = 0;
            w->ok = false;
            break;
        }
        if (res.gave_up || res.n_exits > w->max_allowed_exits) {
            w->fail.pc = res.gave_up ? res.giveup_pc : res.first_fork_pc;
            w->fail.opcode = res.gave_up ? res.giveup_opcode : res.first_fork_opcode;
            w->fail.is_unsafe = 0u;
            w->fail.reason = res.gave_up ? (uint8_t)res.giveup_reason : (uint8_t)GIVEUP_PATH_LIMIT;
            w->fail.step_idx = i;
            w->fail.exits = res.n_exits;
            w->ok = false;
            break;
        }
        /* Also check a 2nd consecutive step to catch cross-step dependencies. */
        if (!w->free_pads && res.n_exits >= 1u) {
            AbsState st2 = res.exits[0];
            Ab n0 = ab_const(w->sample_pads_next[i].pad0);
            Ab n1 = ab_const(w->sample_pads_next[i].pad1);
            abs_step_nmi(w->rom, &st2, n0, n1, w->km, w->cfg, &res, NULL);
            if (res.has_unsafe || res.gave_up || res.n_exits > w->max_allowed_exits) {
                w->fail.pc = res.has_unsafe ? res.unsafe_pc
                           : (res.gave_up ? res.giveup_pc : res.first_fork_pc);
                w->fail.opcode = res.has_unsafe ? res.unsafe_opcode
                               : (res.gave_up ? res.giveup_opcode : res.first_fork_opcode);
                w->fail.is_unsafe = res.has_unsafe ? 1u : 0u;
                w->fail.reason = res.has_unsafe ? (uint8_t)res.unsafe_reason
                               : (res.gave_up ? (uint8_t)res.giveup_reason : (uint8_t)GIVEUP_PATH_LIMIT);
                w->fail.step_idx = i;
                w->fail.exits = res.n_exits;
                w->ok = false;
                break;
            }
        }
    }
    step_result_free(&res);
    return NULL;
}

static bool test_keep_mask_on_samples(
    const NromRom *rom,
    const LiftState *samples,
    const PadFrame *sample_pads,
    const PadFrame *sample_pads_next,
    uint32_t n_samples,
    const KeepMask *km,
    bool free_pads,
    uint32_t max_allowed_exits,
    const StepConfig *cfg,
    ForceInfo *out_fail,
    int threads
) {
    if (threads < 1) threads = 1;
    if (threads > 4) threads = 4;
    if (n_samples < 8u) threads = 1;

    KeepTestWorker w[4];
    pthread_t tids[4];
    for (int t = 0; t < threads; t++) {
        memset(&w[t], 0, sizeof(w[t]));
        w[t].rom = rom;
        w[t].samples = samples;
        w[t].sample_pads = sample_pads;
        w[t].sample_pads_next = sample_pads_next;
        w[t].idx_lo = (n_samples * (uint32_t)t) / (uint32_t)threads;
        w[t].idx_hi = (n_samples * (uint32_t)(t + 1)) / (uint32_t)threads;
        w[t].km = km;
        w[t].free_pads = free_pads;
        w[t].max_allowed_exits = max_allowed_exits;
        w[t].cfg = cfg;
        if (threads == 1) keep_test_worker_fn(&w[0]);
        else pthread_create(&tids[t], NULL, keep_test_worker_fn, &w[t]);
    }
    if (threads > 1) {
        for (int t = 0; t < threads; t++) pthread_join(tids[t], NULL);
    }
    for (int t = 0; t < threads; t++) {
        if (!w[t].ok) {
            if (out_fail) *out_fail = w[t].fail;
            return false;
        }
    }
    return true;
}

static bool test_keep_chained_run(
    const NromRom *rom,
    const PadFile *pf,
    size_t max_steps,
    const KeepMask *km,
    const StepConfig *cfg,
    uint32_t *out_fail_step,
    ForceInfo *out_fail
) {
    StepResult res;
    step_result_init(&res);
    if (!abs_run_reset(rom, 0x00u, cfg, &res, NULL, NULL) || res.n_exits != 1u) {
        step_result_free(&res);
        return false;
    }
    AbsState cur = res.exits[0];
    state_apply_keep(&cur, km);
    size_t lim = (max_steps < pf->len) ? max_steps : pf->len;
    for (size_t s = 0; s < lim; s++) {
        abs_step_nmi(rom, &cur, ab_const(pf->frames[s].pad0), ab_const(pf->frames[s].pad1),
                     km, cfg, &res, NULL);
        if (res.has_unsafe || res.gave_up || res.n_exits != 1u) {
            if (out_fail_step) *out_fail_step = (uint32_t)s;
            if (out_fail) {
                out_fail->pc = res.has_unsafe ? res.unsafe_pc
                             : (res.gave_up ? res.giveup_pc : res.first_fork_pc);
                out_fail->opcode = res.has_unsafe ? res.unsafe_opcode
                                 : (res.gave_up ? res.giveup_opcode : res.first_fork_opcode);
                out_fail->is_unsafe = res.has_unsafe ? 1u : 0u;
                out_fail->reason = res.has_unsafe ? (uint8_t)res.unsafe_reason
                                 : (res.gave_up ? (uint8_t)res.giveup_reason : (uint8_t)GIVEUP_PATH_LIMIT);
                out_fail->step_idx = (uint32_t)s;
                out_fail->exits = res.n_exits;
            }
            step_result_free(&res);
            return false;
        }
        cur = res.exits[0];
    }
    step_result_free(&res);
    return true;
}

static void print_byte_ranges(const char *label, const uint8_t arr[RAM_SIZE], uint8_t target_val) {
    printf("%s:", label);
    int cnt = 0;
    uint32_t i = 0;
    while (i < RAM_SIZE) {
        if (arr[i] != target_val) { i++; continue; }
        uint32_t j = i;
        while (j < RAM_SIZE && arr[j] == target_val) j++;
        if (j - i == 1u) printf(" $%04X", i);
        else printf(" $%04X-$%04X", i, j - 1u);
        cnt += (int)(j - i);
        i = j;
    }
    printf(" (total %d bytes)\n", cnt);
}

static int cmd_forget_find(int argc, char **argv) {
    const char *rom_path = NULL;
    const char *step_pad_path = NULL;
    const char *out_keep_path = NULL;
    uint32_t n_samples = 36u;
    uint32_t max_exits_conc = 1u;
    uint32_t max_exits_free = 128u;
    int threads = 4;
    bool bit_level = true;
    bool test_free_pads = true;

    for (int i = 0; i < argc; i++) {
        if (strcmp(argv[i], "--rom") == 0 && i + 1 < argc) rom_path = argv[++i];
        else if (strcmp(argv[i], "--step-pad") == 0 && i + 1 < argc) step_pad_path = argv[++i];
        else if (strcmp(argv[i], "--out-keep") == 0 && i + 1 < argc) out_keep_path = argv[++i];
        else if (strcmp(argv[i], "--samples") == 0 && i + 1 < argc) n_samples = (uint32_t)strtoul(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--max-exits-conc") == 0 && i + 1 < argc) max_exits_conc = (uint32_t)strtoul(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--max-exits-free") == 0 && i + 1 < argc) max_exits_free = (uint32_t)strtoul(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--threads") == 0 && i + 1 < argc) threads = atoi(argv[++i]);
        else if (strcmp(argv[i], "--no-bits") == 0) bit_level = false;
        else if (strcmp(argv[i], "--conc-only") == 0) test_free_pads = false;
    }
    if (threads < 1) threads = 1;
    if (threads > 4) threads = 4;
    if (!rom_path || !step_pad_path) {
        fprintf(stderr, "usage: lift_abs forget-find --rom ROM --step-pad STEP_PAD [--out-keep FILE] [--samples N]\n");
        return 2;
    }

    double t0 = wall_seconds();
    NromRom rom;
    LiftRom lrom;
    char err[256];
    if (!rom_load_file(rom_path, &rom, err, sizeof(err))) { fprintf(stderr, "rom: %s\n", err); return 1; }
    if (lift_load_rom(rom_path, &lrom, err, sizeof(err)) != 0) { fprintf(stderr, "exact rom: %s\n", err); return 1; }
    PadFile pf;
    if (!load_pad_file(step_pad_path, &pf)) { fprintf(stderr, "pad: %s\n", step_pad_path); return 1; }

    /* Phase 1: Full-run RBW pass to seed never-read-before-written bytes + collect sampled states. */
    StepConfig rbw_cfg = step_config_default();
    rbw_cfg.track_rbw = true;
    StepDiag rbw_diag;
    step_diag_init(&rbw_diag);
    StepResult sres;
    step_result_init(&sres);
    abs_run_reset(&rom, 0x00u, &rbw_cfg, &sres, &rbw_diag, NULL);
    AbsState acur = sres.exits[0];

    LiftConfig lcfg = lift_default_config();
    LiftState lcur;
    lift_init(&lrom, &lcfg, &lcur, NULL);

    if (n_samples > 128u) n_samples = 128u;
    LiftState *samples    = (LiftState *)malloc(n_samples * sizeof(LiftState));
    PadFrame  *spads      = (PadFrame *)malloc(n_samples * sizeof(PadFrame));
    PadFrame  *spads_next = (PadFrame *)malloc(n_samples * sizeof(PadFrame));
    uint32_t  *ssteps     = (uint32_t *)malloc(n_samples * sizeof(uint32_t));
    uint32_t   got_s = 0;

    /* Pick diverse sample steps: key early steps (0, 20, 23, 24, 26, 34, 188, 344, 600, 1277) + evenly strided! */
    uint32_t pinned[10] = { 0, 20, 23, 24, 26, 34, 188, 344, 600, 1277 };
    uint32_t stride = (uint32_t)(pf.len / (n_samples > 10u ? (n_samples - 10u) : 1u));
    if (stride < 1u) stride = 1u;

    for (size_t s = 0; s < pf.len; s++) {
        bool pick = false;
        for (int p = 0; p < 10; p++) if (s == pinned[p]) pick = true;
        if (!pick && s > 1500 && (s % stride == 0)) pick = true;
        if (pick && got_s < n_samples) {
            samples[got_s] = lcur;
            spads[got_s] = pf.frames[s];
            spads_next[got_s] = (s + 1 < pf.len) ? pf.frames[s + 1] : pf.frames[s];
            ssteps[got_s] = (uint32_t)s;
            got_s++;
        }
        abs_step_nmi(&rom, &acur, ab_const(pf.frames[s].pad0), ab_const(pf.frames[s].pad1),
                     NULL, &rbw_cfg, &sres, &rbw_diag);
        acur = sres.exits[0];
        lift_step(&lrom, &lcfg, &lcur, pf.frames[s].pad0, pf.frames[s].pad1, NULL);
    }
    step_result_free(&sres);

    KeepMask km;
    keep_mask_all(&km);
    /* Seed: forget A, X, Y, ports, and every RAM byte never read before written. Keep S and P.I. */
    km.a = 0x00u; km.x = 0x00u; km.y = 0x00u; km.s = 0xFFu;
    km.p = 0x34u; /* keep U, B, I; test forgetting N, V, D, Z, C */
    km.ports = 0u;
    int seed_forgot = 0;
    for (uint32_t a = 0; a < RAM_SIZE; a++) {
        if (!rbw_diag.ram_rbw[a]) {
            km.ram.b[a] = 0x00u;
            seed_forgot++;
        }
    }
    printf("Phase 1 (Seed from full %zu-step RBW): %d/2048 RAM bytes never RBW (sampled %u step boundaries, %.2fs)\n",
           pf.len, seed_forgot, got_s, wall_seconds() - t0);

    StepConfig tcfg = step_config_default();
    tcfg.max_exits = max_exits_conc + 4u;
    tcfg.max_paths = 64u;
    tcfg.max_instrs = 50000u;
    tcfg.max_total_instrs = 120000ull;

    StepConfig fcfg = step_config_default();
    fcfg.max_exits = max_exits_free;
    fcfg.max_paths = 2048u;
    fcfg.max_instrs = 100000u;
    fcfg.max_total_instrs = 2500000ull;

    /* Phase 2: Repair if the seed itself fails on any sample (concrete OR free pads)! */
    ForceInfo fi;
    int repaired_bytes = 0;
    bool seed_ok = test_keep_mask_on_samples(&rom, samples, spads, spads_next, got_s, &km, false, max_exits_conc, &tcfg, &fi, threads);
    if (seed_ok && test_free_pads) {
        seed_ok = test_keep_mask_on_samples(&rom, samples, spads, spads_next, got_s, &km, true, max_exits_free, &fcfg, &fi, threads);
    }
    if (!seed_ok) {
        printf("Phase 2 (Repair): seed failed at sample %u (step %u) PC=$%04X %s\n",
               fi.step_idx, ssteps[fi.step_idx], fi.pc,
               fi.is_unsafe ? unsafe_reason_name((UnsafeReason)fi.reason) : giveup_reason_name((GiveUpReason)fi.reason));
        km.p = 0xFFu;
        if (!test_keep_mask_on_samples(&rom, samples, spads, spads_next, got_s, &km, false, max_exits_conc, &tcfg, &fi, threads)) {
            for (uint32_t a = 0; a < RAM_SIZE; a++) {
                if (km.ram.b[a] == 0x00u) {
                    km.ram.b[a] = 0xFFu;
                    repaired_bytes++;
                }
            }
        }
    } else {
        printf("Phase 2 (Repair): seed passed all %u samples cleanly under BOTH concrete 2-step and all-16-bit-free pads (0 repairs needed; A/X/Y/NVZC/ports forgotten!)\n", got_s);
    }

    /* Phase 3a: Grow whole bytes (4-thread concrete 2-step, fast; repaired under full run + free pads in Phases 4-5). */
    ForceInfo *forced = (ForceInfo *)calloc(RAM_SIZE, sizeof(ForceInfo));
    uint8_t   *has_force = (uint8_t *)calloc(RAM_SIZE, 1);
    int grew_full_bytes = 0;
    int kept_full_bytes = 0;
    for (uint32_t a = 0; a < RAM_SIZE; a++) {
        if (km.ram.b[a] == 0x00u) continue;
        km.ram.b[a] = 0x00u;
        ForceInfo fail;
        memset(&fail, 0, sizeof(fail));
        if (test_keep_mask_on_samples(&rom, samples, spads, spads_next, got_s, &km, false, max_exits_conc, &tcfg, &fail, threads)) {
            grew_full_bytes++;
        } else {
            km.ram.b[a] = 0xFFu;
            forced[a] = fail;
            has_force[a] = 1u;
            kept_full_bytes++;
        }
    }
    printf("Phase 3a (Grow whole bytes, conc 2-step, %d threads): grew +%d full forgotten bytes (kept %d full bytes, %.2fs)\n",
           threads, grew_full_bytes, kept_full_bytes, wall_seconds() - t0);

    /* Phase 3b: Grow bit-by-bit on remaining kept RAM bytes (4-thread concrete 2-step). */
    int grew_partial_bits = 0;
    int partial_bytes = 0;
    if (bit_level) {
        for (uint32_t a = 0; a < RAM_SIZE; a++) {
            if (km.ram.b[a] != 0xFFu) continue;
            uint8_t orig = km.ram.b[a];
            for (int b = 0; b < 8; b++) {
                uint8_t bit = (uint8_t)(1u << b);
                km.ram.b[a] &= (uint8_t)~bit;
                ForceInfo fail;
                memset(&fail, 0, sizeof(fail));
                if (test_keep_mask_on_samples(&rom, samples, spads, spads_next, got_s, &km, false, max_exits_conc, &tcfg, &fail, threads)) {
                    grew_partial_bits++;
                } else {
                    km.ram.b[a] |= bit;
                    if (!has_force[a]) { forced[a] = fail; has_force[a] = 1u; }
                }
            }
            if (km.ram.b[a] != orig && km.ram.b[a] != 0x00u) partial_bytes++;
        }
        printf("Phase 3b (Grow bit-by-bit): forgot +%d individual bits across %d partially-kept bytes (%.2fs)\n",
               grew_partial_bits, partial_bytes, wall_seconds() - t0);
    }

    /* Phase 4: Full chained 17,845-step verification & repair (apply km at EVERY step boundary of the entire run!). */
    int chain_repairs = 0;
    StepConfig ccfg = step_config_default();
    ccfg.max_exits = 4u;
    ccfg.max_paths = 64u;
    ccfg.max_total_instrs = 200000ull;
    for (int round = 0; round < 256; round++) {
        if (wall_seconds() - t0 > 300.0) {
            printf("Phase 4 time budget reached at round %d (%.2fs)\n", round, wall_seconds() - t0);
            break;
        }
        uint32_t fail_step = 0;
        ForceInfo fail;
        memset(&fail, 0, sizeof(fail));
        if (test_keep_chained_run(&rom, &pf, pf.len, &km, &ccfg, &fail_step, &fail)) {
            printf("Phase 4 (Full chained %zu-step replay): PASSED 100%% with 0 give-ups, 0 unsafes, 1 exit/step (repairs=%d, %.2fs)!\n",
                   pf.len, chain_repairs, wall_seconds() - t0);
            break;
        }
        if (round < 20 || (round % 10) == 0) {
            printf("Phase 4 round %d: chained replay failed at step %u PC=$%04X op=$%02X %s exits=%u\n",
                   round, fail_step, fail.pc, fail.opcode,
                   fail.is_unsafe ? unsafe_reason_name((UnsafeReason)fail.reason) : giveup_reason_name((GiveUpReason)fail.reason),
                   fail.exits);
        }
        LiftState ls_f;
        lift_init(&lrom, &lcfg, &ls_f, NULL);
        for (uint32_t s = 0; s < fail_step; s++) {
            lift_step(&lrom, &lcfg, &ls_f, pf.frames[s].pad0, pf.frames[s].pad1, NULL);
        }
        uint16_t cand[RAM_SIZE];
        uint32_t n_cand = 0;
        for (uint32_t a = 0; a < RAM_SIZE; a++) {
            if (rbw_diag.ram_rbw[a] && km.ram.b[a] != 0xFFu) cand[n_cand++] = (uint16_t)a;
        }
        uint32_t lo = 0, hi = n_cand;
        PadFrame p_next = (fail_step + 1 < pf.len) ? pf.frames[fail_step + 1] : pf.frames[fail_step];
        ForceInfo fsingle;
        bool single_fails = !test_keep_mask_on_samples(&rom, &ls_f, &pf.frames[fail_step], &p_next, 1u, &km, false, 1u, &tcfg, &fsingle, 1);
        while (hi - lo > 1u) {
            uint32_t mid = lo + (hi - lo) / 2u;
            KeepMask probe = km;
            for (uint32_t k = 0; k < mid; k++) probe.ram.b[cand[k]] = 0xFFu;
            bool fixed = false;
            if (single_fails) {
                fixed = test_keep_mask_on_samples(&rom, &ls_f, &pf.frames[fail_step], &p_next, 1u, &probe, false, 1u, &tcfg, NULL, 1);
            } else {
                uint32_t fs2 = 0;
                fixed = test_keep_chained_run(&rom, &pf, (size_t)fail_step + 1u, &probe, &ccfg, &fs2, NULL);
            }
            if (fixed) hi = mid;
            else lo = mid;
        }
        if (lo < n_cand) {
            uint16_t cul = cand[lo];
            if (round < 20 || (round % 10) == 0) {
                printf("  Phase 4 repair: restoring $%04X (was keep=$%02X -> $FF)\n", cul, km.ram.b[cul]);
            }
            km.ram.b[cul] = 0xFFu;
            forced[cul] = fail;
            has_force[cul] = 1u;
            chain_repairs++;
        } else {
            break;
        }
    }

    /* Phase 5: Free-pad verification & binary-search repair across all sampled boundaries (all 16 bits unknown)! */
    int free_repairs = 0;
    if (test_free_pads) {
        ForceInfo fail;
        for (int round = 0; round < 128; round++) {
            memset(&fail, 0, sizeof(fail));
            if (test_keep_mask_on_samples(&rom, samples, spads, spads_next, got_s, &km, true, max_exits_free, &fcfg, &fail, threads)) {
                printf("Phase 5 (Free-pad verification): PASSED 100%% on all %u samples with all 16 controller bits unknown (max_exits <= %u, free_repairs=%d, %.2fs)!\n",
                       got_s, max_exits_free, free_repairs, wall_seconds() - t0);
                break;
            }
            printf("Phase 5 round %d: sample %u (step %u) failed PC=$%04X op=$%02X %s exits=%u\n",
                   round, fail.step_idx, ssteps[fail.step_idx], fail.pc, fail.opcode,
                   fail.is_unsafe ? unsafe_reason_name((UnsafeReason)fail.reason) : giveup_reason_name((GiveUpReason)fail.reason),
                   fail.exits);
            uint16_t cand[RAM_SIZE];
            uint32_t n_cand = 0;
            for (uint32_t a = 0; a < RAM_SIZE; a++) {
                if (rbw_diag.ram_rbw[a] && km.ram.b[a] != 0xFFu) cand[n_cand++] = (uint16_t)a;
            }
            uint32_t lo = 0, hi = n_cand;
            while (hi - lo > 1u) {
                uint32_t mid = lo + (hi - lo) / 2u;
                KeepMask probe = km;
                for (uint32_t k = 0; k < mid; k++) probe.ram.b[cand[k]] = 0xFFu;
                if (test_keep_mask_on_samples(&rom, &samples[fail.step_idx], &spads[fail.step_idx],
                                              &spads_next[fail.step_idx], 1u, &probe, true, max_exits_free, &fcfg, NULL, 1)) {
                    hi = mid;
                } else {
                    lo = mid;
                }
            }
            if (lo < n_cand) {
                uint16_t cul = cand[lo];
                printf("  Phase 5 repair: restoring $%04X (was keep=$%02X -> $FF)\n", cul, km.ram.b[cul]);
                km.ram.b[cul] = 0xFFu;
                forced[cul] = fail;
                has_force[cul] = 1u;
                free_repairs++;
            } else {
                break;
            }
        }
        /* Re-verify full chained run after any Phase 5 repairs (monotonic tightening, should always pass!). */
        if (free_repairs > 0) {
            uint32_t fs_chk = 0;
            bool ch_ok = test_keep_chained_run(&rom, &pf, pf.len, &km, &ccfg, &fs_chk, NULL);
            printf("Post-Phase-5 chained 17845-step check: %s (%.2fs)\n",
                   ch_ok ? "PASSED 100%" : "FAILED", wall_seconds() - t0);
        }
    }
    free_repairs += chain_repairs;

    /* Summary statistics */
    int full_forgot = 0, full_kept = 0, part_kept = 0, total_forgot_bits = 0;
    for (uint32_t a = 0; a < RAM_SIZE; a++) {
        if (km.ram.b[a] == 0x00u) { full_forgot++; total_forgot_bits += 8; }
        else if (km.ram.b[a] == 0xFFu) full_kept++;
        else { part_kept++; total_forgot_bits += __builtin_popcount((unsigned)(uint8_t)~km.ram.b[a]); }
    }
    printf("\n=== FORGET SET SUMMARY (%.2fs, seed_repairs=%d, free_repairs=%d) ===\n",
           wall_seconds() - t0, repaired_bytes, free_repairs);
    printf("RAM bytes: fully_forgotten=%d partially_forgotten=%d fully_kept=%d\n",
           full_forgot, part_kept, full_kept);
    printf("RAM bits:  forgotten=%d / 16384 (%.1f%%), kept=%d / 16384 (%.1f%%)\n",
           total_forgot_bits, 100.0 * total_forgot_bits / 16384.0,
           16384 - total_forgot_bits, 100.0 * (16384 - total_forgot_bits) / 16384.0);
    printf("Regs kept: A=$%02X X=$%02X Y=$%02X S=$%02X P=$%02X ports=%u\n",
           km.a, km.x, km.y, km.s, km.p, km.ports);

    print_byte_ranges("Fully forgotten RAM ranges", km.ram.b, 0x00u);
    print_byte_ranges("Fully kept RAM ranges", km.ram.b, 0xFFu);

    printf("\nPartially forgotten RAM bytes (addr: keep_mask):\n");
    for (uint32_t a = 0; a < RAM_SIZE; a++) {
        if (km.ram.b[a] != 0x00u && km.ram.b[a] != 0xFFu) {
            printf("  $%04X: keep=$%02X (forgot=$%02X) forced_by PC=$%04X op=$%02X %s\n",
                   a, km.ram.b[a], (uint8_t)~km.ram.b[a],
                   forced[a].pc, forced[a].opcode,
                   forced[a].is_unsafe ? unsafe_reason_name((UnsafeReason)forced[a].reason)
                                       : giveup_reason_name((GiveUpReason)forced[a].reason));
        }
    }

    printf("\nSample forcing instructions for kept RAM bytes (grouped by forcing PC):\n");
    /* Group kept bytes by forcing PC to show concisely what instructions force keeping them */
    typedef struct { uint16_t pc; uint8_t op; uint8_t is_u; uint8_t reason; int cnt; uint16_t ex[6]; } ForceGrp;
    ForceGrp grps[256];
    int n_grps = 0;
    for (uint32_t a = 0; a < RAM_SIZE; a++) {
        if (km.ram.b[a] == 0x00u || !has_force[a]) continue;
        int found = -1;
        for (int g = 0; g < n_grps; g++) {
            if (grps[g].pc == forced[a].pc && grps[g].reason == forced[a].reason && grps[g].is_u == forced[a].is_unsafe) {
                found = g; break;
            }
        }
        if (found < 0 && n_grps < 256) {
            found = n_grps++;
            grps[found].pc = forced[a].pc;
            grps[found].op = forced[a].opcode;
            grps[found].is_u = forced[a].is_unsafe;
            grps[found].reason = forced[a].reason;
            grps[found].cnt = 0;
        }
        if (found >= 0) {
            if (grps[found].cnt < 6) grps[found].ex[grps[found].cnt] = (uint16_t)a;
            grps[found].cnt++;
        }
    }
    /* Sort groups by cnt desc */
    for (int i = 0; i < n_grps; i++) {
        for (int j = i + 1; j < n_grps; j++) {
            if (grps[j].cnt > grps[i].cnt) { ForceGrp t = grps[i]; grps[i] = grps[j]; grps[j] = t; }
        }
    }
    for (int g = 0; g < n_grps && g < 40; g++) {
        printf("  PC=$%04X op=$%02X (%s:%s) forces %d bytes, e.g.",
               grps[g].pc, grps[g].op,
               grps[g].is_u ? "UNSAFE" : "GIVEUP",
               grps[g].is_u ? unsafe_reason_name((UnsafeReason)grps[g].reason)
                            : giveup_reason_name((GiveUpReason)grps[g].reason),
               grps[g].cnt);
        int show = grps[g].cnt < 6 ? grps[g].cnt : 6;
        for (int k = 0; k < show; k++) printf(" $%04X", grps[g].ex[k]);
        printf("\n");
    }

    if (out_keep_path) {
        if (keep_mask_save(out_keep_path, &km)) {
            printf("Saved KeepMask to %s (%zu bytes)\n", out_keep_path, sizeof(KeepMask));
        } else {
            fprintf(stderr, "Failed to save KeepMask to %s\n", out_keep_path);
        }
    }

    free(forced); free(has_force);
    free(samples); free(spads); free(spads_next); free(ssteps);
    free(pf.frames);
    return 0;
}

/* ---- Subcommand: probe-state (generic parameter-file perturbation probe) ---- */
/*
 * Spec file format: one probe case per line (# comments and blank lines ignored):
 *   LABEL STEP free|conc [top:ADDR] [set:ADDR=VAL] [join:ADDR=VAL]
 *                        [join-range:LO-HI=VAL] [join-step:STEP2] [chain:N]
 * Addresses and byte values are hexadecimal (0000..07FF and 00..FF).
 */
static bool advance_lift_to(const LiftRom *lrom, const LiftConfig *lcfg,
                            const PadFile *pf, uint32_t target, LiftState *out) {
    lift_init(lrom, lcfg, out, NULL);
    if (target > pf->len) return false;
    for (uint32_t s = 0; s < target; s++) {
        lift_step(lrom, lcfg, out, pf->frames[s].pad0, pf->frames[s].pad1, NULL);
    }
    return true;
}

static int cmd_probe_state(int argc, char **argv) {
    const char *rom_path = NULL;
    const char *step_pad_path = NULL;
    const char *spec_path = NULL;
    const char *watch_path = NULL;
    bool intra_join = false;
    for (int i = 0; i < argc; i++) {
        if (strcmp(argv[i], "--rom") == 0 && i + 1 < argc) rom_path = argv[++i];
        else if (strcmp(argv[i], "--step-pad") == 0 && i + 1 < argc) step_pad_path = argv[++i];
        else if (strcmp(argv[i], "--spec") == 0 && i + 1 < argc) spec_path = argv[++i];
        else if (strcmp(argv[i], "--watch") == 0 && i + 1 < argc) watch_path = argv[++i];
        else if (strcmp(argv[i], "--intra-join") == 0) intra_join = true;
    }
    if (!rom_path || !step_pad_path || !spec_path) {
        fprintf(stderr, "usage: lift_abs probe-state --rom ROM --step-pad PAD --spec FILE [--watch FILE]\n");
        return 2;
    }

    NromRom rom;
    LiftRom lrom;
    char err[256];
    if (!rom_load_file(rom_path, &rom, err, sizeof(err))) { fprintf(stderr, "rom: %s\n", err); return 1; }
    if (lift_load_rom(rom_path, &lrom, err, sizeof(err)) != 0) { fprintf(stderr, "exact rom: %s\n", err); return 1; }
    PadFile pf;
    if (!load_pad_file(step_pad_path, &pf)) { fprintf(stderr, "pad: %s\n", step_pad_path); return 1; }

    WatchList watch;
    memset(&watch, 0, sizeof(watch));
    if (watch_path && !watch_list_load(watch_path, &watch)) {
        fprintf(stderr, "watch: %s\n", watch_path);
        free(pf.frames);
        return 1;
    }

    FILE *sf = fopen(spec_path, "r");
    if (!sf) {
        fprintf(stderr, "spec: %s\n", spec_path);
        free(pf.frames);
        return 1;
    }

    LiftConfig lcfg = lift_default_config();
    StepConfig cfg = step_config_default();
    cfg.intra_join = intra_join;
    StepResult res;
    step_result_init(&res);

    char line[1024];
    while (fgets(line, sizeof(line), sf)) {
        char *p = line;
        while (*p == ' ' || *p == '\t') p++;
        if (*p == '\0' || *p == '\n' || *p == '\r' || *p == '#') continue;

        char *toks[64];
        int nt = 0;
        for (char *t = strtok(p, " \t\r\n"); t && nt < 64; t = strtok(NULL, " \t\r\n")) {
            toks[nt++] = t;
        }
        if (nt < 3) continue;

        const char *label = toks[0];
        uint32_t step_idx = (uint32_t)strtoul(toks[1], NULL, 10);
        bool free_pads = (strcmp(toks[2], "free") == 0);
        uint32_t chain_n = 1u;

        LiftState lst;
        if (!advance_lift_to(&lrom, &lcfg, &pf, step_idx, &lst)) {
            fprintf(stderr, "probe-state %s: step %u out of range\n", label, step_idx);
            continue;
        }
        AbsState st;
        lift_to_abs(&lst, &st);

        for (int ti = 3; ti < nt; ti++) {
            unsigned a = 0, b = 0, v = 0;
            if (sscanf(toks[ti], "top:%x", &a) == 1 && a < RAM_SIZE) {
                state_ram_set(&st, (uint16_t)a, ab_top());
            } else if (sscanf(toks[ti], "set:%x=%x", &a, &v) == 2 && a < RAM_SIZE) {
                state_ram_set(&st, (uint16_t)a, ab_const((uint8_t)v));
            } else if (sscanf(toks[ti], "join:%x=%x", &a, &v) == 2 && a < RAM_SIZE) {
                state_ram_set(&st, (uint16_t)a, ab_join(state_ram_get(&st, (uint16_t)a), ab_const((uint8_t)v)));
            } else if (sscanf(toks[ti], "join-range:%x-%x=%x", &a, &b, &v) == 3 &&
                       a <= b && b < RAM_SIZE) {
                for (unsigned k = a; k <= b; k++) {
                    state_ram_set(&st, (uint16_t)k, ab_join(state_ram_get(&st, (uint16_t)k), ab_const((uint8_t)v)));
                }
            } else if (sscanf(toks[ti], "join-step:%u", &a) == 1) {
                LiftState lst2;
                if (advance_lift_to(&lrom, &lcfg, &pf, a, &lst2)) {
                    AbsState st2, jst;
                    lift_to_abs(&lst2, &st2);
                    state_join(&jst, &st, &st2);
                    st = jst;
                }
            } else if (sscanf(toks[ti], "chain:%u", &a) == 1 && a >= 1u) {
                chain_n = a;
            }
        }

        AbsState cur = st;
        uint32_t done_steps = 0u;
        for (uint32_t k = 0; k < chain_n; k++) {
            uint32_t s = step_idx + k;
            Ab p0 = (free_pads || s >= pf.len) ? ab_top() : ab_const(pf.frames[s].pad0);
            Ab p1 = (free_pads || s >= pf.len) ? ab_top() : ab_const(pf.frames[s].pad1);
            abs_step_nmi(&rom, &cur, p0, p1, NULL, &cfg, &res, NULL);
            done_steps = k + 1u;
            if (res.has_unsafe || res.gave_up || res.n_exits == 0u) break;
            cur = res.exits[0];
        }

        printf("PROBE %-32s step=%u+%u -> exits=%u gave_up=%d(%s) unsafe=%d(%s) pc=$%04X op=$%02X src=$%04X",
               label, step_idx, done_steps, res.n_exits,
               res.gave_up, giveup_reason_name(res.giveup_reason),
               res.has_unsafe, unsafe_reason_name(res.unsafe_reason),
               res.has_unsafe ? res.unsafe_pc : res.giveup_pc,
               res.has_unsafe ? res.unsafe_opcode : res.giveup_opcode,
               res.giveup_src_addr);
        if (!res.gave_up && !res.has_unsafe && res.n_exits > 0u && watch.len > 0u) {
            printf(" [");
            watch_list_print_abs(&watch, &res.exits[0]);
            printf(" ]");
        }
        printf("\n");
    }

    fclose(sf);
    step_result_free(&res);
    free(pf.frames);
    return 0;
}

/* ---- Subcommand: diff-pad (differential check: concrete pads covered by unknown pads) ---- */
typedef struct {
    const NromRom  *rom;
    const AbsState *bases;
    uint32_t        n_bases;
    const GoalSpec *goal;
    StepConfig      abs_cfg;
    bool            all_p1;
    bool            verbose;
    uint32_t        pad_samples;
    uint64_t        seed;
    uint32_t        tid;
    uint32_t        n_threads;
    /* outputs */
    uint64_t        bases_done;
    uint64_t        checks_done;
    uint64_t        abs_unsafes;
    uint64_t        abs_giveups;
    uint64_t        conc_unsafes;
    int             failed;
    char            fail_msg[512];
} DiffPadWorker;

static void *diff_pad_worker_fn(void *arg) {
    DiffPadWorker *w = (DiffPadWorker *)arg;
    StepConfig cfg = w->abs_cfg;
    cfg.goal = w->goal;
    StepConfig conc_cfg = step_config_default();
    conc_cfg.goal = w->goal;

    StepResult abs_res, conc_res;
    step_result_init(&abs_res);
    step_result_init(&conc_res);
    Rng rng;
    rng_seed(&rng, w->seed);

    for (uint32_t bi = w->tid; bi < w->n_bases && !w->failed; bi += w->n_threads) {
        const AbsState *base = &w->bases[bi];
        if (base->is_top) continue;

        abs_step_nmi(w->rom, base, ab_top(), ab_top(), NULL, &cfg, &abs_res, NULL);
        w->bases_done++;
        if (abs_res.has_unsafe) {
            w->abs_unsafes++;
            if (w->verbose) {
                printf("DIFF_PAD_ABS_UNSAFE base=%u reason=%s(%s) pc=$%04X op=$%02X val=$%02X mask=$%02X\n",
                       bi, unsafe_reason_name(abs_res.unsafe_reason),
                       side_cond_name(abs_res.side_cond_err),
                       abs_res.unsafe_pc, abs_res.unsafe_opcode,
                       abs_res.unsafe_val, abs_res.unsafe_mask);
            }
        }
        if (abs_res.gave_up) w->abs_giveups++;

        uint32_t n_pads = w->all_p1 ? 256u : w->pad_samples;
        for (uint32_t pi = 0; pi < n_pads && !w->failed; pi++) {
            uint8_t p0, p1;
            if (w->all_p1) {
                p0 = (uint8_t)pi;
                p1 = 0u;
            } else {
                if (pi == 0u)      { p0 = 0x00u; p1 = 0x00u; }
                else if (pi == 1u) { p0 = 0x08u; p1 = 0x00u; }
                else if (pi == 2u) { p0 = 0x00u; p1 = 0x08u; }
                else if (pi == 3u) { p0 = 0xFFu; p1 = 0xFFu; }
                else {
                    uint64_t r = rng_next(&rng);
                    p0 = (uint8_t)(r & 0xFFu);
                    p1 = (uint8_t)((r >> 8) & 0xFFu);
                }
            }
            /* When base is an abstract member (from --cert), sample a concrete state
             * s in gamma(base) so we test true soundness: step(s, p0, p1) <= step(base, Top, Top).
             * (When base is already concrete, conc_in == *base identically.) */
            AbsState conc_in = *base;
            if (!ab_is_known(base->a)) conc_in.a = ab_const(sample_from_ab(base->a, &rng));
            if (!ab_is_known(base->x)) conc_in.x = ab_const(sample_from_ab(base->x, &rng));
            if (!ab_is_known(base->y)) conc_in.y = ab_const(sample_from_ab(base->y, &rng));
            if (!ab_is_known(base->s)) conc_in.s = ab_const(sample_from_ab(base->s, &rng));
            if (!ab_is_known(base->p)) conc_in.p = ab_const((uint8_t)((sample_from_ab(base->p, &rng) | 0x20u) & ~0x10u));
            if (!ab_is_known(base->shift[0])) conc_in.shift[0] = ab_const(sample_from_ab(base->shift[0], &rng));
            if (!ab_is_known(base->shift[1])) conc_in.shift[1] = ab_const(sample_from_ab(base->shift[1], &rng));
            if (conc_in.strobe == AF_UNK) conc_in.strobe = (rng_next(&rng) & 1u) ? AF_1 : AF_0;
            for (uint32_t r = 0; r < RAM_SIZE; r++) {
                Ab b = state_ram_get(base, (uint16_t)r);
                if (!ab_is_known(b)) {
                    state_ram_set(&conc_in, (uint16_t)r, ab_const(sample_from_ab(b, &rng)));
                }
            }
            abs_step_nmi(w->rom, &conc_in, ab_const(p0), ab_const(p1), NULL, &conc_cfg, &conc_res, NULL);
            w->checks_done++;
            if (conc_res.has_unsafe) w->conc_unsafes++;

            if (abs_res.gave_up || abs_res.has_unsafe) {
                /* Abstract step already rejected (unsafe or universal Top). */
                continue;
            }
            if (conc_res.has_unsafe) {
                w->failed = 1;
                snprintf(w->fail_msg, sizeof(w->fail_msg),
                         "base=%u pad=(%02X,%02X): concrete unsafe (%s/%s pc=$%04X) NOT covered by abstract (Top,Top)",
                         bi, p0, p1, unsafe_reason_name(conc_res.unsafe_reason),
                         side_cond_name(conc_res.side_cond_err), conc_res.unsafe_pc);
                break;
            }
            if (conc_res.gave_up) {
                continue;
            }
            if (w->goal && conc_res.may_hit_goal_mid_step && !abs_res.may_hit_goal_mid_step) {
                w->failed = 1;
                snprintf(w->fail_msg, sizeof(w->fail_msg),
                         "base=%u pad=(%02X,%02X): concrete mid-step goal NOT covered by abstract (Top,Top)",
                         bi, p0, p1);
                break;
            }
            for (uint32_t e = 0; e < conc_res.n_exits; e++) {
                bool cov = false;
                for (uint32_t a = 0; a < abs_res.n_exits; a++) {
                    if (state_subset(&conc_res.exits[e], &abs_res.exits[a])) {
                        cov = true;
                        break;
                    }
                }
                if (!cov) {
                    w->failed = 1;
                    snprintf(w->fail_msg, sizeof(w->fail_msg),
                             "base=%u pad=(%02X,%02X): concrete exit %u (pc=$%04X) NOT covered by %u abstract exits",
                             bi, p0, p1, e, conc_res.exits[e].pc, abs_res.n_exits);
                    break;
                }
            }
        }
    }
    step_result_free(&abs_res);
    step_result_free(&conc_res);
    return NULL;
}

static int cmd_diff_pad(int argc, char **argv) {
    const char *rom_path = NULL;
    const char *step_pad_path = NULL;
    const char *cert_path = NULL;
    bool from_reset = false;
    bool all_p1 = false;
    bool verbose = false;
    uint32_t sample_steps = 500u;
    uint32_t sample_members = 500u;
    uint32_t pad_samples = 16u;
    uint32_t n_threads = 1u;
    uint64_t seed = 0xD1FF005Au;
    GoalSpec goal;
    memset(&goal, 0, sizeof(goal));

    for (int i = 0; i < argc; i++) {
        if (strcmp(argv[i], "--rom") == 0 && i + 1 < argc) rom_path = argv[++i];
        else if (strcmp(argv[i], "--step-pad") == 0 && i + 1 < argc) step_pad_path = argv[++i];
        else if (strcmp(argv[i], "--cert") == 0 && i + 1 < argc) cert_path = argv[++i];
        else if (strcmp(argv[i], "--from-reset") == 0) from_reset = true;
        else if (strcmp(argv[i], "--all-p1") == 0) all_p1 = true;
        else if (strcmp(argv[i], "--verbose") == 0) verbose = true;
        else if (strcmp(argv[i], "--sample-steps") == 0 && i + 1 < argc) sample_steps = (uint32_t)strtoul(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--sample-members") == 0 && i + 1 < argc) sample_members = (uint32_t)strtoul(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--pad-samples") == 0 && i + 1 < argc) pad_samples = (uint32_t)strtoul(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--threads") == 0 && i + 1 < argc) n_threads = (uint32_t)strtoul(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--seed") == 0 && i + 1 < argc) seed = strtoull(argv[++i], NULL, 0);
        else if (strcmp(argv[i], "--goal") == 0 && i + 1 < argc) {
            if (goal.n_clauses < GOAL_MAX_CLAUSES) {
                if (!cert_parse_goal_clause(argv[++i], &goal.clauses[goal.n_clauses])) {
                    fprintf(stderr, "bad --goal: %s\n", argv[i]); return 2;
                }
                goal.n_clauses++;
            } else { i++; }
        }
    }
    if (!rom_path || (!from_reset && !step_pad_path && !cert_path)) {
        fprintf(stderr, "usage: lift_abs diff-pad --rom ROM [--from-reset] [--step-pad PAD --sample-steps N] [--cert CERT --sample-members N] [--all-p1|--pad-samples K] [--threads T]\n");
        return 2;
    }
    if (n_threads < 1u) n_threads = 1u;
    if (n_threads > 4u) n_threads = 4u;

    NromRom rom;
    char err[256];
    if (!rom_load_file(rom_path, &rom, err, sizeof(err))) { fprintf(stderr, "rom: %s\n", err); return 1; }

    AbsState *bases = NULL;
    uint32_t n_bases = 0u, cap_bases = 0u;
    #define PUSH_BASE(ST) do { \
        if (n_bases >= cap_bases) { \
            uint32_t nc = cap_bases ? cap_bases * 2u : 256u; \
            AbsState *nb = (AbsState *)realloc(bases, (size_t)nc * sizeof(AbsState)); \
            if (!nb) { fprintf(stderr, "oom\n"); free(bases); return 1; } \
            bases = nb; cap_bases = nc; \
        } \
        bases[n_bases++] = (ST); \
    } while (0)

    if (from_reset) {
        StepConfig cfg = step_config_default();
        StepResult rres;
        step_result_init(&rres);
        if (!abs_run_reset(&rom, 0x00u, &cfg, &rres, NULL, NULL)) {
            fprintf(stderr, "diff-pad: reset failed\n");
            step_result_free(&rres);
            free(bases);
            return 1;
        }
        for (uint32_t e = 0; e < rres.n_exits; e++) PUSH_BASE(rres.exits[e]);
        step_result_free(&rres);
    }

    if (step_pad_path) {
        LiftRom lrom;
        if (lift_load_rom(rom_path, &lrom, err, sizeof(err)) != 0) {
            fprintf(stderr, "exact rom: %s\n", err); free(bases); return 1;
        }
        PadFile pf;
        if (!load_pad_file(step_pad_path, &pf)) {
            fprintf(stderr, "pad: %s\n", step_pad_path); free(bases); return 1;
        }
        LiftConfig lcfg = lift_default_config();
        LiftState lst;
        if (lift_init(&lrom, &lcfg, &lst, NULL) != LIFT_OK) {
            fprintf(stderr, "exact init failed\n"); free(pf.frames); free(bases); return 1;
        }
        uint32_t total = (uint32_t)pf.len;
        uint32_t stride = (sample_steps > 0u && total > sample_steps) ? (total / sample_steps) : 1u;
        uint32_t added = 0u;
        for (uint32_t s = 0; s < total; s++) {
            if ((s % stride) == 0u && (sample_steps == 0u || added < sample_steps)) {
                AbsState st;
                lift_to_abs(&lst, &st);
                PUSH_BASE(st);
                added++;
            }
            if (lift_step(&lrom, &lcfg, &lst, pf.frames[s].pad0, pf.frames[s].pad1, NULL) != LIFT_OK) break;
        }
        free(pf.frames);
    }

    StepConfig abs_cfg = step_config_default();
    if (cert_path) {
        AbsCertHeader hdr;
        AbsCertRecord *recs = NULL;
        if (!cert_read_file(cert_path, &hdr, &recs, err, sizeof(err))) {
            fprintf(stderr, "cert: %s\n", err); free(bases); return 1;
        }
        abs_cfg.read_limit = hdr.read_limit;
        abs_cfg.write_limit = hdr.write_limit;
        abs_cfg.jump_limit = hdr.jump_limit;
        abs_cfg.max_paths = hdr.max_paths;
        abs_cfg.max_instrs = hdr.max_instrs;
        abs_cfg.max_exits = hdr.max_exits;
        abs_cfg.max_total_instrs = hdr.max_total_instrs;
        abs_cfg.intra_join = (hdr.intra_join != 0u);
        abs_cfg.join_key = hdr.join_key;
        uint32_t stride = (sample_members > 0u && hdr.n_members > sample_members)
                        ? (hdr.n_members / sample_members) : 1u;
        uint32_t added = 0u;
        for (uint32_t i = 0; i < hdr.n_members; i += stride) {
            if (recs[i].state.is_top) continue;
            if (sample_members > 0u && added >= sample_members) break;
            PUSH_BASE(recs[i].state);
            added++;
        }
        free(recs);
    }
    #undef PUSH_BASE

    double t0 = wall_seconds();
    DiffPadWorker ws[4];
    pthread_t ths[4];
    for (uint32_t t = 0; t < n_threads; t++) {
        memset(&ws[t], 0, sizeof(ws[t]));
        ws[t].rom = &rom;
        ws[t].bases = bases;
        ws[t].n_bases = n_bases;
        ws[t].goal = goal.n_clauses > 0u ? &goal : NULL;
        ws[t].abs_cfg = abs_cfg;
        ws[t].all_p1 = all_p1;
        ws[t].verbose = verbose;
        ws[t].pad_samples = pad_samples;
        ws[t].seed = seed ^ (0x9E3779B97F4A7C15ull * (uint64_t)(t + 1u));
        ws[t].tid = t;
        ws[t].n_threads = n_threads;
    }
    if (n_threads == 1u) {
        diff_pad_worker_fn(&ws[0]);
    } else {
        for (uint32_t t = 0; t < n_threads; t++) pthread_create(&ths[t], NULL, diff_pad_worker_fn, &ws[t]);
        for (uint32_t t = 0; t < n_threads; t++) pthread_join(ths[t], NULL);
    }
    double dt = wall_seconds() - t0;

    uint64_t tot_bases = 0, tot_checks = 0, tot_au = 0, tot_ag = 0, tot_cu = 0;
    int any_fail = 0;
    for (uint32_t t = 0; t < n_threads; t++) {
        tot_bases += ws[t].bases_done;
        tot_checks += ws[t].checks_done;
        tot_au += ws[t].abs_unsafes;
        tot_ag += ws[t].abs_giveups;
        tot_cu += ws[t].conc_unsafes;
        if (ws[t].failed) {
            any_fail = 1;
            fprintf(stderr, "DIFF_PAD_FAIL: %s\n", ws[t].fail_msg);
        }
    }
    free(bases);
    if (any_fail) return 1;
    printf("DIFF_PAD_OK bases=%llu checks=%llu fails=0 abs_unsafes=%llu abs_giveups=%llu conc_unsafes=%llu time=%.3fs\n",
           (unsigned long long)tot_bases, (unsigned long long)tot_checks,
           (unsigned long long)tot_au, (unsigned long long)tot_ag,
           (unsigned long long)tot_cu, dt);
    return 0;
}

int main(int argc, char **argv) {
    setvbuf(stdout, NULL, _IOLBF, 0);
    if (argc < 2) {
        fprintf(stderr, "usage: lift_abs <test-ops|replay-exact|prop-test|diff-pad|branch-sweep|forget-find|gen-cert|part-cert|close-region|bfs-abs|probe-state> [args...]\n");
        return 2;
    }
    if (strcmp(argv[1], "test-ops") == 0)        return cmd_test_ops();
    if (strcmp(argv[1], "replay-exact") == 0)    return cmd_replay_exact(argc - 2, argv + 2);
    if (strcmp(argv[1], "prop-test") == 0)       return cmd_prop_test(argc - 2, argv + 2);
    if (strcmp(argv[1], "diff-pad") == 0)        return cmd_diff_pad(argc - 2, argv + 2);
    if (strcmp(argv[1], "branch-sweep") == 0)    return cmd_branch_sweep(argc - 2, argv + 2);
    if (strcmp(argv[1], "forget-find") == 0)     return cmd_forget_find(argc - 2, argv + 2);
    if (strcmp(argv[1], "gen-cert") == 0)        return cmd_gen_cert(argc - 2, argv + 2);
    if (strcmp(argv[1], "part-cert") == 0)       return cmd_part_cert(argc - 2, argv + 2);
    if (strcmp(argv[1], "close-region") == 0)    return cmd_close_region(argc - 2, argv + 2);
    if (strcmp(argv[1], "bfs-abs") == 0)         return cmd_bfs_abs(argc - 2, argv + 2);
    if (strcmp(argv[1], "probe-state") == 0)     return cmd_probe_state(argc - 2, argv + 2);
    fprintf(stderr, "unknown subcommand: %s\n", argv[1]);
    return 2;
}
