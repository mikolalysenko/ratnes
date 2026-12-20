#ifndef LIFT_VSA_CPU6502_H
#define LIFT_VSA_CPU6502_H

#include <stdint.h>
#include <stdbool.h>

/*
 * Official NMOS 6502 (Ricoh 2A03) instruction tables.
 * Reference: https://www.nesdev.org/wiki/Instruction_reference
 * Reference: https://www.nesdev.org/6502_cpu.txt
 * Binary-mode ADC/SBC only (2A03 has no BCD mode).
 */

enum {
    FLAG_C = 0x01,
    FLAG_Z = 0x02,
    FLAG_I = 0x04,
    FLAG_D = 0x08,
    FLAG_B = 0x10,
    FLAG_U = 0x20,
    FLAG_V = 0x40,
    FLAG_N = 0x80
};

typedef enum {
    AM_ILL = 0,
    AM_IMP,
    AM_ACC,
    AM_IMM,
    AM_ZP,
    AM_ZPX,
    AM_ZPY,
    AM_ABS,
    AM_ABX,
    AM_ABY,
    AM_IZX,
    AM_IZY,
    AM_REL,
    AM_JMP_ABS,
    AM_JMP_IND,
    AM_JSR,
    AM_RTS,
    AM_RTI,
    AM_BRK
} AddrMode;

typedef enum {
    OP_ILL = 0,
    /* Read / ALU / Load */
    OP_ORA, OP_AND, OP_EOR, OP_ADC, OP_SBC,
    OP_CMP, OP_CPX, OP_CPY, OP_BIT,
    OP_LDA, OP_LDX, OP_LDY,
    /* Store */
    OP_STA, OP_STX, OP_STY,
    /* RMW / Acc shifts */
    OP_ASL, OP_LSR, OP_ROL, OP_ROR, OP_INC, OP_DEC,
    /* Implied reg/flag */
    OP_INX, OP_INY, OP_DEX, OP_DEY,
    OP_TAX, OP_TAY, OP_TSX, OP_TXA, OP_TXS, OP_TYA,
    OP_CLC, OP_CLD, OP_CLI, OP_CLV, OP_SEC, OP_SED, OP_SEI,
    OP_NOP,
    /* Stack */
    OP_PHA, OP_PHP, OP_PLA, OP_PLP,
    /* Branches */
    OP_BPL, OP_BMI, OP_BVC, OP_BVS, OP_BCC, OP_BCS, OP_BNE, OP_BEQ,
    /* Control flow */
    OP_JMP, OP_JSR, OP_RTS, OP_RTI, OP_BRK
} OpKind;

typedef struct {
    OpKind   op;
    AddrMode mode;
    uint8_t  len;
    const char *name;
} InstrInfo;

static inline uint8_t mode_len(AddrMode m) {
    switch (m) {
        case AM_IMP: case AM_ACC: case AM_RTS: case AM_RTI: case AM_BRK:
            return 1;
        case AM_IMM: case AM_ZP: case AM_ZPX: case AM_ZPY:
        case AM_IZX: case AM_IZY: case AM_REL:
            return 2;
        case AM_ABS: case AM_ABX: case AM_ABY:
        case AM_JMP_ABS: case AM_JMP_IND: case AM_JSR:
            return 3;
        default:
            return 1;
    }
}

