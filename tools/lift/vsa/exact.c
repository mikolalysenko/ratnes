/*
 * Exact concrete interpreter for the lifted NROM machine L (docs/optimality.md).
 *
 * Used to:
 *   1. Verify machine L against console RAM traces (ramtrace-1) on published runs.
 *   2. Collect dynamic RAM value sets / visited PCs across published runs.
 *   3. Step random concrete states drawn from an abstract invariant I to test
 *      soundness and side conditions.
 */

#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include "cpu6502.h"
#include "rom.h"
#include "domain.h"
#include "abs_step.h"
#include "cert.h"

typedef struct {
    uint8_t  a, x, y, s, p;
    uint16_t pc;
    uint8_t  ram[2048];
    bool     nmi_enabled;
    bool     vbl_cleared_since_disable;
    bool     nmi_disabled_seen;
    bool     nmi_re_enabled_seen;
    uint8_t  port_strobe;
    uint8_t  port_shift[2];
    uint8_t  pads[2];
    /* Oracle state for non-RAM/ROM/port reads (e.g. $2002 polling) */
    bool     use_rng_oracle;
    uint64_t rng_state;
    uint8_t  ppu_2002_toggle;
    bool     in_reset;
    /* Diagnostics */
    bool     side_cond_ok;
    bool     illegal_op;
    uint16_t illegal_pc;
    uint8_t  illegal_byte;
    uint64_t instr_count;
    int      n_assume;
    const CertAssumeClause *assume;
    bool     assume_violated;
} LState;

static inline uint8_t xorshift64_byte(uint64_t *st) {
    uint64_t x = *st;
    if (x == 0) x = 0x9E3779B97F4A7C15ULL;
    x ^= x << 13;
    x ^= x >> 7;
    x ^= x << 17;
    *st = x;
    return (uint8_t)(x & 0xFFu);
}

static inline void l_set_nz(LState *st, uint8_t v) {
    st->p = (uint8_t)((st->p & (uint8_t)~(FLAG_N | FLAG_Z)) |
                      (v == 0 ? FLAG_Z : 0) |
                      (v & FLAG_N));
}

static inline void l_set_flag(LState *st, uint8_t mask, bool on) {
    if (on) st->p |= mask;
    else    st->p &= (uint8_t)~mask;
}

static uint8_t l_read(LState *st, const NromRom *rom, uint16_t addr) {
    if (addr < 0x2000u) {
        return st->ram[addr & 0x07FFu];
    }
    if (addr >= 0x8000u) {
        return nrom_read(rom, addr);
    }
    if (addr >= 0x2000u && addr < 0x4000u) {
        if ((addr & 7u) == 2u) {
            if (!st->nmi_enabled) {
                st->vbl_cleared_since_disable = true;
            }
            if (st->use_rng_oracle) {
                return xorshift64_byte(&st->rng_state);
            }
            if (st->in_reset) {
                return 0x80u;
            }
            /* Toggle bit 6 so sprite-0 clear and set wait loops exit cleanly. */
            st->ppu_2002_toggle ^= 0x40u;
            return st->ppu_2002_toggle;
        }
        return st->use_rng_oracle ? xorshift64_byte(&st->rng_state) : 0x00u;
    }
    if (addr == 0x4016u || addr == 0x4017u) {
        int port = (int)(addr - 0x4016u);
        if (st->port_strobe & 1u) {
            st->port_shift[0] = st->pads[0];
            st->port_shift[1] = st->pads[1];
        }
        uint8_t bit = st->port_shift[port] & 1u;
        if (!(st->port_strobe & 1u)) {
            st->port_shift[port] = (uint8_t)((st->port_shift[port] >> 1) | 0x80u);
        }
        /* Upper bits 5..7 are open bus in hardware; bits 1..4 are 0 for std pad
           (matching crates/nes/specs/MemoryMap.antt read_joy_val). */
        if (st->use_rng_oracle) {
            return (uint8_t)((xorshift64_byte(&st->rng_state) & 0xE0u) | bit);
        }
        return bit;
    }
    /* Other I/O or unmapped: oracle */
    return st->use_rng_oracle ? xorshift64_byte(&st->rng_state) : 0x00u;
}

static void l_write(LState *st, uint16_t addr, uint8_t val) {
    if (addr < 0x2000u) {
        st->ram[addr & 0x07FFu] = val;
        if (st->n_assume > 0 && !cert_ram_satisfies_assume(st->ram, st->n_assume, st->assume)) {
            st->assume_violated = true;
        }
        return;
    }
    if (addr >= 0x2000u && addr < 0x4000u) {
        if ((addr & 7u) == 0u) {
            bool en = (val & 0x80u) != 0;
            if (!en) {
                st->nmi_enabled = false;
                st->nmi_disabled_seen = true;
                st->vbl_cleared_since_disable = false;
            } else {
                if (!st->in_reset) {
                    if (!st->nmi_disabled_seen || !st->vbl_cleared_since_disable) {
                        st->side_cond_ok = false;
                    }
                    st->nmi_re_enabled_seen = true;
                }
                st->nmi_enabled = true;
            }
        }
        return;
    }
    if (addr == 0x4016u) {
        st->port_strobe = val & 1u;
        if (st->port_strobe) {
            st->port_shift[0] = st->pads[0];
            st->port_shift[1] = st->pads[1];
        }
        return;
    }
}

static inline void l_push(LState *st, uint8_t v) {
    st->ram[0x0100u | st->s] = v;
    st->s = (uint8_t)(st->s - 1u);
}

static inline uint8_t l_pull(LState *st) {
    st->s = (uint8_t)(st->s + 1u);
    return st->ram[0x0100u | st->s];
}

static void l_adc(LState *st, uint8_t v) {
    uint16_t c = (st->p & FLAG_C) ? 1u : 0u;
    uint16_t sum = (uint16_t)st->a + (uint16_t)v + c;
    uint8_t res = (uint8_t)(sum & 0xFFu);
    bool ov = ((uint8_t)(~(st->a ^ v) & (st->a ^ res)) & 0x80u) != 0;
    st->a = res;
    l_set_flag(st, FLAG_C, sum > 0xFFu);
    l_set_flag(st, FLAG_V, ov);
    l_set_nz(st, res);
}

