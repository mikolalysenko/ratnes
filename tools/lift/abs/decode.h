#ifndef LIFT_ABS_DECODE_H
#define LIFT_ABS_DECODE_H

#include <stdint.h>

/*
 * Official 151 NMOS 6502 (Ricoh 2A03) opcodes.
 * Matches crates/cpu/specs/Instructions.antt.
 * Reference: https://www.nesdev.org/wiki/Instruction_reference
 * Reference: https://www.nesdev.org/obelisk-6502-guide/reference.html
 */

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
    /* Read / ALU */
    OP_ORA, OP_AND, OP_EOR, OP_ADC, OP_SBC,
    OP_CMP, OP_CPX, OP_CPY, OP_BIT,
    OP_LDA, OP_LDX, OP_LDY,
    /* Stores */
    OP_STA, OP_STX, OP_STY,
    /* RMW (memory or accumulator) */
    OP_ASL, OP_LSR, OP_ROL, OP_ROR, OP_INC, OP_DEC,
    /* Implied reg / transfer */
    OP_INX, OP_INY, OP_DEX, OP_DEY,
    OP_TAX, OP_TAY, OP_TSX, OP_TXA, OP_TXS, OP_TYA,
    /* Flags & NOP */
    OP_CLC, OP_CLD, OP_CLI, OP_CLV, OP_SEC, OP_SED, OP_SEI, OP_NOP,
    /* Stack */
    OP_PHA, OP_PHP, OP_PLA, OP_PLP,
    /* Branches */
    OP_BPL, OP_BMI, OP_BVC, OP_BVS, OP_BCC, OP_BCS, OP_BNE, OP_BEQ,
    /* Control flow */
    OP_JMP, OP_JSR, OP_RTS, OP_RTI, OP_BRK
} OpKind;

typedef struct {
    uint8_t op;
    uint8_t mode;
} DecodedOp;