static const InstrInfo CPU6502_TABLE[256] = {
    /* 0x00 */
    [0x00] = { OP_BRK, AM_BRK,     1, "BRK" },
    [0x01] = { OP_ORA, AM_IZX,     2, "ORA" },
    [0x05] = { OP_ORA, AM_ZP,      2, "ORA" },
    [0x06] = { OP_ASL, AM_ZP,      2, "ASL" },
    [0x08] = { OP_PHP, AM_IMP,     1, "PHP" },
    [0x09] = { OP_ORA, AM_IMM,     2, "ORA" },
    [0x0A] = { OP_ASL, AM_ACC,     1, "ASL" },
    [0x0D] = { OP_ORA, AM_ABS,     3, "ORA" },
    [0x0E] = { OP_ASL, AM_ABS,     3, "ASL" },
    /* 0x10 */
    [0x10] = { OP_BPL, AM_REL,     2, "BPL" },
    [0x11] = { OP_ORA, AM_IZY,     2, "ORA" },
    [0x15] = { OP_ORA, AM_ZPX,     2, "ORA" },
    [0x16] = { OP_ASL, AM_ZPX,     2, "ASL" },
    [0x18] = { OP_CLC, AM_IMP,     1, "CLC" },
    [0x19] = { OP_ORA, AM_ABY,     3, "ORA" },
    [0x1D] = { OP_ORA, AM_ABX,     3, "ORA" },
    [0x1E] = { OP_ASL, AM_ABX,     3, "ASL" },
    /* 0x20 */
    [0x20] = { OP_JSR, AM_JSR,     3, "JSR" },
    [0x21] = { OP_AND, AM_IZX,     2, "AND" },
    [0x24] = { OP_BIT, AM_ZP,      2, "BIT" },
    [0x25] = { OP_AND, AM_ZP,      2, "AND" },
    [0x26] = { OP_ROL, AM_ZP,      2, "ROL" },
    [0x28] = { OP_PLP, AM_IMP,     1, "PLP" },
    [0x29] = { OP_AND, AM_IMM,     2, "AND" },
    [0x2A] = { OP_ROL, AM_ACC,     1, "ROL" },
    [0x2C] = { OP_BIT, AM_ABS,     3, "BIT" },
    [0x2D] = { OP_AND, AM_ABS,     3, "AND" },
    [0x2E] = { OP_ROL, AM_ABS,     3, "ROL" },
    /* 0x30 */
    [0x30] = { OP_BMI, AM_REL,     2, "BMI" },
    [0x31] = { OP_AND, AM_IZY,     2, "AND" },
    [0x35] = { OP_AND, AM_ZPX,     2, "AND" },
    [0x36] = { OP_ROL, AM_ZPX,     2, "ROL" },
    [0x38] = { OP_SEC, AM_IMP,     1, "SEC" },
    [0x39] = { OP_AND, AM_ABY,     3, "AND" },
    [0x3D] = { OP_AND, AM_ABX,     3, "AND" },
    [0x3E] = { OP_ROL, AM_ABX,     3, "ROL" },
    /* 0x40 */
    [0x40] = { OP_RTI, AM_RTI,     1, "RTI" },
    [0x41] = { OP_EOR, AM_IZX,     2, "EOR" },
    [0x45] = { OP_EOR, AM_ZP,      2, "EOR" },
    [0x46] = { OP_LSR, AM_ZP,      2, "LSR" },
    [0x48] = { OP_PHA, AM_IMP,     1, "PHA" },
    [0x49] = { OP_EOR, AM_IMM,     2, "EOR" },
    [0x4A] = { OP_LSR, AM_ACC,     1, "LSR" },
    [0x4C] = { OP_JMP, AM_JMP_ABS, 3, "JMP" },
    [0x4D] = { OP_EOR, AM_ABS,     3, "EOR" },
    [0x4E] = { OP_LSR, AM_ABS,     3, "LSR" },
    /* 0x50 */
    [0x50] = { OP_BVC, AM_REL,     2, "BVC" },
    [0x51] = { OP_EOR, AM_IZY,     2, "EOR" },
    [0x55] = { OP_EOR, AM_ZPX,     2, "EOR" },
    [0x56] = { OP_LSR, AM_ZPX,     2, "LSR" },
    [0x58] = { OP_CLI, AM_IMP,     1, "CLI" },
    [0x59] = { OP_EOR, AM_ABY,     3, "EOR" },
    [0x5D] = { OP_EOR, AM_ABX,     3, "EOR" },
    [0x5E] = { OP_LSR, AM_ABX,     3, "LSR" },
    /* 0x60 */
    [0x60] = { OP_RTS, AM_RTS,     1, "RTS" },
    [0x61] = { OP_ADC, AM_IZX,     2, "ADC" },
    [0x65] = { OP_ADC, AM_ZP,      2, "ADC" },
    [0x66] = { OP_ROR, AM_ZP,      2, "ROR" },
    [0x68] = { OP_PLA, AM_IMP,     1, "PLA" },
    [0x69] = { OP_ADC, AM_IMM,     2, "ADC" },
    [0x6A] = { OP_ROR, AM_ACC,     1, "ROR" },
    [0x6C] = { OP_JMP, AM_JMP_IND, 3, "JMP" },
    [0x6D] = { OP_ADC, AM_ABS,     3, "ADC" },
    [0x6E] = { OP_ROR, AM_ABS,     3, "ROR" },
    /* 0x70 */
    [0x70] = { OP_BVS, AM_REL,     2, "BVS" },
    [0x71] = { OP_ADC, AM_IZY,     2, "ADC" },
    [0x75] = { OP_ADC, AM_ZPX,     2, "ADC" },
    [0x76] = { OP_ROR, AM_ZPX,     2, "ROR" },
    [0x78] = { OP_SEI, AM_IMP,     1, "SEI" },
    [0x79] = { OP_ADC, AM_ABY,     3, "ADC" },
    [0x7D] = { OP_ADC, AM_ABX,     3, "ADC" },
    [0x7E] = { OP_ROR, AM_ABX,     3, "ROR" },
    /* 0x80 */
    [0x81] = { OP_STA, AM_IZX,     2, "STA" },
    [0x84] = { OP_STY, AM_ZP,      2, "STY" },
    [0x85] = { OP_STA, AM_ZP,      2, "STA" },
    [0x86] = { OP_STX, AM_ZP,      2, "STX" },
    [0x88] = { OP_DEY, AM_IMP,     1, "DEY" },
    [0x8A] = { OP_TXA, AM_IMP,     1, "TXA" },
    [0x8C] = { OP_STY, AM_ABS,     3, "STY" },
    [0x8D] = { OP_STA, AM_ABS,     3, "STA" },
    [0x8E] = { OP_STX, AM_ABS,     3, "STX" },
    /* 0x90 */
    [0x90] = { OP_BCC, AM_REL,     2, "BCC" },
    [0x91] = { OP_STA, AM_IZY,     2, "STA" },
    [0x94] = { OP_STY, AM_ZPX,     2, "STY" },
    [0x95] = { OP_STA, AM_ZPX,     2, "STA" },
    [0x96] = { OP_STX, AM_ZPY,     2, "STX" },
    [0x98] = { OP_TYA, AM_IMP,     1, "TYA" },
    [0x99] = { OP_STA, AM_ABY,     3, "STA" },
    [0x9A] = { OP_TXS, AM_IMP,     1, "TXS" },
    [0x9D] = { OP_STA, AM_ABX,     3, "STA" },
    /* 0xA0 */
    [0xA0] = { OP_LDY, AM_IMM,     2, "LDY" },
    [0xA1] = { OP_LDA, AM_IZX,     2, "LDA" },
    [0xA2] = { OP_LDX, AM_IMM,     2, "LDX" },
    [0xA4] = { OP_LDY, AM_ZP,      2, "LDY" },
    [0xA5] = { OP_LDA, AM_ZP,      2, "LDA" },
    [0xA6] = { OP_LDX, AM_ZP,      2, "LDX" },
    [0xA8] = { OP_TAY, AM_IMP,     1, "TAY" },
    [0xA9] = { OP_LDA, AM_IMM,     2, "LDA" },
    [0xAA] = { OP_TAX, AM_IMP,     1, "TAX" },
    [0xAC] = { OP_LDY, AM_ABS,     3, "LDY" },
    [0xAD] = { OP_LDA, AM_ABS,     3, "LDA" },
    [0xAE] = { OP_LDX, AM_ABS,     3, "LDX" },
    /* 0xB0 */
    [0xB0] = { OP_BCS, AM_REL,     2, "BCS" },
    [0xB1] = { OP_LDA, AM_IZY,     2, "LDA" },
    [0xB4] = { OP_LDY, AM_ZPX,     2, "LDY" },
    [0xB5] = { OP_LDA, AM_ZPX,     2, "LDA" },
    [0xB6] = { OP_LDX, AM_ZPY,     2, "LDX" },
    [0xB8] = { OP_CLV, AM_IMP,     1, "CLV" },
    [0xB9] = { OP_LDA, AM_ABY,     3, "LDA" },
    [0xBA] = { OP_TSX, AM_IMP,     1, "TSX" },
    [0xBC] = { OP_LDY, AM_ABX,     3, "LDY" },
    [0xBD] = { OP_LDA, AM_ABX,     3, "LDA" },
    [0xBE] = { OP_LDX, AM_ABY,     3, "LDX" },
    /* 0xC0 */
    [0xC0] = { OP_CPY, AM_IMM,     2, "CPY" },
    [0xC1] = { OP_CMP, AM_IZX,     2, "CMP" },
    [0xC4] = { OP_CPY, AM_ZP,      2, "CPY" },
    [0xC5] = { OP_CMP, AM_ZP,      2, "CMP" },
    [0xC6] = { OP_DEC, AM_ZP,      2, "DEC" },
    [0xC8] = { OP_INY, AM_IMP,     1, "INY" },
    [0xC9] = { OP_CMP, AM_IMM,     2, "CMP" },
    [0xCA] = { OP_DEX, AM_IMP,     1, "DEX" },
    [0xCC] = { OP_CPY, AM_ABS,     3, "CPY" },
    [0xCD] = { OP_CMP, AM_ABS,     3, "CMP" },
    [0xCE] = { OP_DEC, AM_ABS,     3, "DEC" },
    /* 0xD0 */
    [0xD0] = { OP_BNE, AM_REL,     2, "BNE" },
    [0xD1] = { OP_CMP, AM_IZY,     2, "CMP" },
    [0xD5] = { OP_CMP, AM_ZPX,     2, "CMP" },
    [0xD6] = { OP_DEC, AM_ZPX,     2, "DEC" },
    [0xD8] = { OP_CLD, AM_IMP,     1, "CLD" },
    [0xD9] = { OP_CMP, AM_ABY,     3, "CMP" },
    [0xDD] = { OP_CMP, AM_ABX,     3, "CMP" },
    [0xDE] = { OP_DEC, AM_ABX,     3, "DEC" },
    /* 0xE0 */
    [0xE0] = { OP_CPX, AM_IMM,     2, "CPX" },
    [0xE1] = { OP_SBC, AM_IZX,     2, "SBC" },
    [0xE4] = { OP_CPX, AM_ZP,      2, "CPX" },
    [0xE5] = { OP_SBC, AM_ZP,      2, "SBC" },
    [0xE6] = { OP_INC, AM_ZP,      2, "INC" },
    [0xE8] = { OP_INX, AM_IMP,     1, "INX" },
    [0xE9] = { OP_SBC, AM_IMM,     2, "SBC" },
    [0xEA] = { OP_NOP, AM_IMP,     1, "NOP" },
    [0xEC] = { OP_CPX, AM_ABS,     3, "CPX" },
    [0xED] = { OP_SBC, AM_ABS,     3, "SBC" },
    [0xEE] = { OP_INC, AM_ABS,     3, "INC" },
    /* 0xF0 */
    [0xF0] = { OP_BEQ, AM_REL,     2, "BEQ" },
    [0xF1] = { OP_SBC, AM_IZY,     2, "SBC" },
    [0xF5] = { OP_SBC, AM_ZPX,     2, "SBC" },
    [0xF6] = { OP_INC, AM_ZPX,     2, "INC" },
    [0xF8] = { OP_SED, AM_IMP,     1, "SED" },
    [0xF9] = { OP_SBC, AM_ABY,     3, "SBC" },
    [0xFD] = { OP_SBC, AM_ABX,     3, "SBC" },
    [0xFE] = { OP_INC, AM_ABX,     3, "INC" },
};