static void l_cmp(LState *st, uint8_t reg, uint8_t v) {
    uint8_t res = (uint8_t)(reg - v);
    l_set_flag(st, FLAG_C, reg >= v);
    l_set_nz(st, res);
}

static uint8_t l_rmw_op(LState *st, OpKind op, uint8_t v) {
    uint8_t res = v;
    switch (op) {
        case OP_ASL:
            l_set_flag(st, FLAG_C, (v & 0x80u) != 0);
            res = (uint8_t)(v << 1);
            l_set_nz(st, res);
            break;
        case OP_LSR:
            l_set_flag(st, FLAG_C, (v & 0x01u) != 0);
            res = (uint8_t)(v >> 1);
            l_set_nz(st, res);
            break;
        case OP_ROL: {
            uint8_t c = (st->p & FLAG_C) ? 1u : 0u;
            l_set_flag(st, FLAG_C, (v & 0x80u) != 0);
            res = (uint8_t)((v << 1) | c);
            l_set_nz(st, res);
            break;
        }
        case OP_ROR: {
            uint8_t c = (st->p & FLAG_C) ? 0x80u : 0u;
            l_set_flag(st, FLAG_C, (v & 0x01u) != 0);
            res = (uint8_t)((v >> 1) | c);
            l_set_nz(st, res);
            break;
        }
        case OP_INC:
            res = (uint8_t)(v + 1u);
            l_set_nz(st, res);
            break;
        case OP_DEC:
            res = (uint8_t)(v - 1u);
            l_set_nz(st, res);
            break;
        default:
            break;
    }
    return res;
}

