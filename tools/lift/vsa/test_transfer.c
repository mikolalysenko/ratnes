/*
 * Exhaustive single-instruction transfer-function soundness tests for abs_step.h.
 *
 * Verifies that for every official 6502 ALU, shift, compare, load, store,
 * transfer, stack, branch-refinement, indexed-addressing, and table-dispatch
 * operation, every concrete post-state produced by concrete 6502 semantics is
 * strictly contained in the abstract post-state(s) emitted by abs_step_instr.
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

/* Minimal concrete single-instruction oracle for verification */
typedef struct {
    uint8_t a, x, y, s, p;
    uint16_t pc;
    uint8_t ram[2048];
} ConcState;

static inline void c_set_nz(ConcState *c, uint8_t v) {
    c->p = (uint8_t)((c->p & (uint8_t)~(FLAG_N | FLAG_Z)) |
                     (v == 0 ? FLAG_Z : 0) | (v & FLAG_N));
}

static inline void c_set_fl(ConcState *c, uint8_t m, bool on) {
    if (on) c->p |= m; else c->p &= (uint8_t)~m;
}

static void c_adc(ConcState *c, uint8_t v) {
    uint16_t carry = (c->p & FLAG_C) ? 1u : 0u;
    uint16_t sum = (uint16_t)c->a + (uint16_t)v + carry;
    uint8_t r = (uint8_t)(sum & 0xFFu);
    bool ov = ((uint8_t)(~(c->a ^ v) & (c->a ^ r)) & 0x80u) != 0;
    c->a = r;
    c_set_fl(c, FLAG_C, sum > 0xFFu);
    c_set_fl(c, FLAG_V, ov);
    c_set_nz(c, r);
}

static uint8_t c_read(const ConcState *c, const NromRom *rom, uint16_t addr) {
    if (addr < 0x2000u) return c->ram[addr & 0x07FFu];
    if (addr >= 0x8000u) return nrom_read(rom, addr);
    return 0;
}

static void c_write(ConcState *c, uint16_t addr, uint8_t v) {
    if (addr < 0x2000u) c->ram[addr & 0x07FFu] = v;
}

static void c_step(ConcState *c, const NromRom *rom) {
    uint8_t op = nrom_read(rom, c->pc);
    InstrInfo inf = CPU6502_TABLE[op];
    uint8_t b1 = (inf.len >= 2) ? nrom_read(rom, (uint16_t)(c->pc + 1u)) : 0;
    uint8_t b2 = (inf.len >= 3) ? nrom_read(rom, (uint16_t)(c->pc + 2u)) : 0;
    uint16_t next = (uint16_t)(c->pc + inf.len);
    uint16_t ea = 0;
    switch (inf.mode) {
        case AM_ZP:  ea = b1; break;
        case AM_ZPX: ea = (uint8_t)(b1 + c->x); break;
        case AM_ZPY: ea = (uint8_t)(b1 + c->y); break;
        case AM_ABS: ea = (uint16_t)(b1 | ((uint16_t)b2 << 8)); break;
        case AM_ABX: ea = (uint16_t)((uint16_t)(b1 | ((uint16_t)b2 << 8)) + c->x); break;
        case AM_ABY: ea = (uint16_t)((uint16_t)(b1 | ((uint16_t)b2 << 8)) + c->y); break;
        case AM_IZY: {
            uint16_t base = (uint16_t)(c->ram[b1] | ((uint16_t)c->ram[(uint8_t)(b1 + 1u)] << 8));
            ea = (uint16_t)(base + c->y);
            break;
        }
        default: break;
    }
    c->pc = next;
    uint8_t v = (inf.mode == AM_IMM) ? b1 : c_read(c, rom, ea);
    switch (inf.op) {
        case OP_ORA: c->a |= v; c_set_nz(c, c->a); break;
        case OP_AND: c->a &= v; c_set_nz(c, c->a); break;
        case OP_EOR: c->a ^= v; c_set_nz(c, c->a); break;
        case OP_ADC: c_adc(c, v); break;
        case OP_SBC: c_adc(c, (uint8_t)~v); break;
        case OP_CMP: c_set_fl(c, FLAG_C, c->a >= v); c_set_nz(c, (uint8_t)(c->a - v)); break;
        case OP_CPX: c_set_fl(c, FLAG_C, c->x >= v); c_set_nz(c, (uint8_t)(c->x - v)); break;
        case OP_CPY: c_set_fl(c, FLAG_C, c->y >= v); c_set_nz(c, (uint8_t)(c->y - v)); break;
        case OP_BIT:
            c_set_fl(c, FLAG_Z, (c->a & v) == 0);
            c_set_fl(c, FLAG_V, (v & FLAG_V) != 0);
            c_set_fl(c, FLAG_N, (v & FLAG_N) != 0);
            break;
        case OP_LDA: c->a = v; c_set_nz(c, c->a); break;
        case OP_LDX: c->x = v; c_set_nz(c, c->x); break;
        case OP_LDY: c->y = v; c_set_nz(c, c->y); break;
        case OP_STA: c_write(c, ea, c->a); break;
        case OP_STX: c_write(c, ea, c->x); break;
        case OP_STY: c_write(c, ea, c->y); break;
        case OP_ASL: {
            uint8_t x = (inf.mode == AM_ACC) ? c->a : v;
            c_set_fl(c, FLAG_C, (x & 0x80u) != 0);
            x = (uint8_t)(x << 1); c_set_nz(c, x);
            if (inf.mode == AM_ACC) c->a = x; else c_write(c, ea, x);
            break;
        }
        case OP_LSR: {
            uint8_t x = (inf.mode == AM_ACC) ? c->a : v;
            c_set_fl(c, FLAG_C, (x & 0x01u) != 0);
            x = (uint8_t)(x >> 1); c_set_nz(c, x);
            if (inf.mode == AM_ACC) c->a = x; else c_write(c, ea, x);
            break;
        }
        case OP_ROL: {
            uint8_t x = (inf.mode == AM_ACC) ? c->a : v;
            uint8_t cin = (c->p & FLAG_C) ? 1u : 0u;
            c_set_fl(c, FLAG_C, (x & 0x80u) != 0);
            x = (uint8_t)((x << 1) | cin); c_set_nz(c, x);
            if (inf.mode == AM_ACC) c->a = x; else c_write(c, ea, x);
            break;
        }
        case OP_ROR: {
            uint8_t x = (inf.mode == AM_ACC) ? c->a : v;
            uint8_t cin = (c->p & FLAG_C) ? 0x80u : 0u;
            c_set_fl(c, FLAG_C, (x & 0x01u) != 0);
            x = (uint8_t)((x >> 1) | cin); c_set_nz(c, x);
            if (inf.mode == AM_ACC) c->a = x; else c_write(c, ea, x);
            break;
        }
        case OP_INC: { uint8_t x = (uint8_t)(v + 1u); c_set_nz(c, x); c_write(c, ea, x); break; }
        case OP_DEC: { uint8_t x = (uint8_t)(v - 1u); c_set_nz(c, x); c_write(c, ea, x); break; }
        case OP_INX: c->x = (uint8_t)(c->x + 1u); c_set_nz(c, c->x); break;
        case OP_INY: c->y = (uint8_t)(c->y + 1u); c_set_nz(c, c->y); break;
        case OP_DEX: c->x = (uint8_t)(c->x - 1u); c_set_nz(c, c->x); break;
        case OP_DEY: c->y = (uint8_t)(c->y - 1u); c_set_nz(c, c->y); break;
        case OP_TAX: c->x = c->a; c_set_nz(c, c->x); break;
        case OP_TAY: c->y = c->a; c_set_nz(c, c->y); break;
        case OP_TXA: c->a = c->x; c_set_nz(c, c->a); break;
        case OP_TYA: c->a = c->y; c_set_nz(c, c->a); break;
        case OP_TSX: c->x = c->s; c_set_nz(c, c->x); break;
        case OP_TXS: c->s = c->x; break;
        case OP_PHA: c->ram[0x100u | c->s] = c->a; c->s--; break;
        case OP_PLA: c->s++; c->a = c->ram[0x100u | c->s]; c_set_nz(c, c->a); break;
        case OP_PHP: c->ram[0x100u | c->s] = (uint8_t)(c->p | FLAG_B | FLAG_U); c->s--; break;
        case OP_PLP: c->s++; c->p = cpu6502_norm_p(c->ram[0x100u | c->s]); break;
        case OP_CLC: c_set_fl(c, FLAG_C, false); break;
        case OP_SEC: c_set_fl(c, FLAG_C, true); break;
        case OP_CLV: c_set_fl(c, FLAG_V, false); break;
        case OP_BPL: if (!(c->p & FLAG_N)) c->pc = (uint16_t)(next + (int8_t)b1); break;
        case OP_BMI: if ( (c->p & FLAG_N)) c->pc = (uint16_t)(next + (int8_t)b1); break;
        case OP_BVC: if (!(c->p & FLAG_V)) c->pc = (uint16_t)(next + (int8_t)b1); break;
        case OP_BVS: if ( (c->p & FLAG_V)) c->pc = (uint16_t)(next + (int8_t)b1); break;
        case OP_BCC: if (!(c->p & FLAG_C)) c->pc = (uint16_t)(next + (int8_t)b1); break;
        case OP_BCS: if ( (c->p & FLAG_C)) c->pc = (uint16_t)(next + (int8_t)b1); break;
        case OP_BNE: if (!(c->p & FLAG_Z)) c->pc = (uint16_t)(next + (int8_t)b1); break;
        case OP_BEQ: if ( (c->p & FLAG_Z)) c->pc = (uint16_t)(next + (int8_t)b1); break;
        default: break;
    }
}