static inline bool cpu6502_is_official(uint8_t opcode) {
    return CPU6502_TABLE[opcode].op != OP_ILL;
}

static inline uint8_t cpu6502_norm_p(uint8_t p) {
    return (uint8_t)((p | FLAG_U) & (uint8_t)~FLAG_B);
}

/* Upper bound on CPU bus cycles for an official instruction (matches cpu-Bus.antt). */
static inline uint32_t cpu6502_max_cycles(InstrInfo inf) {
    bool is_rmw = (inf.op == OP_ASL || inf.op == OP_LSR || inf.op == OP_ROL ||
                   inf.op == OP_ROR || inf.op == OP_INC || inf.op == OP_DEC) &&
                  inf.mode != AM_ACC;
    switch (inf.mode) {
        case AM_IMP:
            if (inf.op == OP_PHA || inf.op == OP_PHP) return 3u;
            if (inf.op == OP_PLA || inf.op == OP_PLP) return 4u;
            return 2u;
        case AM_ACC: case AM_IMM: return 2u;
        case AM_ZP:  return is_rmw ? 5u : 3u;
        case AM_ZPX: case AM_ZPY: return is_rmw ? 6u : 4u;
        case AM_ABS: return is_rmw ? 6u : 4u;
        case AM_ABX: case AM_ABY: return is_rmw ? 7u : 5u;
        case AM_IZX: case AM_IZY: return is_rmw ? 8u : 6u;
        case AM_REL: return 4u;
        case AM_JMP_ABS: return 3u;
        case AM_JMP_IND: return 5u;
        case AM_JSR: case AM_RTS: case AM_RTI: return 6u;
        case AM_BRK: return 7u;
        default: return 8u;
    }
}

#endif /* LIFT_VSA_CPU6502_H */