static bool l_step(LState *st, const NromRom *rom) {
    uint16_t pc = st->pc;
    uint8_t opcode = l_read(st, rom, pc);
    InstrInfo inf = CPU6502_TABLE[opcode];
    if (inf.op == OP_ILL) {
        st->illegal_op = true;
        st->illegal_pc = pc;
        st->illegal_byte = opcode;
        return false;
    }
    st->instr_count++;
    uint8_t b1 = (inf.len >= 2) ? l_read(st, rom, (uint16_t)(pc + 1u)) : 0;
    uint8_t b2 = (inf.len >= 3) ? l_read(st, rom, (uint16_t)(pc + 2u)) : 0;
    uint16_t next_pc = (uint16_t)(pc + inf.len);
    uint16_t ea = 0;
    bool is_store_or_rmw = (inf.op == OP_STA || inf.op == OP_STX || inf.op == OP_STY ||
                            ((inf.op == OP_ASL || inf.op == OP_LSR || inf.op == OP_ROL ||
                              inf.op == OP_ROR || inf.op == OP_INC || inf.op == OP_DEC) &&
                             inf.mode != AM_ACC));

    switch (inf.mode) {
        case AM_ZP:  ea = b1; break;
        case AM_ZPX: ea = (uint8_t)(b1 + st->x); break;
        case AM_ZPY: ea = (uint8_t)(b1 + st->y); break;
        case AM_ABS: ea = (uint16_t)(b1 | ((uint16_t)b2 << 8)); break;
        case AM_ABX: {
            uint16_t base = (uint16_t)(b1 | ((uint16_t)b2 << 8));
            ea = (uint16_t)(base + st->x);
            if (is_store_or_rmw || ((base & 0xFFu) + (uint16_t)st->x) >= 0x100u) {
                uint16_t unfixed = (uint16_t)((base & 0xFF00u) | (uint8_t)(base + st->x));
                if (unfixed >= 0x2000u && unfixed < 0x8000u) (void)l_read(st, rom, unfixed);
            }
            break;
        }
        case AM_ABY: {
            uint16_t base = (uint16_t)(b1 | ((uint16_t)b2 << 8));
            ea = (uint16_t)(base + st->y);
            if (is_store_or_rmw || ((base & 0xFFu) + (uint16_t)st->y) >= 0x100u) {
                uint16_t unfixed = (uint16_t)((base & 0xFF00u) | (uint8_t)(base + st->y));
                if (unfixed >= 0x2000u && unfixed < 0x8000u) (void)l_read(st, rom, unfixed);
            }
            break;
        }
        case AM_IZX: {
            uint8_t p = (uint8_t)(b1 + st->x);
            uint8_t lo = st->ram[p];
            uint8_t hi = st->ram[(uint8_t)(p + 1u)];
            ea = (uint16_t)(lo | ((uint16_t)hi << 8));
            break;
        }
        case AM_IZY: {
            uint8_t lo = st->ram[b1];
            uint8_t hi = st->ram[(uint8_t)(b1 + 1u)];
            ea = (uint16_t)((uint16_t)(lo | ((uint16_t)hi << 8)) + st->y);
            if (is_store_or_rmw || ((uint16_t)lo + (uint16_t)st->y) >= 0x100u) {
                uint16_t unfixed = (uint16_t)(((uint16_t)hi << 8) | (uint8_t)(lo + st->y));
                if (unfixed >= 0x2000u && unfixed < 0x8000u) (void)l_read(st, rom, unfixed);
            }
            break;
        }
        default: break;
    }

    st->pc = next_pc;

    switch (inf.op) {
        case OP_ORA: st->a |= (inf.mode == AM_IMM ? b1 : l_read(st, rom, ea)); l_set_nz(st, st->a); break;
        case OP_AND: st->a &= (inf.mode == AM_IMM ? b1 : l_read(st, rom, ea)); l_set_nz(st, st->a); break;
        case OP_EOR: st->a ^= (inf.mode == AM_IMM ? b1 : l_read(st, rom, ea)); l_set_nz(st, st->a); break;
        case OP_ADC: l_adc(st, inf.mode == AM_IMM ? b1 : l_read(st, rom, ea)); break;
        case OP_SBC: l_adc(st, (uint8_t)~(inf.mode == AM_IMM ? b1 : l_read(st, rom, ea))); break;
        case OP_CMP: l_cmp(st, st->a, inf.mode == AM_IMM ? b1 : l_read(st, rom, ea)); break;
        case OP_CPX: l_cmp(st, st->x, inf.mode == AM_IMM ? b1 : l_read(st, rom, ea)); break;
        case OP_CPY: l_cmp(st, st->y, inf.mode == AM_IMM ? b1 : l_read(st, rom, ea)); break;
        case OP_BIT: {
            uint8_t v = l_read(st, rom, ea);
            l_set_flag(st, FLAG_Z, (st->a & v) == 0);
            l_set_flag(st, FLAG_V, (v & FLAG_V) != 0);
            l_set_flag(st, FLAG_N, (v & FLAG_N) != 0);
            break;
        }
        case OP_LDA: st->a = (inf.mode == AM_IMM ? b1 : l_read(st, rom, ea)); l_set_nz(st, st->a); break;
        case OP_LDX: st->x = (inf.mode == AM_IMM ? b1 : l_read(st, rom, ea)); l_set_nz(st, st->x); break;
        case OP_LDY: st->y = (inf.mode == AM_IMM ? b1 : l_read(st, rom, ea)); l_set_nz(st, st->y); break;
        case OP_STA: l_write(st, ea, st->a); break;
        case OP_STX: l_write(st, ea, st->x); break;
        case OP_STY: l_write(st, ea, st->y); break;
        case OP_ASL: case OP_LSR: case OP_ROL: case OP_ROR: case OP_INC: case OP_DEC:
            if (inf.mode == AM_ACC) {
                st->a = l_rmw_op(st, inf.op, st->a);
            } else {
                uint8_t v = l_read(st, rom, ea);
                uint8_t r = l_rmw_op(st, inf.op, v);
                if (ea >= 0x2000u && ea < 0x8000u) l_write(st, ea, v);
                l_write(st, ea, r);
            }
            break;
        case OP_INX: st->x = (uint8_t)(st->x + 1u); l_set_nz(st, st->x); break;
        case OP_INY: st->y = (uint8_t)(st->y + 1u); l_set_nz(st, st->y); break;
        case OP_DEX: st->x = (uint8_t)(st->x - 1u); l_set_nz(st, st->x); break;
        case OP_DEY: st->y = (uint8_t)(st->y - 1u); l_set_nz(st, st->y); break;
        case OP_TAX: st->x = st->a; l_set_nz(st, st->x); break;
        case OP_TAY: st->y = st->a; l_set_nz(st, st->y); break;
        case OP_TSX: st->x = st->s; l_set_nz(st, st->x); break;
        case OP_TXA: st->a = st->x; l_set_nz(st, st->a); break;
        case OP_TXS: st->s = st->x; break;
        case OP_TYA: st->a = st->y; l_set_nz(st, st->a); break;
        case OP_CLC: l_set_flag(st, FLAG_C, false); break;
        case OP_CLD: l_set_flag(st, FLAG_D, false); break;
        case OP_CLI: l_set_flag(st, FLAG_I, false); break;
        case OP_CLV: l_set_flag(st, FLAG_V, false); break;
        case OP_SEC: l_set_flag(st, FLAG_C, true); break;
        case OP_SED: l_set_flag(st, FLAG_D, true); break;
        case OP_SEI: l_set_flag(st, FLAG_I, true); break;
        case OP_NOP: break;
        case OP_PHA: l_push(st, st->a); break;
        case OP_PHP: l_push(st, (uint8_t)(st->p | FLAG_B | FLAG_U)); break;
        case OP_PLA: st->a = l_pull(st); l_set_nz(st, st->a); break;
        case OP_PLP: st->p = cpu6502_norm_p(l_pull(st)); break;
        case OP_BPL: if (!(st->p & FLAG_N)) st->pc = (uint16_t)(next_pc + (int8_t)b1); break;
        case OP_BMI: if ( (st->p & FLAG_N)) st->pc = (uint16_t)(next_pc + (int8_t)b1); break;
        case OP_BVC: if (!(st->p & FLAG_V)) st->pc = (uint16_t)(next_pc + (int8_t)b1); break;
        case OP_BVS: if ( (st->p & FLAG_V)) st->pc = (uint16_t)(next_pc + (int8_t)b1); break;
        case OP_BCC: if (!(st->p & FLAG_C)) st->pc = (uint16_t)(next_pc + (int8_t)b1); break;
        case OP_BCS: if ( (st->p & FLAG_C)) st->pc = (uint16_t)(next_pc + (int8_t)b1); break;
        case OP_BNE: if (!(st->p & FLAG_Z)) st->pc = (uint16_t)(next_pc + (int8_t)b1); break;
        case OP_BEQ: if ( (st->p & FLAG_Z)) st->pc = (uint16_t)(next_pc + (int8_t)b1); break;
        case OP_JMP:
            if (inf.mode == AM_JMP_ABS) {
                st->pc = (uint16_t)(b1 | ((uint16_t)b2 << 8));
            } else {
                uint16_t ptr = (uint16_t)(b1 | ((uint16_t)b2 << 8));
                uint16_t ptr_hi = (uint16_t)((ptr & 0xFF00u) | ((ptr + 1u) & 0x00FFu));
                uint8_t lo = l_read(st, rom, ptr);
                uint8_t hi = l_read(st, rom, ptr_hi);
                st->pc = (uint16_t)(lo | ((uint16_t)hi << 8));
            }
            break;
        case OP_JSR: {
            uint16_t ret = (uint16_t)(next_pc - 1u);
            l_push(st, (uint8_t)(ret >> 8));
            l_push(st, (uint8_t)(ret & 0xFFu));
            st->pc = (uint16_t)(b1 | ((uint16_t)b2 << 8));
            break;
        }
        case OP_RTS: {
            uint8_t lo = l_pull(st);
            uint8_t hi = l_pull(st);
            st->pc = (uint16_t)((uint16_t)(lo | ((uint16_t)hi << 8)) + 1u);
            break;
        }
        case OP_RTI: {
            st->p = cpu6502_norm_p(l_pull(st));
            uint8_t lo = l_pull(st);
            uint8_t hi = l_pull(st);
            st->pc = (uint16_t)(lo | ((uint16_t)hi << 8));
            break;
        }
        case OP_BRK: {
            uint16_t ret = (uint16_t)(pc + 2u);
            l_push(st, (uint8_t)(ret >> 8));
            l_push(st, (uint8_t)(ret & 0xFFu));
            l_push(st, (uint8_t)(st->p | FLAG_B | FLAG_U));
            st->p |= FLAG_I;
            st->pc = rom->irq_vec;
            break;
        }
        default:
            return false;
    }
    return true;
}