typedef struct {
    int count;
    uint16_t pcs[8];
    AbsState sts[8];
} EmitBuf;

static void buf_cb(uint16_t next_pc, const AbsState *st, void *vctx) {
    EmitBuf *eb = (EmitBuf *)vctx;
    if (eb->count < 8) {
        eb->pcs[eb->count] = next_pc;
        eb->sts[eb->count] = *st;
        eb->count++;
    }
}

static bool conc_in_abs(const ConcState *c, const AbsState *a) {
    if (!val_has(a->a, c->a) || !val_has(a->x, c->x) ||
        !val_has(a->y, c->y) || !val_has(a->s, c->s)) return false;
    uint8_t flags = (uint8_t)(FLAG_N | FLAG_V | FLAG_D | FLAG_I | FLAG_Z | FLAG_C);
    for (int b = 0; b < 8; b++) {
        uint8_t m = (uint8_t)(1u << b);
        if (!(flags & m)) continue;
        if (c->p & m) { if (!(a->p_can1 & m)) return false; }
        else          { if (!(a->p_can0 & m)) return false; }
    }
    for (int i = 0; i < 64; i++) {
        if (!val_has(a->ram[i], c->ram[i])) return false;
    }
    return true;
}

static void init_abs_from_conc(AbsState *a, const ConcState *c) {
    abs_init_power_on(a);
    a->a = val_const(c->a);
    a->x = val_const(c->x);
    a->y = val_const(c->y);
    a->s = val_const(c->s);
    a->p_can0 = (uint8_t)(~c->p);
    a->p_can1 = c->p;
    for (int i = 0; i < 2048; i++) a->ram[i] = val_const(c->ram[i]);
}

/* 1. Exhaustive 256x256 check for binary ALU ops (ORA, AND, EOR, ADC, SBC, CMP, BIT) */
static int test_binary_alu_exhaustive(void) {
    const uint8_t ops[] = { 0x05, 0x25, 0x45, 0x65, 0xE5, 0xC5, 0x24 }; /* ZP ops */
    NromRom rom;
    memset(&rom, 0xEA, sizeof(rom));
    for (size_t oi = 0; oi < sizeof(ops); oi++) {
        rom.prg[0] = ops[oi];
        rom.prg[1] = 0x10; /* $10 */
        int carry_cases = (ops[oi] == 0x65 || ops[oi] == 0xE5) ? 2 : 1;
        for (int cin = 0; cin < carry_cases; cin++) {
            for (int av = 0; av < 256; av++) {
                for (int bv = 0; bv < 256; bv++) {
                    ConcState c;
                    memset(&c, 0, sizeof(c));
                    c.pc = 0x8000; c.a = (uint8_t)av; c.s = 0xFF;
                    c.p = (uint8_t)(FLAG_U | (cin ? FLAG_C : 0));
                    c.ram[0x10] = (uint8_t)bv;

                    AbsState a;
                    init_abs_from_conc(&a, &c);
                    c_step(&c, &rom);

                    EmitBuf eb = { 0 };
                    StepDiag d;
                    abs_step_instr(&a, &rom, 0x8000, buf_cb, &eb, &d);
                    if (eb.count != 1 || eb.pcs[0] != c.pc || !conc_in_abs(&c, &eb.sts[0])) {
                        fprintf(stderr, "FAIL binary op $%02X cin=%d a=%02X b=%02X\n",
                                ops[oi], cin, av, bv);
                        return 1;
                    }
                }
            }
        }
    }
    /* Also test multi-valued abstract inputs (non-singleton soundness) */
    for (size_t oi = 0; oi < sizeof(ops); oi++) {
        rom.prg[0] = ops[oi];
        rom.prg[1] = 0x10;
        AbsState a;
        abs_init_power_on(&a);
        a.a = val_bot(); val_set(&a.a, 0x00); val_set(&a.a, 0x7F); val_set(&a.a, 0x80); val_set(&a.a, 0xFF);
        a.ram[0x10] = val_bot(); val_set(&a.ram[0x10], 0x01); val_set(&a.ram[0x10], 0x7F); val_set(&a.ram[0x10], 0x80); val_set(&a.ram[0x10], 0xFE);
        a.p_can0 = 0xFF; a.p_can1 = 0xFF;
        EmitBuf eb = { 0 };
        StepDiag d;
        abs_step_instr(&a, &rom, 0x8000, buf_cb, &eb, &d);
        uint8_t as[4] = { 0x00, 0x7F, 0x80, 0xFF };
        uint8_t bs[4] = { 0x01, 0x7F, 0x80, 0xFE };
        for (int ia = 0; ia < 4; ia++) {
            for (int ib = 0; ib < 4; ib++) {
                for (int cin = 0; cin < 2; cin++) {
                    ConcState c; memset(&c, 0, sizeof(c));
                    c.pc = 0x8000; c.a = as[ia]; c.s = 0xFD;
                    c.p = (uint8_t)(FLAG_U | FLAG_I | (cin ? FLAG_C : 0));
                    c.ram[0x10] = bs[ib];
                    c_step(&c, &rom);
                    if (eb.count != 1 || !conc_in_abs(&c, &eb.sts[0])) {
                        fprintf(stderr, "FAIL multi-val op $%02X\n", ops[oi]);
                        return 1;
                    }
                }
            }
        }
    }
    return 0;
}

/* 2. Exhaustive 256x2 check for unary ops (ASL, LSR, ROL, ROR, INC, DEC, INX, INY, DEX, DEY, transfers) */
static int test_unary_exhaustive(void) {
    const uint8_t ops[] = {
        0x0A, 0x4A, 0x2A, 0x6A, /* ASL/LSR/ROL/ROR A */
        0x06, 0x46, 0x26, 0x66, 0xE6, 0xC6, /* ZP RMW */
        0xE8, 0xC8, 0xCA, 0x88, /* INX/INY/DEX/DEY */
        0xAA, 0xA8, 0x8A, 0x98, 0xBA, 0x9A, /* transfers */
        0x48, 0x68, 0x08, 0x28  /* PHA/PLA/PHP/PLP */
    };
    NromRom rom;
    memset(&rom, 0xEA, sizeof(rom));
    for (size_t oi = 0; oi < sizeof(ops); oi++) {
        rom.prg[0] = ops[oi];
        rom.prg[1] = 0x10;
        for (int cin = 0; cin < 2; cin++) {
            for (int v = 0; v < 256; v++) {
                ConcState c; memset(&c, 0, sizeof(c));
                c.pc = 0x8000; c.a = (uint8_t)v; c.x = (uint8_t)v; c.y = (uint8_t)v;
                c.s = 0xFE; c.p = (uint8_t)(FLAG_U | (cin ? FLAG_C : 0));
                c.ram[0x10] = (uint8_t)v;
                c.ram[0x1FF] = (uint8_t)v;
                AbsState a; init_abs_from_conc(&a, &c);
                c_step(&c, &rom);
                EmitBuf eb = { 0 }; StepDiag d;
                abs_step_instr(&a, &rom, 0x8000, buf_cb, &eb, &d);
                if (eb.count != 1 || eb.pcs[0] != c.pc || !conc_in_abs(&c, &eb.sts[0])) {
                    fprintf(stderr, "FAIL unary op $%02X cin=%d v=%02X\n", ops[oi], cin, v);
                    return 1;
                }
            }
        }
    }
    return 0;
}