static const DecodedOp DECODE_TABLE[256] = {
    /* 0x00 */ {OP_BRK, AM_BRK}, {OP_ORA, AM_IZX}, {OP_ILL, AM_ILL}, {OP_ILL, AM_ILL},
    /* 0x04 */ {OP_ILL, AM_ILL}, {OP_ORA, AM_ZP},  {OP_ASL, AM_ZP},  {OP_ILL, AM_ILL},
    /* 0x08 */ {OP_PHP, AM_IMP}, {OP_ORA, AM_IMM}, {OP_ASL, AM_ACC}, {OP_ILL, AM_ILL},
    /* 0x0C */ {OP_ILL, AM_ILL}, {OP_ORA, AM_ABS}, {OP_ASL, AM_ABS}, {OP_ILL, AM_ILL},

    /* 0x10 */ {OP_BPL, AM_REL}, {OP_ORA, AM_IZY}, {OP_ILL, AM_ILL}, {OP_ILL, AM_ILL},
    /* 0x14 */ {OP_ILL, AM_ILL}, {OP_ORA, AM_ZPX}, {OP_ASL, AM_ZPX}, {OP_ILL, AM_ILL},
    /* 0x18 */ {OP_CLC, AM_IMP}, {OP_ORA, AM_ABY}, {OP_ILL, AM_ILL}, {OP_ILL, AM_ILL},
    /* 0x1C */ {OP_ILL, AM_ILL}, {OP_ORA, AM_ABX}, {OP_ASL, AM_ABX}, {OP_ILL, AM_ILL},

    /* 0x20 */ {OP_JSR, AM_JSR}, {OP_AND, AM_IZX}, {OP_ILL, AM_ILL}, {OP_ILL, AM_ILL},
    /* 0x24 */ {OP_BIT, AM_ZP},  {OP_AND, AM_ZP},  {OP_ROL, AM_ZP},  {OP_ILL, AM_ILL},
    /* 0x28 */ {OP_PLP, AM_IMP}, {OP_AND, AM_IMM}, {OP_ROL, AM_ACC}, {OP_ILL, AM_ILL},
    /* 0x2C */ {OP_BIT, AM_ABS}, {OP_AND, AM_ABS}, {OP_ROL, AM_ABS}, {OP_ILL, AM_ILL},

    /* 0x30 */ {OP_BMI, AM_REL}, {OP_AND, AM_IZY}, {OP_ILL, AM_ILL}, {OP_ILL, AM_ILL},
    /* 0x34 */ {OP_ILL, AM_ILL}, {OP_AND, AM_ZPX}, {OP_ROL, AM_ZPX}, {OP_ILL, AM_ILL},
    /* 0x38 */ {OP_SEC, AM_IMP}, {OP_AND, AM_ABY}, {OP_ILL, AM_ILL}, {OP_ILL, AM_ILL},
    /* 0x3C */ {OP_ILL, AM_ILL}, {OP_AND, AM_ABX}, {OP_ROL, AM_ABX}, {OP_ILL, AM_ILL},

    /* 0x40 */ {OP_RTI, AM_RTI}, {OP_EOR, AM_IZX}, {OP_ILL, AM_ILL}, {OP_ILL, AM_ILL},
    /* 0x44 */ {OP_ILL, AM_ILL}, {OP_EOR, AM_ZP},  {OP_LSR, AM_ZP},  {OP_ILL, AM_ILL},
    /* 0x48 */ {OP_PHA, AM_IMP}, {OP_EOR, AM_IMM}, {OP_LSR, AM_ACC}, {OP_ILL, AM_ILL},
    /* 0x4C */ {OP_JMP, AM_JMP_ABS}, {OP_EOR, AM_ABS}, {OP_LSR, AM_ABS}, {OP_ILL, AM_ILL},

    /* 0x50 */ {OP_BVC, AM_REL}, {OP_EOR, AM_IZY}, {OP_ILL, AM_ILL}, {OP_ILL, AM_ILL},
    /* 0x54 */ {OP_ILL, AM_ILL}, {OP_EOR, AM_ZPX}, {OP_LSR, AM_ZPX}, {OP_ILL, AM_ILL},
    /* 0x58 */ {OP_CLI, AM_IMP}, {OP_EOR, AM_ABY}, {OP_ILL, AM_ILL}, {OP_ILL, AM_ILL},
    /* 0x5C */ {OP_ILL, AM_ILL}, {OP_EOR, AM_ABX}, {OP_LSR, AM_ABX}, {OP_ILL, AM_ILL},

    /* 0x60 */ {OP_RTS, AM_RTS}, {OP_ADC, AM_IZX}, {OP_ILL, AM_ILL}, {OP_ILL, AM_ILL},
    /* 0x64 */ {OP_ILL, AM_ILL}, {OP_ADC, AM_ZP},  {OP_ROR, AM_ZP},  {OP_ILL, AM_ILL},
    /* 0x68 */ {OP_PLA, AM_IMP}, {OP_ADC, AM_IMM}, {OP_ROR, AM_ACC}, {OP_ILL, AM_ILL},
    /* 0x6C */ {OP_JMP, AM_JMP_IND}, {OP_ADC, AM_ABS}, {OP_ROR, AM_ABS}, {OP_ILL, AM_ILL},

    /* 0x70 */ {OP_BVS, AM_REL}, {OP_ADC, AM_IZY}, {OP_ILL, AM_ILL}, {OP_ILL, AM_ILL},
    /* 0x74 */ {OP_ILL, AM_ILL}, {OP_ADC, AM_ZPX}, {OP_ROR, AM_ZPX}, {OP_ILL, AM_ILL},
    /* 0x78 */ {OP_SEI, AM_IMP}, {OP_ADC, AM_ABY}, {OP_ILL, AM_ILL}, {OP_ILL, AM_ILL},
    /* 0x7C */ {OP_ILL, AM_ILL}, {OP_ADC, AM_ABX}, {OP_ROR, AM_ABX}, {OP_ILL, AM_ILL},

    /* 0x80 */ {OP_ILL, AM_ILL}, {OP_STA, AM_IZX}, {OP_ILL, AM_ILL}, {OP_ILL, AM_ILL},
    /* 0x84 */ {OP_STY, AM_ZP},  {OP_STA, AM_ZP},  {OP_STX, AM_ZP},  {OP_ILL, AM_ILL},
    /* 0x88 */ {OP_DEY, AM_IMP}, {OP_ILL, AM_ILL}, {OP_TXA, AM_IMP}, {OP_ILL, AM_ILL},
    /* 0x8C */ {OP_STY, AM_ABS}, {OP_STA, AM_ABS}, {OP_STX, AM_ABS}, {OP_ILL, AM_ILL},

    /* 0x90 */ {OP_BCC, AM_REL}, {OP_STA, AM_IZY}, {OP_ILL, AM_ILL}, {OP_ILL, AM_ILL},
    /* 0x94 */ {OP_STY, AM_ZPX}, {OP_STA, AM_ZPX}, {OP_STX, AM_ZPY}, {OP_ILL, AM_ILL},
    /* 0x98 */ {OP_TYA, AM_IMP}, {OP_STA, AM_ABY}, {OP_TXS, AM_IMP}, {OP_ILL, AM_ILL},
    /* 0x9C */ {OP_ILL, AM_ILL}, {OP_STA, AM_ABX}, {OP_ILL, AM_ILL}, {OP_ILL, AM_ILL},

    /* 0xA0 */ {OP_LDY, AM_IMM}, {OP_LDA, AM_IZX}, {OP_LDX, AM_IMM}, {OP_ILL, AM_ILL},
    /* 0xA4 */ {OP_LDY, AM_ZP},  {OP_LDA, AM_ZP},  {OP_LDX, AM_ZP},  {OP_ILL, AM_ILL},
    /* 0xA8 */ {OP_TAY, AM_IMP}, {OP_LDA, AM_IMM}, {OP_TAX, AM_IMP}, {OP_ILL, AM_ILL},
    /* 0xAC */ {OP_LDY, AM_ABS}, {OP_LDA, AM_ABS}, {OP_LDX, AM_ABS}, {OP_ILL, AM_ILL},

    /* 0xB0 */ {OP_BCS, AM_REL}, {OP_LDA, AM_IZY}, {OP_ILL, AM_ILL}, {OP_ILL, AM_ILL},
    /* 0xB4 */ {OP_LDY, AM_ZPX}, {OP_LDA, AM_ZPX}, {OP_LDX, AM_ZPY}, {OP_ILL, AM_ILL},
    /* 0xB8 */ {OP_CLV, AM_IMP}, {OP_LDA, AM_ABY}, {OP_TSX, AM_IMP}, {OP_ILL, AM_ILL},
    /* 0xBC */ {OP_LDY, AM_ABX}, {OP_LDA, AM_ABX}, {OP_LDX, AM_ABY}, {OP_ILL, AM_ILL},

    /* 0xC0 */ {OP_CPY, AM_IMM}, {OP_CMP, AM_IZX}, {OP_ILL, AM_ILL}, {OP_ILL, AM_ILL},
    /* 0xC4 */ {OP_CPY, AM_ZP},  {OP_CMP, AM_ZP},  {OP_DEC, AM_ZP},  {OP_ILL, AM_ILL},
    /* 0xC8 */ {OP_INY, AM_IMP}, {OP_CMP, AM_IMM}, {OP_DEX, AM_IMP}, {OP_ILL, AM_ILL},
    /* 0xCC */ {OP_CPY, AM_ABS}, {OP_CMP, AM_ABS}, {OP_DEC, AM_ABS}, {OP_ILL, AM_ILL},

    /* 0xD0 */ {OP_BNE, AM_REL}, {OP_CMP, AM_IZY}, {OP_ILL, AM_ILL}, {OP_ILL, AM_ILL},
    /* 0xD4 */ {OP_ILL, AM_ILL}, {OP_CMP, AM_ZPX}, {OP_DEC, AM_ZPX}, {OP_ILL, AM_ILL},
    /* 0xD8 */ {OP_CLD, AM_IMP}, {OP_CMP, AM_ABY}, {OP_ILL, AM_ILL}, {OP_ILL, AM_ILL},
    /* 0xDC */ {OP_ILL, AM_ILL}, {OP_CMP, AM_ABX}, {OP_DEC, AM_ABX}, {OP_ILL, AM_ILL},

    /* 0xE0 */ {OP_CPX, AM_IMM}, {OP_SBC, AM_IZX}, {OP_ILL, AM_ILL}, {OP_ILL, AM_ILL},
    /* 0xE4 */ {OP_CPX, AM_ZP},  {OP_SBC, AM_ZP},  {OP_INC, AM_ZP},  {OP_ILL, AM_ILL},
    /* 0xE8 */ {OP_INX, AM_IMP}, {OP_SBC, AM_IMM}, {OP_NOP, AM_IMP}, {OP_ILL, AM_ILL},
    /* 0xEC */ {OP_CPX, AM_ABS}, {OP_SBC, AM_ABS}, {OP_INC, AM_ABS}, {OP_ILL, AM_ILL},

    /* 0xF0 */ {OP_BEQ, AM_REL}, {OP_SBC, AM_IZY}, {OP_ILL, AM_ILL}, {OP_ILL, AM_ILL},
    /* 0xF4 */ {OP_ILL, AM_ILL}, {OP_SBC, AM_ZPX}, {OP_INC, AM_ZPX}, {OP_ILL, AM_ILL},
    /* 0xF8 */ {OP_SED, AM_IMP}, {OP_SBC, AM_ABY}, {OP_ILL, AM_ILL}, {OP_ILL, AM_ILL},
    /* 0xFC */ {OP_ILL, AM_ILL}, {OP_SBC, AM_ABX}, {OP_INC, AM_ABX}, {OP_ILL, AM_ILL},
};

#endif /* LIFT_ABS_DECODE_H */