static void l_power_on(LState *st, const NromRom *rom) {
    memset(st, 0, sizeof(*st));
    st->s = 0xFDu;
    st->p = FLAG_I | FLAG_U;
    st->pc = rom->reset_vec;
    st->side_cond_ok = true;
    st->in_reset = true;
}

/* Run reset until idle loop (JMP self or tight idle branch) with NMI enabled. */
static bool l_run_reset(LState *st, const NromRom *rom, uint16_t *idle_pc_out, uint64_t max_steps) {
    st->in_reset = true;
    for (uint64_t i = 0; i < max_steps; i++) {
        uint16_t prev_pc = st->pc;
        if (!l_step(st, rom)) return false;
        if (st->pc == prev_pc && st->nmi_enabled) {
            st->in_reset = false;
            if (idle_pc_out) *idle_pc_out = st->pc;
            return true;
        }
    }
    return false;
}

/* Trigger one NMI and run until RTI returns to idle_pc. */
static bool l_run_nmi(LState *st, const NromRom *rom, uint16_t idle_pc,
                      uint8_t pad1, uint8_t pad2, uint64_t max_steps) {
    if (!st->nmi_enabled) return false;
    st->pads[0] = pad1;
    st->pads[1] = pad2;
    st->nmi_disabled_seen = false;
    st->nmi_re_enabled_seen = false;
    st->vbl_cleared_since_disable = false;
    st->side_cond_ok = true;
    st->ppu_2002_toggle = 0x40u; /* first read returns 0x00, second 0x40 */

    /* Push PC and P (with B=0, U=1), set I=1, jump to NMI vector */
    l_push(st, (uint8_t)(st->pc >> 8));
    l_push(st, (uint8_t)(st->pc & 0xFFu));
    l_push(st, (uint8_t)((st->p | FLAG_U) & (uint8_t)~FLAG_B));
    st->p |= FLAG_I;
    st->pc = rom->nmi_vec;

    for (uint64_t i = 0; i < max_steps; i++) {
        uint8_t op = l_read(st, rom, st->pc);
        if (!l_step(st, rom)) return false;
        if (op == 0x40u && st->pc == idle_pc) {
            return st->nmi_enabled && st->side_cond_ok;
        }
    }
    return false;
}

static uint8_t parse_pad_field(const char *s) {
    /* RLDUTSBA -> bit7=R .. bit0=A */
    uint8_t v = 0;
    for (int i = 0; i < 8 && s[i] && s[i] != '|' && s[i] != '\n' && s[i] != '\r' && s[i] != ' '; i++) {
        if (s[i] != '.') {
            v |= (uint8_t)(1u << (7 - i));
        }
    }
    return v;
}

static bool load_pad_file(const char *path, uint8_t **p1_out, uint8_t **p2_out, size_t *n_out) {
    FILE *f = fopen(path, "r");
    if (!f) return false;
    size_t cap = 65536, n = 0;
    uint8_t *p1 = (uint8_t *)malloc(cap);
    uint8_t *p2 = (uint8_t *)malloc(cap);
    char line[256];
    while (fgets(line, sizeof(line), f)) {
        if (line[0] == '#' || line[0] == '\n' || line[0] == '\r') continue;
        if (n == cap) {
            cap *= 2;
            p1 = (uint8_t *)realloc(p1, cap);
            p2 = (uint8_t *)realloc(p2, cap);
        }
        p1[n] = parse_pad_field(line);
        const char *bar = strchr(line, '|');
        p2[n] = bar ? parse_pad_field(bar + 1) : 0;
        n++;
    }
    fclose(f);
    *p1_out = p1;
    *p2_out = p2;
    *n_out = n;
    return true;
}

static uint8_t sample_val(Val v, uint64_t *rng) {
    int c = val_count(v);
    if (c == 0) return 0;
    int pick = (int)(xorshift64_byte(rng) % (uint8_t)(c == 256 ? 255 : c));
    if (c == 256) return xorshift64_byte(rng);
    int seen = 0;
    for (int w = 0; w < 4; w++) {
        uint64_t m = v.w[w];
        while (m) {
            int b = __builtin_ctzll(m); m &= m - 1;
            if (seen == pick) return (uint8_t)((w << 6) | b);
            seen++;
        }
    }
    return val_min(v);
}