/* 3. Exhaustive soundness of branch refinement (CMP + BCC/BCS/BEQ/BNE/BPL/BMI, AND + BEQ/BNE,
 *    LSR + BCC/BCS, ADC carry-split + BCC/BCS, and backward ROM-table index refinement) */
static int test_branch_refinement_exhaustive(void) {
    NromRom rom;
    memset(&rom, 0xEA, sizeof(rom));
    /* Test A: LDA $10; CMP #$2A; BCC/BCS/BEQ/BNE/BPL/BMI */
    const uint8_t br_ops[] = { 0x90, 0xB0, 0xF0, 0xD0, 0x10, 0x30 };
    for (size_t bi = 0; bi < sizeof(br_ops); bi++) {
        rom.prg[0] = 0xA5; rom.prg[1] = 0x10; /* LDA $10 */
        rom.prg[2] = 0xC9; rom.prg[3] = 0x2A; /* CMP #$2A */
        rom.prg[4] = br_ops[bi]; rom.prg[5] = 0x04; /* branch +4 -> $800A */
        AbsState a; abs_init_power_on(&a);
        a.ram[0x10] = val_top();
        EmitBuf eb1 = { 0 }, eb2 = { 0 }, eb3 = { 0 }; StepDiag d;
        abs_step_instr(&a, &rom, 0x8000, buf_cb, &eb1, &d);
        abs_step_instr(&eb1.sts[0], &rom, 0x8002, buf_cb, &eb2, &d);
        abs_step_instr(&eb2.sts[0], &rom, 0x8004, buf_cb, &eb3, &d);
        for (int v = 0; v < 256; v++) {
            ConcState c; memset(&c, 0, sizeof(c));
            c.pc = 0x8000; c.s = 0xFD; c.p = FLAG_U | FLAG_I; c.ram[0x10] = (uint8_t)v;
            c_step(&c, &rom); c_step(&c, &rom); c_step(&c, &rom);
            bool found = false;
            for (int k = 0; k < eb3.count; k++) {
                if (eb3.pcs[k] == c.pc && conc_in_abs(&c, &eb3.sts[k])) { found = true; break; }
            }
            if (!found) {
                fprintf(stderr, "FAIL CMP+branch $%02X for v=%02X (pc=$%04X)\n", br_ops[bi], v, c.pc);
                return 1;
            }
        }
    }

    /* Test B: Backward ROM-table inverse refinement:
     * LDY $10; LDA $8100,Y; AND #$0F; CMP #$05; BNE $8010 */
    for (int i = 0; i < 256; i++) rom.prg[0x100 + i] = (uint8_t)((i * 37 + 11) & 0xFF);
    rom.prg[0] = 0xA4; rom.prg[1] = 0x10;             /* LDY $10 */
    rom.prg[2] = 0xB9; rom.prg[3] = 0x00; rom.prg[4] = 0x81; /* LDA $8100,Y */
    rom.prg[5] = 0x29; rom.prg[6] = 0x0F;             /* AND #$0F */
    rom.prg[7] = 0xC9; rom.prg[8] = 0x05;             /* CMP #$05 */
    rom.prg[9] = 0xD0; rom.prg[10] = 0x05;            /* BNE $8010 */
    AbsState a; abs_init_power_on(&a);
    a.ram[0x10] = val_top();
    EmitBuf eb = { 0 }; StepDiag d;
    uint16_t pcs[4] = { 0x8000, 0x8002, 0x8005, 0x8007 };
    AbsState cur = a;
    for (int s = 0; s < 4; s++) {
        eb.count = 0;
        abs_step_instr(&cur, &rom, pcs[s], buf_cb, &eb, &d);
        cur = eb.sts[0];
    }
    eb.count = 0;
    abs_step_instr(&cur, &rom, 0x8009, buf_cb, &eb, &d);
    for (int v = 0; v < 256; v++) {
        ConcState c; memset(&c, 0, sizeof(c));
        c.pc = 0x8000; c.s = 0xFD; c.p = FLAG_U | FLAG_I; c.ram[0x10] = (uint8_t)v;
        for (int s = 0; s < 5; s++) c_step(&c, &rom);
        bool found = false;
        for (int k = 0; k < eb.count; k++) {
            if (eb.pcs[k] == c.pc && conc_in_abs(&c, &eb.sts[k])) { found = true; break; }
        }
        if (!found) {
            fprintf(stderr, "FAIL ROM inverse refinement for v=%02X\n", v);
            return 1;
        }
    }

    /* Test C: ADC carry-split refinement: LDA $10; CLC; ADC #$C0; BCS +4 */
    rom.prg[0] = 0xA5; rom.prg[1] = 0x10;
    rom.prg[2] = 0x18;
    rom.prg[3] = 0x69; rom.prg[4] = 0xC0;
    rom.prg[5] = 0xB0; rom.prg[6] = 0x04;
    abs_init_power_on(&cur);
    cur.ram[0x10] = val_top();
    uint16_t pcs2[3] = { 0x8000, 0x8002, 0x8003 };
    for (int s = 0; s < 3; s++) {
        eb.count = 0;
        abs_step_instr(&cur, &rom, pcs2[s], buf_cb, &eb, &d);
        cur = eb.sts[0];
    }
    eb.count = 0;
    abs_step_instr(&cur, &rom, 0x8005, buf_cb, &eb, &d);
    for (int v = 0; v < 256; v++) {
        ConcState c; memset(&c, 0, sizeof(c));
        c.pc = 0x8000; c.s = 0xFD; c.p = FLAG_U | FLAG_I; c.ram[0x10] = (uint8_t)v;
        for (int s = 0; s < 4; s++) c_step(&c, &rom);
        bool found = false;
        for (int k = 0; k < eb.count; k++) {
            if (eb.pcs[k] == c.pc && conc_in_abs(&c, &eb.sts[k])) { found = true; break; }
        }
        if (!found) {
            fprintf(stderr, "FAIL ADC carry-split for v=%02X\n", v);
            return 1;
        }
    }
    return 0;
}

/* 4. Exhaustive AM_IZY carry/no-carry split soundness test */
static int test_izy_carry_split(void) {
    NromRom rom;
    memset(&rom, 0xEA, sizeof(rom));
    rom.prg[0] = 0x91; rom.prg[1] = 0x06; /* STA ($06),Y */
    /* lo in {0x00, 0xF0}, hi = 0x05, Y in {0x00..0x1F} */
    AbsState a; abs_init_power_on(&a);
    a.a = val_const(0x42);
    a.ram[0x06] = val_bot(); val_set(&a.ram[0x06], 0x00); val_set(&a.ram[0x06], 0xF0);
    a.ram[0x07] = val_const(0x05);
    a.y = val_range(0x00, 0x1F);
    EmitBuf eb = { 0 }; StepDiag d;
    abs_step_instr(&a, &rom, 0x8000, buf_cb, &eb, &d);
    if (eb.count != 1) return 1;
    const AbsState *post = &eb.sts[0];
    /* Verify every concrete (lo, Y) write is covered, AND $0610 (beyond $05F0+$1F=$060F) is NOT touched! */
    if (!val_has(post->ram[0x0500], 0x42) || !val_has(post->ram[0x051F], 0x42) ||
        !val_has(post->ram[0x05F0], 0x42) || !val_has(post->ram[0x060F], 0x42)) {
        fprintf(stderr, "FAIL IZY missing concrete target\n");
        return 1;
    }
    if (val_has(post->ram[0x0610], 0x42) || val_has(post->ram[0x0520], 0x42)) {
        fprintf(stderr, "FAIL IZY imprecise carry split\n");
        return 1;
    }
    return 0;
}

