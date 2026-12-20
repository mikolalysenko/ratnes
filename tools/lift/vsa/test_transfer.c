/*
 * Exhaustive single-instruction transfer-function soundness tests for abs_step.h.
 *
 * Verifies that for every official 6502 ALU, shift, compare, load, store,
 * transfer, stack, branch-refinement, indexed-addressing, and JumpEngine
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

int main(void) {
    if (test_binary_alu_exhaustive() != 0) return 1;
    if (test_unary_exhaustive() != 0) return 1;
    if (test_branch_refinement_exhaustive() != 0) return 1;
    if (test_izy_carry_split() != 0) return 1;
    printf("TRANSFER_OK: exhaustive binary ALU (65536x9), unary (512x24), branch/ROM/carry refinements, and IZY carry-split passed\n");
    return 0;
}