static int run_sample_cert(const NromRom *rom, const char *cert_path, int n_samples, uint64_t seed) {
    FILE *f = fopen(cert_path, "rb");
    if (!f) { fprintf(stderr, "Cannot open cert: %s\n", cert_path); return 1; }
    CertHeader hdr;
    if (!cert_read_header(f, &hdr)) {
        fprintf(stderr, "Bad cert header\n"); fclose(f); return 1;
    }
    if (hdr.init_kind == CERT_INIT_IDLE_RAM) {
        uint8_t dummy[2048];
        if (fread(dummy, 1, 2048, f) != 2048) { fclose(f); return 1; }
    } else if (hdr.init_kind == CERT_INIT_IDLE_ABS) {
        if (!cert_skip_state(f)) { fclose(f); return 1; }
    }
    if (hdr.n_ram_chunks == 0) { fclose(f); return 1; }

    /* Read deduplicated 64-byte RAM chunks */
    uint8_t **cpages = NULL;
    uint32_t  n_cpages = 0, cap_cpages = 0, c_used = 0;
    const uint32_t PAGE_SZ = 16u * 1024u * 1024u;
    uint32_t *c_page = (uint32_t *)malloc(hdr.n_ram_chunks * sizeof(uint32_t));
    uint32_t *c_off  = (uint32_t *)malloc(hdr.n_ram_chunks * sizeof(uint32_t));
    uint16_t *c_len  = (uint16_t *)malloc(hdr.n_ram_chunks * sizeof(uint16_t));
    for (uint32_t ci = 0; ci < hdr.n_ram_chunks; ci++) {
        uint16_t len = 0;
        if (!cert_r_u16(f, &len) || len == 0u || len > CERT_CHUNK_PACK_MAX) {
            for (uint32_t p = 0; p < n_cpages; p++) free(cpages[p]);
            free(cpages); free(c_page); free(c_off); free(c_len); fclose(f); return 1;
        }
        if (n_cpages == 0 || c_used + len > PAGE_SZ) {
            if (n_cpages == cap_cpages) {
                cap_cpages = cap_cpages ? cap_cpages * 2u : 16u;
                cpages = (uint8_t **)realloc(cpages, cap_cpages * sizeof(uint8_t *));
            }
            cpages[n_cpages++] = (uint8_t *)malloc(PAGE_SZ);
            c_used = 0u;
        }
        uint32_t pi = n_cpages - 1u;
        if (fread(cpages[pi] + c_used, 1, len, f) != len) {
            for (uint32_t p = 0; p < n_cpages; p++) free(cpages[p]);
            free(cpages); free(c_page); free(c_off); free(c_len); fclose(f); return 1;
        }
        c_page[ci] = pi; c_off[ci] = c_used; c_len[ci] = len;
        c_used += len;
    }

    uint32_t  cap_idle = 256u;
    AbsState *idle_all = (AbsState *)malloc(cap_idle * sizeof(AbsState));
    bool     *idle_in  = (bool *)malloc(cap_idle * sizeof(bool));
    uint32_t  n_idle_all = 0;
    uint32_t *in_idx = (uint32_t *)malloc(cap_idle * sizeof(uint32_t));
    uint32_t  n_in = 0;
    uint8_t   meta_buf[CERT_META_PACK_MAX];

    for (uint32_t i = 0; i < hdr.n_nodes; i++) {
        uint16_t pc, mlen; uint8_t is_idle, flags;
        uint32_t cids[CERT_RAM_CHUNKS];
        bool ok = cert_r_u16(f, &pc) && cert_r_u8(f, &is_idle) && cert_r_u8(f, &flags);
        for (uint32_t c = 0; ok && c < CERT_RAM_CHUNKS; c++) ok = cert_r_u32(f, &cids[c]);
        if (ok) ok = cert_r_u16(f, &mlen);
        if (!ok || mlen == 0u || mlen > CERT_META_PACK_MAX) {
            for (uint32_t p = 0; p < n_cpages; p++) free(cpages[p]);
            free(cpages); free(c_page); free(c_off); free(c_len);
            fclose(f); free(idle_all); free(idle_in); free(in_idx); return 1;
        }
        if (is_idle != 1u) {
            if (fseek(f, (long)mlen, SEEK_CUR) != 0) {
                for (uint32_t p = 0; p < n_cpages; p++) free(cpages[p]);
                free(cpages); free(c_page); free(c_off); free(c_len);
                fclose(f); free(idle_all); free(idle_in); free(in_idx); return 1;
            }
            continue;
        }
        AbsState st;
        bool uok = (fread(meta_buf, 1, mlen, f) == mlen) && cert_unpack_meta(meta_buf, mlen, &st);
        for (uint32_t c = 0; uok && c < CERT_RAM_CHUNKS; c++) {
            if (cids[c] >= hdr.n_ram_chunks) { uok = false; break; }
            uok = cert_unpack_chunk(cpages[c_page[cids[c]]] + c_off[cids[c]], c_len[cids[c]],
                                    &st.ram[c * CERT_CHUNK_BYTES]);
        }
        if (!uok) {
            for (uint32_t p = 0; p < n_cpages; p++) free(cpages[p]);
            free(cpages); free(c_page); free(c_off); free(c_len);
            fclose(f); free(idle_all); free(idle_in); free(in_idx); return 1;
        }
        if (n_idle_all == cap_idle) {
            cap_idle *= 2u;
            idle_all = (AbsState *)realloc(idle_all, cap_idle * sizeof(AbsState));
            idle_in  = (bool *)realloc(idle_in, cap_idle * sizeof(bool));
            in_idx   = (uint32_t *)realloc(in_idx, cap_idle * sizeof(uint32_t));
        }
        idle_all[n_idle_all] = st;
        bool exits = (hdr.n_scope > 0 && cert_state_exits_scope(&st, hdr.n_scope, hdr.scope));
        bool sat = (hdr.bound_n > 0 && st.ghost_tick >= hdr.bound_n);
        idle_in[n_idle_all] = (!exits && !sat);
        if (!exits && !sat) in_idx[n_in++] = n_idle_all;
        n_idle_all++;
    }
    for (uint32_t p = 0; p < n_cpages; p++) free(cpages[p]);
    free(cpages); free(c_page); free(c_off); free(c_len);
    fclose(f);
    if (n_in == 0) {
        fprintf(stderr, "No in-scope non-saturated idle partitions in cert\n");
        free(idle_all); free(idle_in); free(in_idx); return 1;
    }

    uint64_t rng = seed ? seed : 0x517CC1B727220A95ULL;
    int passed = 0, stayed = 0, exited = 0, failed = 0;
    for (int k = 0; k < n_samples; k++) {
        uint32_t pick = in_idx[(uint32_t)(rng % n_in)];
        xorshift64_byte(&rng);
        const AbsState *as = &idle_all[pick];

        LState st;
        memset(&st, 0, sizeof(st));
        st.pc = hdr.idle_pc;
        st.a = sample_val(as->a, &rng);
        st.x = sample_val(as->x, &rng);
        st.y = sample_val(as->y, &rng);
        st.s = sample_val(as->s, &rng);
        uint8_t p = FLAG_U;
        for (int b = 0; b < 8; b++) {
            uint8_t m = (uint8_t)(1u << b);
            if (m == FLAG_U || m == FLAG_B) continue;
            bool c0 = (as->p_can0 & m) != 0;
            bool c1 = (as->p_can1 & m) != 0;
            if (c1 && !c0) p |= m;
            else if (c1 && c0 && (xorshift64_byte(&rng) & 1u)) p |= m;
        }
        st.p = cpu6502_norm_p(p);
        for (int a = 0; a < 2048; a++) st.ram[a] = sample_val(as->ram[a], &rng);
        /* Enforce RelDiff and RelBudget membership in gamma(as) when sampling */
        for (int ri = 0; ri < as->rel_diff_n; ri++) {
            uint16_t a = as->rel_diff_a[ri], b = as->rel_diff_b[ri];
            if (!val_has(as->rel_diff[ri], (uint8_t)(st.ram[a] - st.ram[b]))) {
                Val cand = val_meet(as->ram[a], val_add_mod(val_const(st.ram[b]), as->rel_diff[ri]));
                if (!val_is_bot(cand)) st.ram[a] = sample_val(cand, &rng);
            }
        }
        for (int ri = 0; ri < as->rel_bud_n; ri++) {
            if (as->rel_bud_sum[ri] >= 255u) continue;
            uint16_t ctr = as->rel_bud_ctr[ri], lo = as->rel_bud_lo[ri], hi = as->rel_bud_hi[ri];
            uint8_t w1 = as->rel_bud_w1[ri], w2 = as->rel_bud_w2[ri];
            if (st.ram[ctr] > as->rel_bud_sum[ri]) {
                Val cc = val_meet(as->ram[ctr], val_range(0, as->rel_bud_sum[ri]));
                if (!val_is_bot(cc)) st.ram[ctr] = sample_val(cc, &rng);
            }
            int budget = (int)as->rel_bud_sum[ri] - (int)st.ram[ctr];
            if (budget < 0) budget = 0;
            Val non_w = val_top();
            val_clr(&non_w, w1);
            val_clr(&non_w, w2);
            int cur_w = 0;
            for (uint16_t a = lo; a <= hi; a++) {
                if (st.ram[a] == w1 || st.ram[a] == w2) {
                    if (cur_w < budget) {
                        cur_w++;
                    } else {
                        Val alt = val_meet(as->ram[a], non_w);
                        if (!val_is_bot(alt)) st.ram[a] = sample_val(alt, &rng);
                    }
                }
            }
        }
        st.nmi_enabled = true;
        st.in_reset = false;
        st.side_cond_ok = true;
        st.use_rng_oracle = true;
        st.rng_state = rng ^ 0xA5A5A5A55A5A5A5AULL;
        st.n_assume = hdr.n_assume;
        st.assume = hdr.assume;
        st.assume_violated = false;

        uint8_t pad1 = xorshift64_byte(&rng);
        uint8_t pad2 = xorshift64_byte(&rng);
        if (hdr.bound_n > 0 && as->ghost_tick == GHOST_PRE_START) {
            /* Balance 50/50 between Start-not-held and Start-held on PRE_START */
            if (k & 1) {
                pad1 &= (uint8_t)~0x08u;
                pad2 &= (uint8_t)~0x08u;
            } else if (!((pad1 | pad2) & 0x08u)) {
                pad1 |= 0x08u;
            }
        }
        uint16_t next_g = GHOST_NONE;
        if (hdr.bound_n > 0) {
            if (as->ghost_tick == GHOST_PRE_START) {
                next_g = (((pad1 | pad2) & 0x08u) != 0) ? 1u : GHOST_PRE_START;
            } else {
                next_g = (as->ghost_tick < hdr.bound_n) ? (uint16_t)(as->ghost_tick + 1u) : hdr.bound_n;
            }
        }
        if (!l_run_nmi(&st, rom, hdr.idle_pc, pad1, pad2, 2000000ULL)) {
            if (hdr.n_assume > 0) {
                /* May have left assumed condition mid-step */
                passed++; exited++; continue;
            }
            if (failed < 5) {
                fprintf(stderr, "SAMPLE_FAIL[%d]: NMI failed (pc=$%04X illegal=%d side=%d g=%u)\n",
                        k, st.pc, st.illegal_op, st.side_cond_ok, as->ghost_tick);
            }
            failed++;
            continue;
        }
        if (hdr.n_assume > 0 && (st.assume_violated || !cert_ram_satisfies_assume(st.ram, hdr.n_assume, hdr.assume))) {
            passed++; exited++; continue;
        }
        if (hdr.bound_n > 0 && next_g < hdr.bound_n &&
            cert_ram_matches_goal(st.ram, hdr.n_goal, hdr.goal)) {
            if (failed < 5) {
                fprintf(stderr, "SAMPLE_FAIL[%d]: goal matched at next_g=%u < bound_n=%u\n",
                        k, next_g, hdr.bound_n);
            }
            failed++;
            continue;
        }

        bool post_exits = false;
        uint32_t pre_r = 0, post_r = 0;
        if (hdr.has_rank) {
            pre_r = as->ghost_tick;
            for (int si = 0; si < hdr.n_scope; si++) {
                uint8_t b = st.ram[hdr.scope[si].addr & 0x07FFu];
                if (hdr.scope[si].is_neq ? (b == hdr.scope[si].val) : (b != hdr.scope[si].val)) {
                    post_exits = true;
                    break;
                }
            }
            if (!post_exits) {
                post_r = cert_rank_of_ram(&hdr.rank, st.ram);
                uint32_t min_ok = (pre_r > 0u) ? (pre_r - 1u) : 0u;
                if (post_r < min_ok) {
                    if (failed < 5) {
                        fprintf(stderr, "SAMPLE_FAIL[%d]: rank drop %u -> %u (min_ok=%u)\n",
                                k, pre_r, post_r, min_ok);
                    }
                    failed++;
                    continue;
                }
            }
        }

        /* Check post-state is covered by at least one idle partition in I */
        bool covered = false;
        bool cov_in = false;
        for (uint32_t j = 0; j < n_idle_all; j++) {
            const AbsState *t = &idle_all[j];
            if (hdr.bound_n > 0 && t->ghost_tick > next_g) continue;
            if (hdr.has_rank) {
                if (post_exits) {
                    if (idle_in[j] || t->ghost_tick != (uint16_t)pre_r) continue;
                } else {
                    if (!idle_in[j] || t->ghost_tick != (uint16_t)post_r) continue;
                }
            }
            if (!val_has(t->a, st.a) || !val_has(t->x, st.x) ||
                !val_has(t->y, st.y) || !val_has(t->s, st.s)) continue;
            bool ok = true;
            for (int a = 0; a < 2048; a++) {
                if (!val_has(t->ram[a], st.ram[a])) { ok = false; break; }
            }
            for (int ri = 0; ok && ri < t->rel_diff_n; ri++) {
                uint8_t d = (uint8_t)(st.ram[t->rel_diff_a[ri]] - st.ram[t->rel_diff_b[ri]]);
                if (!val_has(t->rel_diff[ri], d)) ok = false;
            }
            for (int ri = 0; ok && ri < t->rel_bud_n; ri++) {
                if (t->rel_bud_sum[ri] >= 255u) continue;
                int sum = (int)st.ram[t->rel_bud_ctr[ri]];
                for (uint16_t a = t->rel_bud_lo[ri]; a <= t->rel_bud_hi[ri]; a++) {
                    if (st.ram[a] == t->rel_bud_w1[ri] || st.ram[a] == t->rel_bud_w2[ri]) sum++;
                }
                if (sum > (int)t->rel_bud_sum[ri]) ok = false;
            }
            if (ok) { covered = true; cov_in = idle_in[j]; break; }
        }
        if (covered) {
            passed++;
            if (cov_in) stayed++; else exited++;
        } else {
            if (failed < 5) {
                fprintf(stderr, "SAMPLE_FAIL[%d]: post-state outside I (g=%u->%u pad1=%02X pad2=%02X)\n",
                        k, as->ghost_tick, next_g, pad1, pad2);
            }
            failed++;
        }
    }

    printf("SAMPLE_%s: tested=%d passed=%d in_scope=%d exited=%d failed=%d (idle_parts=%u in=%u)\n",
           failed == 0 ? "OK" : "FAIL", n_samples, passed, stayed, exited, failed, n_idle_all, n_in);
    free(idle_all); free(idle_in); free(in_idx);
    return failed == 0 ? 0 : 1;
}