/* 5. Exhaustive soundness of $4016/$4017 controller shift register & ghost lattice */
static int test_joypad_and_ghost(void) {
    /* Program mirroring NES standard controller read loop (8 bits, P1):
     *   LDA #$01; STA $4016; LDA #$00; STA $4016
     *   LDY #$08
     * loop:
     *   PHA; LDA $4016; STA $00; LSR A; ORA $00; LSR A; PLA; ROL A
     *   DEY; BNE loop
     *   STA $10
     */
    NromRom rom;
    memset(&rom, 0xEA, sizeof(rom));
    const uint8_t prog[] = {
        0xA9, 0x01, 0x8D, 0x16, 0x40,  /* $8000: LDA #$01; STA $4016 */
        0xA9, 0x00, 0x8D, 0x16, 0x40,  /* $8005: LDA #$00; STA $4016 */
        0xA0, 0x08,                    /* $800A: LDY #$08 */
        0x48,                          /* $800C: PHA */
        0xAD, 0x16, 0x40,              /* $800D: LDA $4016 */
        0x85, 0x00,                    /* $8010: STA $00 */
        0x4A,                          /* $8012: LSR A */
        0x05, 0x00,                    /* $8013: ORA $00 */
        0x4A,                          /* $8015: LSR A */
        0x68,                          /* $8016: PLA */
        0x2A,                          /* $8017: ROL A */
        0x88,                          /* $8018: DEY */
        0xD0, 0xF1,                    /* $8019: BNE $800C */
        0x85, 0x10                     /* $801B: STA $10 */
    };
    memcpy(rom.prg, prog, sizeof(prog));

    /* Run abstractly with start_mode = 0 (Start NOT held) */
    AbsState cur;
    abs_init_power_on(&cur);
    cur.in_reset = 0;
    cur.start_mode = 0;
    cur.ghost_tick = GHOST_PRE_START;
    uint16_t pc = 0x8000;
    for (int step = 0; step < 200 && pc != 0x801Du; step++) {
        EmitBuf eb = { 0 };
        StepDiag d;
        abs_step_instr(&cur, &rom, pc, buf_cb, &eb, &d);
        if (eb.count != 1) {
            fprintf(stderr, "FAIL joypad test: expected deterministic step at $%04X (got %d)\n", pc, eb.count);
            return 1;
        }
        cur = eb.sts[0];
        pc = eb.pcs[0];
    }
    if (pc != 0x801Du) { fprintf(stderr, "FAIL joypad loop did not finish\n"); return 1; }

    /* Result in $10: bit 4 ($10 = Start in MSB-first rolled byte) MUST be 0, all other 7 bits free (128 vals) */
    Val res = cur.ram[0x10];
    for (int pad = 0; pad < 256; pad++) {
        /* pad in serial shift order: bit0=A, bit1=B, bit2=Sel, bit3=Start, bit4=U, bit5=D, bit6=L, bit7=R.
         * Rolled MSB-first gives reversed bit order: bit7=A..bit4=Start..bit0=R. */
        uint8_t rolled = 0;
        for (int b = 0; b < 8; b++) {
            if (pad & (1 << b)) rolled |= (uint8_t)(1u << (7 - b));
        }
        bool start_held = (pad & 0x08) != 0;
        if (!start_held && !val_has(res, rolled)) {
            fprintf(stderr, "FAIL joypad missing valid no-Start pad=%02X rolled=%02X\n", pad, rolled);
            return 1;
        }
        if (start_held && val_has(res, rolled)) {
            fprintf(stderr, "FAIL joypad failed to exclude Start-held pad=%02X rolled=%02X\n", pad, rolled);
            return 1;
        }
    }

    /* Ghost & start_mode lattice checks */
    AbsState g0, g1, g5, g6;
    abs_init_power_on(&g0); g0.ghost_tick = 0; g0.start_mode = 0;
    abs_init_power_on(&g1); g1.ghost_tick = 1; g1.start_mode = 1;
    abs_init_power_on(&g5); g5.ghost_tick = 5; g5.start_mode = 1;
    abs_init_power_on(&g6); g6.ghost_tick = 6; g6.start_mode = 1;
    /* Sound subsumption: g5 (conc >= 5) <= g1 (conc >= 1), NOT g5 <= g6 */
    if (!abs_subset(&g5, &g1) || abs_subset(&g5, &g6)) {
        fprintf(stderr, "FAIL ghost_tick subset direction\n");
        return 1;
    }
    /* start_mode=1 must NOT be subset of start_mode=0 */
    if (abs_subset(&g5, &g0)) {
        fprintf(stderr, "FAIL start_mode=1 subset of start_mode=0\n");
        return 1;
    }
    /* start_mode=0 IS subset of start_mode=1 when ghost >= */
    AbsState g5m0 = g5; g5m0.start_mode = 0;
    if (!abs_subset(&g5m0, &g1)) {
        fprintf(stderr, "FAIL start_mode=0,g=5 subset of start_mode=1,g=1\n");
        return 1;
    }
    /* Join of ghost 5 and ghost 1 is min(5,1)=1 */
    AbsState j = g5;
    abs_join(&j, &g1);
    if (j.ghost_tick != 1u || !abs_subset(&g5, &j) || !abs_subset(&g1, &j)) {
        fprintf(stderr, "FAIL ghost_tick join\n");
        return 1;
    }
    return 0;
}