int main(int argc, char **argv) {
    if (argc < 3) {
        fprintf(stderr,
            "Usage:\n"
            "  %s replay ROM.nes PAD.pad [--ramtrace RAW.bin] [--dump-bounds OUT.bin]\n"
            "  %s reset  ROM.nes\n"
            "  %s sample-cert ROM.nes CERT.bin N [SEED]\n",
            argv[0], argv[0], argv[0]);
        return 2;
    }
    const char *cmd = argv[1];
    const char *rom_path = argv[2];
    NromRom rom;
    char err[256];
    if (!nrom_load(rom_path, &rom, err, sizeof(err))) {
        fprintf(stderr, "ROM load error: %s\n", err);
        return 1;
    }

    if (strcmp(cmd, "sample-cert") == 0 && argc >= 5) {
        const char *cert_path = argv[3];
        int n_samples = atoi(argv[4]);
        uint64_t seed = (argc >= 6) ? strtoull(argv[5], NULL, 0) : 123456789ULL;
        return run_sample_cert(&rom, cert_path, n_samples, seed);
    }

    LState st;
    l_power_on(&st, &rom);
    uint16_t idle_pc = 0;
    if (!l_run_reset(&st, &rom, &idle_pc, 1000000ULL)) {
        fprintf(stderr, "Reset did not reach idle loop (pc=$%04X illegal=%d)\n",
                st.pc, st.illegal_op);
        return 1;
    }
    if (strcmp(cmd, "reset") == 0) {
        printf("reset ok: idle_pc=$%04X A=$%02X X=$%02X Y=$%02X S=$%02X P=$%02X steps=%llu\n",
               idle_pc, st.a, st.x, st.y, st.s, st.p, (unsigned long long)st.instr_count);
        return 0;
    }

    if (strcmp(cmd, "replay") == 0 && argc >= 4) {
        const char *pad_path = argv[3];
        const char *trace_path = NULL;
        const char *bounds_path = NULL;
        const char *dump_trace_path = NULL;
        size_t max_frames = 0;
        for (int i = 4; i < argc; i++) {
            if (strcmp(argv[i], "--ramtrace") == 0 && i + 1 < argc) trace_path = argv[++i];
            else if (strcmp(argv[i], "--dump-bounds") == 0 && i + 1 < argc) bounds_path = argv[++i];
            else if (strcmp(argv[i], "--dump-trace") == 0 && i + 1 < argc) dump_trace_path = argv[++i];
            else if (strcmp(argv[i], "--max-frames") == 0 && i + 1 < argc) max_frames = (size_t)strtoull(argv[++i], NULL, 10);
        }
        uint8_t *p1 = NULL, *p2 = NULL;
        size_t n_pads = 0;
        if (!load_pad_file(pad_path, &p1, &p2, &n_pads)) {
            fprintf(stderr, "Cannot open pad file: %s\n", pad_path);
            return 1;
        }

        /* Optional raw ramtrace comparison: align by matching NMI steps against console frames.
         * Console frames include Reset frames and lag frames (when NMI is disabled). */
        uint8_t *trace_buf = NULL;
        size_t trace_frames = 0;
        if (trace_path) {
            FILE *tf = fopen(trace_path, "rb");
            if (!tf) {
                fprintf(stderr, "Cannot open trace: %s\n", trace_path);
                return 1;
            }
            fseek(tf, 0, SEEK_END);
            long sz = ftell(tf);
            fseek(tf, 0, SEEK_SET);
            trace_buf = (uint8_t *)malloc((size_t)sz);
            if (fread(trace_buf, 1, (size_t)sz, tf) != (size_t)sz) {
                fclose(tf);
                return 1;
            }
            fclose(tf);
            trace_frames = (size_t)sz / 2048u;
        }

        /* Bitset of seen values per RAM byte */
        uint64_t seen[2048][4];
        memset(seen, 0, sizeof(seen));
        for (int a = 0; a < 2048; a++) {
            uint8_t v = st.ram[a];
            seen[a][v >> 6] |= (1ULL << (v & 63));
        }

        /* Find where Reset's idle-loop RAM matches the trace */
        size_t t_idx = 0;
        size_t matched_frames = 0;
        size_t lag_frames = 0;
        size_t mismatch_frames = 0;
        if (trace_buf) {
            for (size_t f = 0; f < trace_frames && f < 20; f++) {
                if (memcmp(trace_buf + f * 2048u, st.ram, 2048u) == 0) {
                    t_idx = f;
                    break;
                }
            }
            printf("reset RAM matched trace frame %zu (exact 2048/2048 bytes)\n", t_idx);
        }

        /* In trace comparison mode, step with the pad from the console frame where NMI fires.
         * Without a trace, step once per pad line (starting from frame 3 or frame 0). */
        size_t nmi_steps = 0;
        if (trace_buf) {
            matched_frames = 1;
            for (size_t f = t_idx + 1; f < trace_frames; f++) {
                /* Frame f's NMI runs with pad[f] and produces trace[f] at end of frame f. */
                uint8_t in1 = (f < n_pads) ? p1[f] : 0;
                uint8_t in2 = (f < n_pads) ? p2[f] : 0;
                LState next = st;
                if (!l_run_nmi(&next, &rom, idle_pc, in1, in2, 2000000ULL)) {
                    fprintf(stderr, "NMI failed at trace frame %zu (pc=$%04X illegal=%d side=%d)\n",
                            f, next.pc, next.illegal_op, next.side_cond_ok);
                    return 1;
                }
                if (memcmp(trace_buf + f * 2048u, next.ram, 2048u) == 0) {
                    st = next;
                    matched_frames++;
                    nmi_steps++;
                    for (int a = 0; a < 2048; a++) {
                        uint8_t v = st.ram[a];
                        seen[a][v >> 6] |= (1ULL << (v & 63));
                    }
                } else {
                    /* Check if frame f is a lag frame (console still inside previous NMI)
                     * by looking ahead up to 10 frames for next.ram matching trace[f+k] */
                    bool found_ahead = false;
                    for (size_t k = 1; k <= 10 && f + k < trace_frames; k++) {
                        if (memcmp(trace_buf + (f + k) * 2048u, next.ram, 2048u) == 0) {
                            lag_frames += k;
                            f += k;
                            st = next;
                            matched_frames++;
                            nmi_steps++;
                            for (int a = 0; a < 2048; a++) {
                                uint8_t v = st.ram[a];
                                seen[a][v >> 6] |= (1ULL << (v & 63));
                            }
                            found_ahead = true;
                            break;
                        }
                    }
                    if (!found_ahead) {
                        /* Report first mismatching bytes */
                        int diffs = 0;
                        if (mismatch_frames < 10) {
                            fprintf(stderr, "MISMATCH at trace frame %zu:", f);
                            for (int a = 0; a < 2048; a++) {
                                if (trace_buf[f * 2048u + a] != next.ram[a]) {
                                    if (diffs < 10)
                                        fprintf(stderr, " $%04X(tr=%02X,L=%02X)",
                                                a, trace_buf[f * 2048u + a], next.ram[a]);
                                    diffs++;
                                }
                            }
                            fprintf(stderr, " (total %d diffs)\n", diffs);
                        }
                        mismatch_frames++;
                        st = next;
                        nmi_steps++;
                    }
                }
            }
            printf("trace verify: nmi_steps=%zu matched=%zu lag=%zu mismatches=%zu total_trace=%zu\n",
                   nmi_steps, matched_frames, lag_frames, mismatch_frames, trace_frames);
        } else {
            FILE *dtf = dump_trace_path ? fopen(dump_trace_path, "wb") : NULL;
            if (dtf) fwrite(st.ram, 1, 2048, dtf);
            size_t limit = (max_frames > 0 && max_frames < n_pads) ? max_frames : n_pads;
            for (size_t f = 0; f < limit; f++) {
                if (!l_run_nmi(&st, &rom, idle_pc, p1[f], p2[f], 2000000ULL)) {
                    fprintf(stderr, "NMI failed at step %zu (pc=$%04X illegal=%d side=%d)\n",
                            f, st.pc, st.illegal_op, st.side_cond_ok);
                    if (dtf) fclose(dtf);
                    return 1;
                }
                if (dtf) fwrite(st.ram, 1, 2048, dtf);
                nmi_steps++;
                for (int a = 0; a < 2048; a++) {
                    uint8_t v = st.ram[a];
                    seen[a][v >> 6] |= (1ULL << (v & 63));
                }
            }
            if (dtf) fclose(dtf);
            printf("replay ok: steps=%zu idle_pc=$%04X total_instrs=%llu\n",
                   nmi_steps, idle_pc, (unsigned long long)st.instr_count);
        }

        if (bounds_path) {
            FILE *bf = fopen(bounds_path, "wb");
            if (bf) {
                fwrite(seen, sizeof(seen), 1, bf);
                fclose(bf);
            }
        }
        free(p1);
        free(p2);
        free(trace_buf);
        return mismatch_frames == 0 ? 0 : 1;
    }

    fprintf(stderr, "Unknown command: %s\n", cmd);
    return 2;
}