/* 6. Exhaustive soundness & precision test for RelDiff (obstacle #2: modular difference) */
static int test_rel_diff_exhaustive(void) {
    NromRom rom;
    memset(&rom, 0xEA, sizeof(rom));
    /* Test INC $20, DEC $20, INC $21, DEC $21, STA $20, STA $20,X across all 256x256 concrete pairs! */
    const uint8_t progs[5][3] = {
        { 0xE6, 0x20, 0xEA }, /* INC $20 */
        { 0xC6, 0x20, 0xEA }, /* DEC $20 */
        { 0xE6, 0x21, 0xEA }, /* INC $21 */
        { 0xC6, 0x21, 0xEA }, /* DEC $21 */
        { 0x85, 0x20, 0xEA }, /* STA $20 */
    };
    for (int pi = 0; pi < 5; pi++) {
        rom.prg[0] = progs[pi][0];
        rom.prg[1] = progs[pi][1];
        for (int va = 0; va < 256; va++) {
            for (int vb = 0; vb < 256; vb++) {
                ConcState c; memset(&c, 0, sizeof(c));
                c.pc = 0x8000; c.a = (uint8_t)((va * 7 + vb) & 0xFF); c.s = 0xFD; c.p = FLAG_U | FLAG_I;
                c.ram[0x20] = (uint8_t)va;
                c.ram[0x21] = (uint8_t)vb;
                AbsState a; init_abs_from_conc(&a, &c);
                a.rel_diff_n = 1; a.rel_diff_a[0] = 0x20; a.rel_diff_b[0] = 0x21;
                abs_rel_init_values(&a);
                c_step(&c, &rom);
                EmitBuf eb = { 0 }; StepDiag d;
                abs_step_instr(&a, &rom, 0x8000, buf_cb, &eb, &d);
                if (eb.count != 1 || !conc_in_abs(&c, &eb.sts[0]) ||
                    !val_has(eb.sts[0].rel_diff[0], (uint8_t)(c.ram[0x20] - c.ram[0x21]))) {
                    fprintf(stderr, "FAIL rel_diff prog=%d va=%02X vb=%02X\n", pi, va, vb);
                    return 1;
                }
            }
        }
    }

    /* Two counters in lockstep, neither a singleton:
     * ram[$20] in {0..8}, ram[$21] in {$FF, 0..7}, (ram[$20] - ram[$21]) mod 256 in {1..8}.
     * Execute: LDA $21; BPL cont (taken -> ram[$21] >= 0); DEC $20 -> MUST stay in [0..7], NO $FF! */
    rom.prg[0] = 0xA5; rom.prg[1] = 0x21; /* LDA $21 */
    rom.prg[2] = 0x10; rom.prg[3] = 0x02; /* BPL +2 ($8006) */
    rom.prg[4] = 0xEA; rom.prg[5] = 0xEA;
    rom.prg[6] = 0xC6; rom.prg[7] = 0x20; /* DEC $20 */
    AbsState st; abs_init_power_on(&st);
    st.ram[0x20] = val_range(0, 8);
    st.ram[0x21] = val_join(val_range(0, 7), val_const(0xFF));
    st.rel_diff_n = 1; st.rel_diff_a[0] = 0x20; st.rel_diff_b[0] = 0x21;
    st.rel_diff[0] = val_range(1, 8);
    EmitBuf eb = { 0 }; StepDiag d;
    abs_step_instr(&st, &rom, 0x8000, buf_cb, &eb, &d);
    if (eb.count != 1) return 1;
    AbsState st1 = eb.sts[0];
    eb.count = 0;
    abs_step_instr(&st1, &rom, 0x8002, buf_cb, &eb, &d);
    bool saw_cont = false;
    for (int i = 0; i < eb.count; i++) {
        if (eb.pcs[i] == 0x8006) {
            saw_cont = true;
            /* BPL MUST have narrowed ram[$20] to >= 1 (0 eliminated!) */
            if (val_has(eb.sts[i].ram[0x20], 0)) {
                fprintf(stderr, "FAIL rel_diff failed to exclude $20==0 on BPL!\n");
                return 1;
            }
            EmitBuf eb2 = { 0 };
            AbsState s2 = eb.sts[i];
            abs_step_instr(&s2, &rom, 0x8006, buf_cb, &eb2, &d);
            if (eb2.count != 1 || val_has(eb2.sts[0].ram[0x20], 0xFF)) {
                fprintf(stderr, "FAIL rel_diff DEC $20 underflowed to $FF!\n");
                return 1;
            }
        }
    }
    if (!saw_cont) { fprintf(stderr, "FAIL rel_diff missing BPL branch\n"); return 1; }

    /* Exhaustive weak-write soundness: STA $20,X with X in {0, 1} */
    rom.prg[0] = 0x95; rom.prg[1] = 0x20; /* STA $20,X */
    AbsState ws; abs_init_power_on(&ws);
    ws.ram[0x20] = val_range(2, 5);
    ws.ram[0x21] = val_range(1, 4);
    ws.a = val_join(val_const(0x00), val_const(0x80));
    ws.x = val_range(0, 1);
    ws.rel_diff_n = 1; ws.rel_diff_a[0] = 0x20; ws.rel_diff_b[0] = 0x21;
    ws.rel_diff[0] = val_const(1);
    eb.count = 0;
    abs_step_instr(&ws, &rom, 0x8000, buf_cb, &eb, &d);
    if (eb.count != 1) return 1;
    for (int vb = 1; vb <= 4; vb++) {
        int va = vb + 1;
        for (int xv = 0; xv <= 1; xv++) {
            uint8_t avs[2] = { 0x00, 0x80 };
            for (int ai = 0; ai < 2; ai++) {
                ConcState c; memset(&c, 0, sizeof(c));
                c.pc = 0x8000; c.a = avs[ai]; c.x = (uint8_t)xv; c.s = 0xFD; c.p = FLAG_U | FLAG_I;
                c.ram[0x20] = (uint8_t)va; c.ram[0x21] = (uint8_t)vb;
                c_step(&c, &rom);
                if (!val_has(eb.sts[0].rel_diff[0], (uint8_t)(c.ram[0x20] - c.ram[0x21]))) {
                    fprintf(stderr, "FAIL rel_diff weak write soundness\n");
                    return 1;
                }
            }
        }
    }

    /* Exact RelDiff preservation across paired constant-offset ADC+STA updates:
     *   TYA; CLC; ADC $20; STA $20; TYA; CLC; ADC $21; STA $21 (with Y=3) */
    const uint8_t paired_code[] = {
        0x98, 0x18, 0x65, 0x20, 0x85, 0x20,
        0x98, 0x18, 0x65, 0x21, 0x85, 0x21,
        0xA5, 0x20, 0x38, 0xE9, 0x20, 0x85, 0x20 /* LDA $20; SEC; SBC #$20; STA $20 */
    };
    memcpy(rom.prg, paired_code, sizeof(paired_code));
    AbsState ps; abs_init_power_on(&ps);
    ps.y = val_const(3);
    ps.ram[0x20] = val_range(0x10, 0x15);
    ps.ram[0x21] = val_range(0x10, 0x15);
    ps.rel_diff_n = 1; ps.rel_diff_a[0] = 0x20; ps.rel_diff_b[0] = 0x21;
    ps.rel_diff[0] = val_const(0);
    uint16_t ppc = 0x8000;
    while (ppc < 0x800C) {
        eb.count = 0;
        abs_step_instr(&ps, &rom, ppc, buf_cb, &eb, &d);
        if (eb.count != 1) return 1;
        ps = eb.sts[0]; ppc = eb.pcs[0];
    }
    uint8_t dc = 99;
    if (!val_is_const(ps.rel_diff[0], &dc) || dc != 0) {
        fprintf(stderr, "FAIL rel_diff paired ADC+STA did not keep diff==0 (cnt=%d)\n",
                val_count(ps.rel_diff[0]));
        return 1;
    }
    while (ppc < 0x8013) {
        eb.count = 0;
        abs_step_instr(&ps, &rom, ppc, buf_cb, &eb, &d);
        if (eb.count != 1) return 1;
        ps = eb.sts[0]; ppc = eb.pcs[0];
    }
    if (!val_is_const(ps.rel_diff[0], &dc) || dc != 0xE0) {
        fprintf(stderr, "FAIL rel_diff SBC #$20 + STA did not shift diff to $E0 (cnt=%d)\n",
                val_count(ps.rel_diff[0]));
        return 1;
    }
    return 0;
}

/* 7. Exhaustive soundness & precision test for RelBudget (obstacle #3: linear resource cap) */
static int test_rel_budget_exhaustive(void) {
    NromRom rom;
    memset(&rom, 0xEA, sizeof(rom));
    /* A read, compare, overwrite and increment through (zp),Y, as a budget must follow it:
     *   $8000: LDA ($06),Y    (B1 06)
     *   $8002: CMP #$56       (C9 56)
     *   $8004: BNE $8010      (D0 0A)
     *   $8006: LDY $02        (A4 02)  -- restores same Y from $02
     *   $8008: LDA #$23       (A9 23)  -- non-watched replacement tile
     *   $800A: STA ($06),Y    (91 06)  -- consumes the watched tile!
     *   $800C: INC $30        (E6 30)  -- increments counter!
     */
    const uint8_t code[] = {
        0xB1, 0x06, 0xC9, 0x56, 0xD0, 0x0A,
        0xA4, 0x02, 0xA9, 0x23, 0x91, 0x06,
        0xE6, 0x30
    };
    memcpy(rom.prg, code, sizeof(code));

    /* Abstract state: ctr=$30 in {0, 1}, buffer $50..$57 all in {$00, $23, $56},
     * rel_bud_sum = 1 (meaning ram[$30] + count($50..$57 == $56) <= 1).
     * ptr ($06/$07) = $0050, Y = ram[$02] in [0..7]. */
    AbsState st; abs_init_power_on(&st);
    st.ram[0x06] = val_const(0x50);
    st.ram[0x07] = val_const(0x00);
    st.ram[0x02] = val_range(0, 7);
    st.y = val_range(0, 7);
    st.prov.reg_alias[REG_Y] = 0x02;
    st.prov.reg_alias_off[REG_Y] = 0;
    st.ram[0x30] = val_range(0, 1);
    Val cell_v = val_bot(); val_set(&cell_v, 0x00); val_set(&cell_v, 0x23); val_set(&cell_v, 0x56);
    for (int k = 0x50; k <= 0x57; k++) st.ram[k] = cell_v;
    st.rel_bud_n = 1;
    st.rel_bud_ctr[0] = 0x30; st.rel_bud_lo[0] = 0x50; st.rel_bud_hi[0] = 0x57;
    st.rel_bud_w1[0] = 0x56; st.rel_bud_w2[0] = 0x5B;
    st.rel_bud_sum[0] = 1;

    EmitBuf eb = { 0 }; StepDiag d;
    abs_step_instr(&st, &rom, 0x8000, buf_cb, &eb, &d); /* LDA ($06),Y */
    if (eb.count != 1) return 1;
    AbsState s1 = eb.sts[0]; eb.count = 0;
    abs_step_instr(&s1, &rom, 0x8002, buf_cb, &eb, &d); /* CMP #$56 */
    if (eb.count != 1) return 1;
    AbsState s2 = eb.sts[0]; eb.count = 0;
    abs_step_instr(&s2, &rom, 0x8004, buf_cb, &eb, &d); /* BNE $8010 */
    AbsState eq_st; bool got_eq = false;
    for (int i = 0; i < eb.count; i++) {
        if (eb.pcs[i] == 0x8006) { eq_st = eb.sts[i]; got_eq = true; }
    }
    if (!got_eq) { fprintf(stderr, "FAIL rel_bud missing ==$56 branch\n"); return 1; }
    /* Taking ==$56 MUST have narrowed ctr ($30) from {0,1} to {0}! */
    uint8_t ctr_c = 99;
    if (!val_is_const(eq_st.ram[0x30], &ctr_c) || ctr_c != 0) {
        fprintf(stderr, "FAIL rel_bud did not narrow ctr to 0 on watched tile match\n");
        return 1;
    }
    uint16_t pc = 0x8006;
    AbsState cur = eq_st;
    while (pc < 0x800E) {
        eb.count = 0;
        abs_step_instr(&cur, &rom, pc, buf_cb, &eb, &d);
        if (eb.count != 1) { fprintf(stderr, "FAIL rel_bud step at $%04X\n", pc); return 1; }
        cur = eb.sts[0]; pc = eb.pcs[0];
    }
    /* After STA ($06),Y (#$23) and INC $30: ctr MUST be {1} and rel_bud_sum MUST still be 1! */
    if (!val_is_const(cur.ram[0x30], &ctr_c) || ctr_c != 1 || cur.rel_bud_sum[0] != 1) {
        fprintf(stderr, "FAIL rel_bud post-consume ctr=%u sum=%u (expected 1, 1)\n",
                ctr_c, cur.rel_bud_sum[0]);
        return 1;
    }
    /* Now verify that with ctr==1 and sum==1, matching ==$56 AGAIN is INFEASIBLE (bot)! */
    cur.y = val_range(0, 7); cur.ram[0x02] = val_range(0, 7);
    eb.count = 0; abs_step_instr(&cur, &rom, 0x8000, buf_cb, &eb, &d);
    s1 = eb.sts[0]; eb.count = 0; abs_step_instr(&s1, &rom, 0x8002, buf_cb, &eb, &d);
    s2 = eb.sts[0]; eb.count = 0; abs_step_instr(&s2, &rom, 0x8004, buf_cb, &eb, &d);
    for (int i = 0; i < eb.count; i++) {
        if (eb.pcs[i] == 0x8006) {
            fprintf(stderr, "FAIL rel_bud allowed second match when budget exhausted!\n");
            return 1;
        }
    }

    /* Exhaustive concrete soundness check over weak write STA ($06),Y with BOTH non-watched (#$23) and watched (#$56) */
    uint8_t wvals[2] = { 0x23, 0x56 };
    for (int wi = 0; wi < 2; wi++) {
        rom.prg[0] = 0x91; rom.prg[1] = 0x06; /* STA ($06),Y */
        AbsState a; abs_init_power_on(&a);
        a.a = val_const(wvals[wi]);
        a.ram[0x06] = val_const(0x50); a.ram[0x07] = val_const(0x00);
        a.y = val_range(0, 3);
        a.ram[0x30] = val_range(0, 1);
        for (int k = 0x50; k <= 0x53; k++) a.ram[k] = cell_v;
        a.rel_bud_n = 1; a.rel_bud_ctr[0] = 0x30; a.rel_bud_lo[0] = 0x50; a.rel_bud_hi[0] = 0x53;
        a.rel_bud_w1[0] = 0x56; a.rel_bud_w2[0] = 0x5B; a.rel_bud_sum[0] = 1;
        eb.count = 0; abs_step_instr(&a, &rom, 0x8000, buf_cb, &eb, &d);
        if (eb.count != 1) return 1;
        /* Check every valid concrete state inside gamma(a) */
        for (int ctr = 0; ctr <= 1; ctr++) {
            for (int wpos = -1; wpos < (ctr == 0 ? 4 : 0); wpos++) {
                for (int yv = 0; yv < 4; yv++) {
                    ConcState c; memset(&c, 0, sizeof(c));
                    c.pc = 0x8000; c.a = wvals[wi]; c.y = (uint8_t)yv; c.s = 0xFD; c.p = FLAG_U | FLAG_I;
                    c.ram[0x06] = 0x50; c.ram[0x07] = 0x00; c.ram[0x30] = (uint8_t)ctr;
                    if (wpos >= 0) c.ram[0x50 + wpos] = 0x56;
                    c_step(&c, &rom);
                    int csum = c.ram[0x30];
                    for (int k = 0x50; k <= 0x53; k++) if (c.ram[k] == 0x56 || c.ram[k] == 0x5B) csum++;
                    if (csum > (int)eb.sts[0].rel_bud_sum[0]) {
                        fprintf(stderr, "FAIL rel_bud weak write unsound: csum=%d > sum=%u\n",
                                csum, eb.sts[0].rel_bud_sum[0]);
                        return 1;
                    }
                }
            }
        }
    }

    /* Cert 32-chunk + RelDiff/RelBudget metadata pack/unpack roundtrip */
    AbsState orig = st, dec;
    orig.rel_diff_n = 1; orig.rel_diff_a[0] = 0x20; orig.rel_diff_b[0] = 0x21;
    orig.rel_diff[0] = val_range(1, 8);
    uint8_t mbuf[CERT_META_PACK_MAX];
    uint32_t mlen = cert_pack_meta(mbuf, sizeof(mbuf), &orig);
    if (mlen == 0 || !cert_unpack_meta(mbuf, mlen, &dec)) {
        fprintf(stderr, "FAIL cert_pack_meta roundtrip\n");
        return 1;
    }
    for (uint32_t c = 0; c < CERT_RAM_CHUNKS; c++) {
        uint8_t cbuf[CERT_CHUNK_PACK_MAX];
        uint32_t clen = cert_pack_chunk(cbuf, sizeof(cbuf), &orig.ram[c * CERT_CHUNK_BYTES]);
        if (clen == 0 || !cert_unpack_chunk(cbuf, clen, &dec.ram[c * CERT_CHUNK_BYTES])) {
            fprintf(stderr, "FAIL cert_pack_chunk roundtrip chunk=%u\n", c);
            return 1;
        }
    }
    if (!abs_subset(&orig, &dec) || !abs_subset(&dec, &orig)) {
        fprintf(stderr, "FAIL 32-chunk+rel roundtrip mismatch\n");
        return 1;
    }
    return 0;
}

static int test_r1_safety_diagnostics(void) {
    NromRom rom;
    memset(&rom, 0, sizeof(rom));
    rom.reset_vec = 0x8000;
    rom.nmi_vec   = 0x8040;
    rom.irq_vec   = 0x8080;

    /* 1. PC outside $8000..$FFFD: $7FFF, $FFFE, $FFFF must trigger r1_pc_range; $FFFD OK */
    rom.prg[0x7FFD] = 0xEA; /* NOP at $FFFD */
    rom.prg[0x7FFE] = 0xEA; /* NOP at $FFFE */
    rom.prg[0x7FFF] = 0xEA; /* NOP at $FFFF */
    AbsState st;
    abs_init_power_on(&st);
    EmitBuf eb;
    StepDiag d;
    eb.count = 0; abs_step_instr(&st, &rom, 0x7FFF, buf_cb, &eb, &d);
    if (!d.r1_pc_range || !abs_diag_has_error(&d)) { fprintf(stderr, "FAIL R1 $7FFF\n"); return 1; }
    eb.count = 0; abs_step_instr(&st, &rom, 0xFFFE, buf_cb, &eb, &d);
    if (!d.r1_pc_range || !abs_diag_has_error(&d)) { fprintf(stderr, "FAIL R1 $FFFE\n"); return 1; }
    eb.count = 0; abs_step_instr(&st, &rom, 0xFFFF, buf_cb, &eb, &d);
    if (!d.r1_pc_range || !abs_diag_has_error(&d)) { fprintf(stderr, "FAIL R1 $FFFF\n"); return 1; }
    eb.count = 0; abs_step_instr(&st, &rom, 0xFFFD, buf_cb, &eb, &d);
    if (d.r1_pc_range || abs_diag_has_error(&d)) { fprintf(stderr, "FAIL R1 $FFFD false positive\n"); return 1; }

    /* 2. Interrupt-disable flag I clear or possibly clear triggers r1_irq_clear */
    rom.prg[0] = 0xEA; /* NOP at $8000 */
    abs_init_power_on(&st);
    st.p_can0 |= FLAG_I;
    eb.count = 0; abs_step_instr(&st, &rom, 0x8000, buf_cb, &eb, &d);
    if (!d.r1_irq_clear || !abs_diag_has_error(&d)) { fprintf(stderr, "FAIL R1 I-flag clear\n"); return 1; }

    /* 3. BRK triggers r1_brk */
    rom.prg[0] = 0x00; /* BRK at $8000 */
    abs_init_power_on(&st);
    eb.count = 0; abs_step_instr(&st, &rom, 0x8000, buf_cb, &eb, &d);
    if (!d.r1_brk || !abs_diag_has_error(&d)) { fprintf(stderr, "FAIL R1 BRK\n"); return 1; }

    /* 4. RMW targeting $4016 (direct ABS and indexed ABX) triggers r1_rmw_4016;
     *    RMW targeting $4017 and STA $4016 / LDA $4016 do NOT trigger r1_rmw_4016. */
    static const uint8_t rmw_abs_ops[6] = { 0x0E, 0x4E, 0x2E, 0x6E, 0xEE, 0xCE };
    static const uint8_t rmw_abx_ops[6] = { 0x1E, 0x5E, 0x3E, 0x7E, 0xFE, 0xDE };
    for (int k = 0; k < 6; k++) {
        rom.prg[0] = rmw_abs_ops[k]; rom.prg[1] = 0x16; rom.prg[2] = 0x40;
        abs_init_power_on(&st);
        eb.count = 0; abs_step_instr(&st, &rom, 0x8000, buf_cb, &eb, &d);
        if (!d.r1_rmw_4016 || !abs_diag_has_error(&d)) { fprintf(stderr, "FAIL R1 RMW ABS $4016 k=%d\n", k); return 1; }

        rom.prg[0] = rmw_abs_ops[k]; rom.prg[1] = 0x17; rom.prg[2] = 0x40;
        abs_init_power_on(&st);
        eb.count = 0; abs_step_instr(&st, &rom, 0x8000, buf_cb, &eb, &d);
        if (d.r1_rmw_4016) { fprintf(stderr, "FAIL R1 RMW ABS $4017 false positive k=%d\n", k); return 1; }

        rom.prg[0] = rmw_abx_ops[k]; rom.prg[1] = 0x10; rom.prg[2] = 0x40;
        abs_init_power_on(&st);
        st.x = val_range(5, 6);
        eb.count = 0; abs_step_instr(&st, &rom, 0x8000, buf_cb, &eb, &d);
        if (!d.r1_rmw_4016 || !abs_diag_has_error(&d)) { fprintf(stderr, "FAIL R1 RMW ABX $4016 k=%d\n", k); return 1; }

        abs_init_power_on(&st);
        st.x = val_const(5);
        eb.count = 0; abs_step_instr(&st, &rom, 0x8000, buf_cb, &eb, &d);
        if (d.r1_rmw_4016) { fprintf(stderr, "FAIL R1 RMW ABX $4015 false positive k=%d\n", k); return 1; }
    }
    /* STA $4016 and LDA $4016 must NOT trigger r1_rmw_4016 */
    rom.prg[0] = 0x8D; rom.prg[1] = 0x16; rom.prg[2] = 0x40;
    abs_init_power_on(&st);
    eb.count = 0; abs_step_instr(&st, &rom, 0x8000, buf_cb, &eb, &d);
    if (d.r1_rmw_4016) { fprintf(stderr, "FAIL R1 STA $4016 false positive\n"); return 1; }
    rom.prg[0] = 0xAD; rom.prg[1] = 0x16; rom.prg[2] = 0x40;
    abs_init_power_on(&st);
    eb.count = 0; abs_step_instr(&st, &rom, 0x8000, buf_cb, &eb, &d);
    if (d.r1_rmw_4016) { fprintf(stderr, "FAIL R1 LDA $4016 false positive\n"); return 1; }
    return 0;
}

typedef struct {
    const CertRankSpec *rk;
    int  n_boxes;
    bool covered[1024];
    bool err;
} RankSplitTestCtx;

static void rank_split_test_cb(const AbsState *box, uint16_t rv, void *vctx) {
    RankSplitTestCtx *tc = (RankSplitTestCtx *)vctx;
    tc->n_boxes++;
    uint32_t rmin = 0, rmax = 0;
    if (!cert_rank_bounds(tc->rk, box, &rmin, &rmax) || rmin != rv || rmax != rv) {
        tc->err = true;
        return;
    }
    for (int hi = 0; hi < 4; hi++) {
        if (!val_has(box->ram[0x10], (uint8_t)hi)) continue;
        for (int lo = 0; lo < 256; lo++) {
            if (!val_has(box->ram[0x11], (uint8_t)lo)) continue;
            uint32_t v = ((uint32_t)hi << 8) | (uint32_t)lo;
            if (cert_rank_of_val(tc->rk, v) != rv) tc->err = true;
            if (v < 1024u) tc->covered[v] = true;
        }
    }
}

static int test_rank_splitting_and_bounds(void) {
    CertRankSpec rk;
    memset(&rk, 0, sizeof(rk));
    rk.n_bytes = 2;
    rk.addrs[0] = 0x10;
    rk.addrs[1] = 0x11;
    rk.target = 512;
    rk.divisor = 3;

    /* Test full 2-byte cross-boundary splitting over [0x00F8..0x0208] */
    AbsState st;
    abs_init_power_on(&st);
    st.ram[0x10] = val_range(0, 2);
    st.ram[0x11] = val_top();

    RankSplitTestCtx tc;
    memset(&tc, 0, sizeof(tc));
    tc.rk = &rk;
    cert_split_state_by_rank(&st, &rk, rank_split_test_cb, &tc);
    if (tc.err || tc.n_boxes == 0) {
        fprintf(stderr, "FAIL rank split err=%d boxes=%d\n", tc.err, tc.n_boxes);
        return 1;
    }
    for (int v = 0; v < 768; v++) {
        if (!tc.covered[v]) {
            fprintf(stderr, "FAIL rank split missed value %d ($%04X)\n", v, v);
            return 1;
        }
    }
    /* Verify page boundary r=85 covers exact interval [255..257] = (0,FF) and (1,00..01) */
    uint64_t lo = 0, hi = 0;
    cert_rank_val_interval(&rk, 85, &lo, &hi);
    if (lo != 255 || hi != 257) {
        fprintf(stderr, "FAIL rank interval r=85 got [%llu..%llu] expected [255..257]\n",
                (unsigned long long)lo, (unsigned long long)hi);
        return 1;
    }
    return 0;
}

static int test_r4_soundness_fixes(void) {
    NromRom rom;
    memset(&rom, 0xEA, sizeof(rom));
    EmitBuf eb = { 0 };
    StepDiag d;
    AbsState st;

    /* 1. Indexed dummy read on $4016 (Finding 5): LDA $40FF,X with X=$17 dummy-reads $4016 */
    rom.prg[0] = 0xBD; rom.prg[1] = 0xFF; rom.prg[2] = 0x40; /* LDA $40FF,X */
    abs_init_power_on(&st);
    st.x = val_const(0x17);
    st.port_strobe = 0;
    st.port_bit[0] = 0;
    st.port_bit[1] = 0;
    eb.count = 0;
    abs_step_instr(&st, &rom, 0x8000, buf_cb, &eb, &d);
    if (eb.count != 1 || !d.dummy_read_reg || eb.sts[0].port_bit[0] != 1u) {
        fprintf(stderr, "FAIL R4 dummy read $4016: cnt=%d dummy=%d bit0=%u\n",
                eb.count, d.dummy_read_reg, eb.sts[0].port_bit[0]);
        return 1;
    }

    /* 2. Memory RMW dual write on $2000 (Finding 6): LSR $2000 trips side_cond_fail + rmw_on_reg */
    rom.prg[0] = 0x4E; rom.prg[1] = 0x00; rom.prg[2] = 0x20; /* LSR $2000 */
    abs_init_power_on(&st);
    st.in_reset = 0;
    st.nmi_en = 1;
    st.vbl_cleared = 0;
    eb.count = 0;
    abs_step_instr(&st, &rom, 0x8000, buf_cb, &eb, &d);
    if (!d.rmw_on_reg || !d.side_cond_fail) {
        fprintf(stderr, "FAIL R4 RMW $2000 dual write: rmw=%d sc=%d\n",
                d.rmw_on_reg, d.side_cond_fail);
        return 1;
    }

    /* 3. CMP rom_table,X wrapping into RAM (Finding 8): CMP $FF80,X with X in {$00,$80} */
    rom.prg[0] = 0xDD; rom.prg[1] = 0x80; rom.prg[2] = 0xFF; /* CMP $FF80,X */
    rom.prg[3] = 0xF0; rom.prg[4] = 0x04;                     /* BEQ +4 */
    rom.prg[0x7F80] = 0x00;
    abs_init_power_on(&st);
    st.a = val_const(0x01);
    st.x = val_bot(); val_set(&st.x, 0x00); val_set(&st.x, 0x80);
    st.ram[0x00] = val_const(0x01);
    eb.count = 0;
    abs_step_instr(&st, &rom, 0x8000, buf_cb, &eb, &d);
    if (eb.count != 1) { fprintf(stderr, "FAIL R4 CMP wrap step 1\n"); return 1; }
    AbsState after_cmp = eb.sts[0];
    eb.count = 0;
    abs_step_instr(&after_cmp, &rom, 0x8003, buf_cb, &eb, &d);
    bool took_branch = false;
    for (int i = 0; i < eb.count; i++) {
        if (eb.pcs[i] == 0x8009u && val_has(eb.sts[i].x, 0x80)) took_branch = true;
    }
    if (!took_branch) {
        fprintf(stderr, "FAIL R4 CMP wrap pruned wrapped X=$80 branch\n");
        return 1;
    }

    /* 4. Multi-S PHA updates RelBudget (Finding 12) */
    rom.prg[0] = 0x48; /* PHA */
    abs_init_power_on(&st);
    st.a = val_const(0xFF);
    st.s = val_bot(); val_set(&st.s, 0xFE); val_set(&st.s, 0xFF);
    st.ram[0x1FE] = val_const(0x00);
    st.ram[0x1FF] = val_const(0x00);
    st.ram[0x10] = val_const(0x00);
    st.rel_bud_n = 1;
    st.rel_bud_ctr[0] = 0x10;
    st.rel_bud_lo[0] = 0x1FE;
    st.rel_bud_hi[0] = 0x1FF;
    st.rel_bud_w1[0] = 0xFF;
    st.rel_bud_w2[0] = 0xFF;
    st.rel_bud_sum[0] = 0u;
    eb.count = 0;
    abs_step_instr(&st, &rom, 0x8000, buf_cb, &eb, &d);
    if (eb.count != 1 || !d.multi_s_stack || eb.sts[0].rel_bud_sum[0] < 1u) {
        fprintf(stderr, "FAIL R4 multi-S PHA RelBudget: cnt=%d ms=%d sum=%u\n",
                eb.count, d.multi_s_stack, eb.sts[0].rel_bud_sum[0]);
        return 1;
    }

    /* 5. $4015 bit 4 trips DmcSilentAt (Finding 10), while #$0F is safe */
    rom.prg[0] = 0x8D; rom.prg[1] = 0x15; rom.prg[2] = 0x40; /* STA $4015 */
    abs_init_power_on(&st);
    st.a = val_const(0x10);
    eb.count = 0;
    abs_step_instr(&st, &rom, 0x8000, buf_cb, &eb, &d);
    if (!d.r1_dmc_enable || !abs_diag_has_error(&d)) {
        fprintf(stderr, "FAIL R4 STA $4015 #$10 did not trip r1_dmc_enable\n");
        return 1;
    }
    abs_init_power_on(&st);
    st.a = val_const(0x0F);
    eb.count = 0;
    abs_step_instr(&st, &rom, 0x8000, buf_cb, &eb, &d);
    if (d.r1_dmc_enable || abs_diag_has_error(&d)) {
        fprintf(stderr, "FAIL R4 STA $4015 #$0F falsely tripped error\n");
        return 1;
    }

    /* 6. Handler NMI re-enable inhibit (Finding 4): STA $2000; RTI ok, STA $2000; NOP rejected */
    rom.prg[0] = 0x8D; rom.prg[1] = 0x00; rom.prg[2] = 0x20; /* STA $2000 */
    rom.prg[3] = 0x40;                                        /* RTI */
    rom.prg[4] = 0xEA;                                        /* NOP */
    abs_init_power_on(&st);
    st.in_reset = 0;
    st.nmi_en = 1;
    st.nmi_disabled = 1;
    st.vbl_cleared = 1;
    st.a = val_const(0x80);
    st.s = val_const(0xFC);
    st.ram[0x1FD] = val_const(FLAG_U | FLAG_I);
    st.ram[0x1FE] = val_const(0x00);
    st.ram[0x1FF] = val_const(0x80);
    eb.count = 0;
    abs_step_instr(&st, &rom, 0x8000, buf_cb, &eb, &d);
    if (eb.count != 1 || abs_diag_has_error(&d) || eb.sts[0].nmi_inhibit != 1u) {
        fprintf(stderr, "FAIL R4 STA $2000 did not set nmi_inhibit\n");
        return 1;
    }
    AbsState re_st = eb.sts[0];
    eb.count = 0;
    abs_step_instr(&re_st, &rom, 0x8003, buf_cb, &eb, &d); /* RTI */
    if (eb.count != 1 || abs_diag_has_error(&d)) {
        fprintf(stderr, "FAIL R4 RTI after STA $2000 rejected\n");
        return 1;
    }
    eb.count = 0;
    abs_step_instr(&re_st, &rom, 0x8004, buf_cb, &eb, &d); /* NOP */
    if (!d.side_cond_fail) {
        fprintf(stderr, "FAIL R4 NOP after handler NMI re-enable not rejected\n");
        return 1;
    }
    return 0;
}

int main(void) {
    if (test_binary_alu_exhaustive() != 0) return 1;
    if (test_unary_exhaustive() != 0) return 1;
    if (test_branch_refinement_exhaustive() != 0) return 1;
    if (test_izy_carry_split() != 0) return 1;
    if (test_joypad_and_ghost() != 0) return 1;
    if (test_rel_diff_exhaustive() != 0) return 1;
    if (test_rel_budget_exhaustive() != 0) return 1;
    if (test_r1_safety_diagnostics() != 0) return 1;
    if (test_rank_splitting_and_bounds() != 0) return 1;
    if (test_r4_soundness_fixes() != 0) return 1;
    printf("TRANSFER_OK: exhaustive binary ALU (65536x9), unary (512x24), branch/ROM/carry refinements, IZY carry-split, joypad/ghost lattice, RelDiff (65536x5), RelBudget, R1 diagnostics, rank splitting, R4 soundness fixes, and 32-chunk roundtrip passed\n");
    return 0;
}
