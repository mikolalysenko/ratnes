/* The processor's opcodes, written by `python3 -m tools.kit header` from tools/kit/cpu.py: don't edit.
 * That file says what the columns mean and where they come from. */
#ifndef KIT_CPU6502_H
#define KIT_CPU6502_H

typedef enum {
    AM_ILL = 0,
    AM_IMP, AM_ACC, AM_IMM, AM_ZP, AM_ZPX, AM_ZPY, AM_ABS, AM_ABX, AM_ABY, AM_IZX, AM_IZY, AM_REL,
    AM_JMP_ABS, AM_JMP_IND, AM_JSR, AM_RTS, AM_RTI, AM_BRK,
} AddrMode;

typedef enum {
    OP_ILL = 0,
    OP_ORA, OP_AND, OP_EOR, OP_ADC, OP_SBC, OP_CMP, OP_CPX, OP_CPY, OP_BIT, OP_LDA, OP_LDX, OP_LDY,
    OP_STA, OP_STX, OP_STY, OP_ASL, OP_LSR, OP_ROL, OP_ROR, OP_INC, OP_DEC, OP_INX, OP_INY, OP_DEX,
    OP_DEY, OP_TAX, OP_TAY, OP_TSX, OP_TXA, OP_TXS, OP_TYA, OP_CLC, OP_CLD, OP_CLI, OP_CLV, OP_SEC,
    OP_SED, OP_SEI, OP_NOP, OP_PHA, OP_PHP, OP_PLA, OP_PLP, OP_BPL, OP_BMI, OP_BVC, OP_BVS, OP_BCC,
    OP_BCS, OP_BNE, OP_BEQ, OP_JMP, OP_JSR, OP_RTS, OP_RTI, OP_BRK, OP_JAM, OP_SLO, OP_RLA, OP_SRE,
    OP_RRA, OP_SAX, OP_LAX, OP_DCP, OP_ISC, OP_ANC, OP_ALR, OP_ARR, OP_SBX, OP_ANE, OP_LXA, OP_LAS,
    OP_SHA, OP_SHX, OP_SHY, OP_TAS,
} OpKind;

enum { ACCESS_NONE, ACCESS_READ, ACCESS_WRITE, ACCESS_MODIFY };

/* X(code, name, mode, length, cycles, one more if a page is crossed, access, writes at the end, official) */
#define KIT_OPS(X) \
    X(0x00, BRK, BRK, 1, 7, 0, NONE, 0, 1) \
    X(0x01, ORA, IZX, 2, 6, 0, READ, 0, 1) \
    X(0x02, JAM, IMP, 1, 0, 0, NONE, 0, 0) \
    X(0x03, SLO, IZX, 2, 8, 0, MODIFY, 2, 0) \
    X(0x04, NOP, ZP, 2, 3, 0, READ, 0, 0) \
    X(0x05, ORA, ZP, 2, 3, 0, READ, 0, 1) \
    X(0x06, ASL, ZP, 2, 5, 0, MODIFY, 2, 1) \
    X(0x07, SLO, ZP, 2, 5, 0, MODIFY, 2, 0) \
    X(0x08, PHP, IMP, 1, 3, 0, NONE, 1, 1) \
    X(0x09, ORA, IMM, 2, 2, 0, NONE, 0, 1) \
    X(0x0A, ASL, ACC, 1, 2, 0, NONE, 0, 1) \
    X(0x0B, ANC, IMM, 2, 2, 0, NONE, 0, 0) \
    X(0x0C, NOP, ABS, 3, 4, 0, READ, 0, 0) \
    X(0x0D, ORA, ABS, 3, 4, 0, READ, 0, 1) \
    X(0x0E, ASL, ABS, 3, 6, 0, MODIFY, 2, 1) \
    X(0x0F, SLO, ABS, 3, 6, 0, MODIFY, 2, 0) \
    X(0x10, BPL, REL, 2, 2, 0, NONE, 0, 1) \
    X(0x11, ORA, IZY, 2, 5, 1, READ, 0, 1) \
    X(0x12, JAM, IMP, 1, 0, 0, NONE, 0, 0) \
    X(0x13, SLO, IZY, 2, 8, 0, MODIFY, 2, 0) \
    X(0x14, NOP, ZPX, 2, 4, 0, READ, 0, 0) \
    X(0x15, ORA, ZPX, 2, 4, 0, READ, 0, 1) \
    X(0x16, ASL, ZPX, 2, 6, 0, MODIFY, 2, 1) \
    X(0x17, SLO, ZPX, 2, 6, 0, MODIFY, 2, 0) \
    X(0x18, CLC, IMP, 1, 2, 0, NONE, 0, 1) \
    X(0x19, ORA, ABY, 3, 4, 1, READ, 0, 1) \
    X(0x1A, NOP, IMP, 1, 2, 0, NONE, 0, 0) \
    X(0x1B, SLO, ABY, 3, 7, 0, MODIFY, 2, 0) \
    X(0x1C, NOP, ABX, 3, 4, 1, READ, 0, 0) \
    X(0x1D, ORA, ABX, 3, 4, 1, READ, 0, 1) \
    X(0x1E, ASL, ABX, 3, 7, 0, MODIFY, 2, 1) \
    X(0x1F, SLO, ABX, 3, 7, 0, MODIFY, 2, 0) \
    X(0x20, JSR, JSR, 3, 6, 0, NONE, 0, 1) \
    X(0x21, AND, IZX, 2, 6, 0, READ, 0, 1) \
    X(0x22, JAM, IMP, 1, 0, 0, NONE, 0, 0) \
    X(0x23, RLA, IZX, 2, 8, 0, MODIFY, 2, 0) \
    X(0x24, BIT, ZP, 2, 3, 0, READ, 0, 1) \
    X(0x25, AND, ZP, 2, 3, 0, READ, 0, 1) \
    X(0x26, ROL, ZP, 2, 5, 0, MODIFY, 2, 1) \
    X(0x27, RLA, ZP, 2, 5, 0, MODIFY, 2, 0) \
    X(0x28, PLP, IMP, 1, 4, 0, NONE, 0, 1) \
    X(0x29, AND, IMM, 2, 2, 0, NONE, 0, 1) \
    X(0x2A, ROL, ACC, 1, 2, 0, NONE, 0, 1) \
    X(0x2B, ANC, IMM, 2, 2, 0, NONE, 0, 0) \
    X(0x2C, BIT, ABS, 3, 4, 0, READ, 0, 1) \
    X(0x2D, AND, ABS, 3, 4, 0, READ, 0, 1) \
    X(0x2E, ROL, ABS, 3, 6, 0, MODIFY, 2, 1) \
    X(0x2F, RLA, ABS, 3, 6, 0, MODIFY, 2, 0) \
    X(0x30, BMI, REL, 2, 2, 0, NONE, 0, 1) \
    X(0x31, AND, IZY, 2, 5, 1, READ, 0, 1) \
    X(0x32, JAM, IMP, 1, 0, 0, NONE, 0, 0) \
    X(0x33, RLA, IZY, 2, 8, 0, MODIFY, 2, 0) \
    X(0x34, NOP, ZPX, 2, 4, 0, READ, 0, 0) \
    X(0x35, AND, ZPX, 2, 4, 0, READ, 0, 1) \
    X(0x36, ROL, ZPX, 2, 6, 0, MODIFY, 2, 1) \
    X(0x37, RLA, ZPX, 2, 6, 0, MODIFY, 2, 0) \
    X(0x38, SEC, IMP, 1, 2, 0, NONE, 0, 1) \
    X(0x39, AND, ABY, 3, 4, 1, READ, 0, 1) \
    X(0x3A, NOP, IMP, 1, 2, 0, NONE, 0, 0) \
    X(0x3B, RLA, ABY, 3, 7, 0, MODIFY, 2, 0) \
    X(0x3C, NOP, ABX, 3, 4, 1, READ, 0, 0) \
    X(0x3D, AND, ABX, 3, 4, 1, READ, 0, 1) \
    X(0x3E, ROL, ABX, 3, 7, 0, MODIFY, 2, 1) \
    X(0x3F, RLA, ABX, 3, 7, 0, MODIFY, 2, 0) \
    X(0x40, RTI, RTI, 1, 6, 0, NONE, 0, 1) \
    X(0x41, EOR, IZX, 2, 6, 0, READ, 0, 1) \
    X(0x42, JAM, IMP, 1, 0, 0, NONE, 0, 0) \
    X(0x43, SRE, IZX, 2, 8, 0, MODIFY, 2, 0) \
    X(0x44, NOP, ZP, 2, 3, 0, READ, 0, 0) \
    X(0x45, EOR, ZP, 2, 3, 0, READ, 0, 1) \
    X(0x46, LSR, ZP, 2, 5, 0, MODIFY, 2, 1) \
    X(0x47, SRE, ZP, 2, 5, 0, MODIFY, 2, 0) \
    X(0x48, PHA, IMP, 1, 3, 0, NONE, 1, 1) \
    X(0x49, EOR, IMM, 2, 2, 0, NONE, 0, 1) \
    X(0x4A, LSR, ACC, 1, 2, 0, NONE, 0, 1) \
    X(0x4B, ALR, IMM, 2, 2, 0, NONE, 0, 0) \
    X(0x4C, JMP, JMP_ABS, 3, 3, 0, NONE, 0, 1) \
    X(0x4D, EOR, ABS, 3, 4, 0, READ, 0, 1) \
    X(0x4E, LSR, ABS, 3, 6, 0, MODIFY, 2, 1) \
    X(0x4F, SRE, ABS, 3, 6, 0, MODIFY, 2, 0) \
    X(0x50, BVC, REL, 2, 2, 0, NONE, 0, 1) \
    X(0x51, EOR, IZY, 2, 5, 1, READ, 0, 1) \
    X(0x52, JAM, IMP, 1, 0, 0, NONE, 0, 0) \
    X(0x53, SRE, IZY, 2, 8, 0, MODIFY, 2, 0) \
    X(0x54, NOP, ZPX, 2, 4, 0, READ, 0, 0) \
    X(0x55, EOR, ZPX, 2, 4, 0, READ, 0, 1) \
    X(0x56, LSR, ZPX, 2, 6, 0, MODIFY, 2, 1) \
    X(0x57, SRE, ZPX, 2, 6, 0, MODIFY, 2, 0) \
    X(0x58, CLI, IMP, 1, 2, 0, NONE, 0, 1) \
    X(0x59, EOR, ABY, 3, 4, 1, READ, 0, 1) \
    X(0x5A, NOP, IMP, 1, 2, 0, NONE, 0, 0) \
    X(0x5B, SRE, ABY, 3, 7, 0, MODIFY, 2, 0) \
    X(0x5C, NOP, ABX, 3, 4, 1, READ, 0, 0) \
    X(0x5D, EOR, ABX, 3, 4, 1, READ, 0, 1) \
    X(0x5E, LSR, ABX, 3, 7, 0, MODIFY, 2, 1) \
    X(0x5F, SRE, ABX, 3, 7, 0, MODIFY, 2, 0) \
    X(0x60, RTS, RTS, 1, 6, 0, NONE, 0, 1) \
    X(0x61, ADC, IZX, 2, 6, 0, READ, 0, 1) \
    X(0x62, JAM, IMP, 1, 0, 0, NONE, 0, 0) \
    X(0x63, RRA, IZX, 2, 8, 0, MODIFY, 2, 0) \
    X(0x64, NOP, ZP, 2, 3, 0, READ, 0, 0) \
    X(0x65, ADC, ZP, 2, 3, 0, READ, 0, 1) \
    X(0x66, ROR, ZP, 2, 5, 0, MODIFY, 2, 1) \
    X(0x67, RRA, ZP, 2, 5, 0, MODIFY, 2, 0) \
    X(0x68, PLA, IMP, 1, 4, 0, NONE, 0, 1) \
    X(0x69, ADC, IMM, 2, 2, 0, NONE, 0, 1) \
    X(0x6A, ROR, ACC, 1, 2, 0, NONE, 0, 1) \
    X(0x6B, ARR, IMM, 2, 2, 0, NONE, 0, 0) \
    X(0x6C, JMP, JMP_IND, 3, 5, 0, NONE, 0, 1) \
    X(0x6D, ADC, ABS, 3, 4, 0, READ, 0, 1) \
    X(0x6E, ROR, ABS, 3, 6, 0, MODIFY, 2, 1) \
    X(0x6F, RRA, ABS, 3, 6, 0, MODIFY, 2, 0) \
    X(0x70, BVS, REL, 2, 2, 0, NONE, 0, 1) \
    X(0x71, ADC, IZY, 2, 5, 1, READ, 0, 1) \
    X(0x72, JAM, IMP, 1, 0, 0, NONE, 0, 0) \
    X(0x73, RRA, IZY, 2, 8, 0, MODIFY, 2, 0) \
    X(0x74, NOP, ZPX, 2, 4, 0, READ, 0, 0) \
    X(0x75, ADC, ZPX, 2, 4, 0, READ, 0, 1) \
    X(0x76, ROR, ZPX, 2, 6, 0, MODIFY, 2, 1) \
    X(0x77, RRA, ZPX, 2, 6, 0, MODIFY, 2, 0) \
    X(0x78, SEI, IMP, 1, 2, 0, NONE, 0, 1) \
    X(0x79, ADC, ABY, 3, 4, 1, READ, 0, 1) \
    X(0x7A, NOP, IMP, 1, 2, 0, NONE, 0, 0) \
    X(0x7B, RRA, ABY, 3, 7, 0, MODIFY, 2, 0) \
    X(0x7C, NOP, ABX, 3, 4, 1, READ, 0, 0) \
    X(0x7D, ADC, ABX, 3, 4, 1, READ, 0, 1) \
    X(0x7E, ROR, ABX, 3, 7, 0, MODIFY, 2, 1) \
    X(0x7F, RRA, ABX, 3, 7, 0, MODIFY, 2, 0) \
    X(0x80, NOP, IMM, 2, 2, 0, NONE, 0, 0) \
    X(0x81, STA, IZX, 2, 6, 0, WRITE, 1, 1) \
    X(0x82, NOP, IMM, 2, 2, 0, NONE, 0, 0) \
    X(0x83, SAX, IZX, 2, 6, 0, WRITE, 1, 0) \
    X(0x84, STY, ZP, 2, 3, 0, WRITE, 1, 1) \
    X(0x85, STA, ZP, 2, 3, 0, WRITE, 1, 1) \
    X(0x86, STX, ZP, 2, 3, 0, WRITE, 1, 1) \
    X(0x87, SAX, ZP, 2, 3, 0, WRITE, 1, 0) \
    X(0x88, DEY, IMP, 1, 2, 0, NONE, 0, 1) \
    X(0x89, NOP, IMM, 2, 2, 0, NONE, 0, 0) \
    X(0x8A, TXA, IMP, 1, 2, 0, NONE, 0, 1) \
    X(0x8B, ANE, IMM, 2, 2, 0, NONE, 0, 0) \
    X(0x8C, STY, ABS, 3, 4, 0, WRITE, 1, 1) \
    X(0x8D, STA, ABS, 3, 4, 0, WRITE, 1, 1) \
    X(0x8E, STX, ABS, 3, 4, 0, WRITE, 1, 1) \
    X(0x8F, SAX, ABS, 3, 4, 0, WRITE, 1, 0) \
    X(0x90, BCC, REL, 2, 2, 0, NONE, 0, 1) \
    X(0x91, STA, IZY, 2, 6, 0, WRITE, 1, 1) \
    X(0x92, JAM, IMP, 1, 0, 0, NONE, 0, 0) \
    X(0x93, SHA, IZY, 2, 6, 0, WRITE, 1, 0) \
    X(0x94, STY, ZPX, 2, 4, 0, WRITE, 1, 1) \
    X(0x95, STA, ZPX, 2, 4, 0, WRITE, 1, 1) \
    X(0x96, STX, ZPY, 2, 4, 0, WRITE, 1, 1) \
    X(0x97, SAX, ZPY, 2, 4, 0, WRITE, 1, 0) \
    X(0x98, TYA, IMP, 1, 2, 0, NONE, 0, 1) \
    X(0x99, STA, ABY, 3, 5, 0, WRITE, 1, 1) \
    X(0x9A, TXS, IMP, 1, 2, 0, NONE, 0, 1) \
    X(0x9B, TAS, ABY, 3, 5, 0, WRITE, 1, 0) \
    X(0x9C, SHY, ABX, 3, 5, 0, WRITE, 1, 0) \
    X(0x9D, STA, ABX, 3, 5, 0, WRITE, 1, 1) \
    X(0x9E, SHX, ABY, 3, 5, 0, WRITE, 1, 0) \
    X(0x9F, SHA, ABY, 3, 5, 0, WRITE, 1, 0) \
    X(0xA0, LDY, IMM, 2, 2, 0, NONE, 0, 1) \
    X(0xA1, LDA, IZX, 2, 6, 0, READ, 0, 1) \
    X(0xA2, LDX, IMM, 2, 2, 0, NONE, 0, 1) \
    X(0xA3, LAX, IZX, 2, 6, 0, READ, 0, 0) \
    X(0xA4, LDY, ZP, 2, 3, 0, READ, 0, 1) \
    X(0xA5, LDA, ZP, 2, 3, 0, READ, 0, 1) \
    X(0xA6, LDX, ZP, 2, 3, 0, READ, 0, 1) \
    X(0xA7, LAX, ZP, 2, 3, 0, READ, 0, 0) \
    X(0xA8, TAY, IMP, 1, 2, 0, NONE, 0, 1) \
    X(0xA9, LDA, IMM, 2, 2, 0, NONE, 0, 1) \
    X(0xAA, TAX, IMP, 1, 2, 0, NONE, 0, 1) \
    X(0xAB, LXA, IMM, 2, 2, 0, NONE, 0, 0) \
    X(0xAC, LDY, ABS, 3, 4, 0, READ, 0, 1) \
    X(0xAD, LDA, ABS, 3, 4, 0, READ, 0, 1) \
    X(0xAE, LDX, ABS, 3, 4, 0, READ, 0, 1) \
    X(0xAF, LAX, ABS, 3, 4, 0, READ, 0, 0) \
    X(0xB0, BCS, REL, 2, 2, 0, NONE, 0, 1) \
    X(0xB1, LDA, IZY, 2, 5, 1, READ, 0, 1) \
    X(0xB2, JAM, IMP, 1, 0, 0, NONE, 0, 0) \
    X(0xB3, LAX, IZY, 2, 5, 1, READ, 0, 0) \
    X(0xB4, LDY, ZPX, 2, 4, 0, READ, 0, 1) \
    X(0xB5, LDA, ZPX, 2, 4, 0, READ, 0, 1) \
    X(0xB6, LDX, ZPY, 2, 4, 0, READ, 0, 1) \
    X(0xB7, LAX, ZPY, 2, 4, 0, READ, 0, 0) \
    X(0xB8, CLV, IMP, 1, 2, 0, NONE, 0, 1) \
    X(0xB9, LDA, ABY, 3, 4, 1, READ, 0, 1) \
    X(0xBA, TSX, IMP, 1, 2, 0, NONE, 0, 1) \
    X(0xBB, LAS, ABY, 3, 4, 1, READ, 0, 0) \
    X(0xBC, LDY, ABX, 3, 4, 1, READ, 0, 1) \
    X(0xBD, LDA, ABX, 3, 4, 1, READ, 0, 1) \
    X(0xBE, LDX, ABY, 3, 4, 1, READ, 0, 1) \
    X(0xBF, LAX, ABY, 3, 4, 1, READ, 0, 0) \
    X(0xC0, CPY, IMM, 2, 2, 0, NONE, 0, 1) \
    X(0xC1, CMP, IZX, 2, 6, 0, READ, 0, 1) \
    X(0xC2, NOP, IMM, 2, 2, 0, NONE, 0, 0) \
    X(0xC3, DCP, IZX, 2, 8, 0, MODIFY, 2, 0) \
    X(0xC4, CPY, ZP, 2, 3, 0, READ, 0, 1) \
    X(0xC5, CMP, ZP, 2, 3, 0, READ, 0, 1) \
    X(0xC6, DEC, ZP, 2, 5, 0, MODIFY, 2, 1) \
    X(0xC7, DCP, ZP, 2, 5, 0, MODIFY, 2, 0) \
    X(0xC8, INY, IMP, 1, 2, 0, NONE, 0, 1) \
    X(0xC9, CMP, IMM, 2, 2, 0, NONE, 0, 1) \
    X(0xCA, DEX, IMP, 1, 2, 0, NONE, 0, 1) \
    X(0xCB, SBX, IMM, 2, 2, 0, NONE, 0, 0) \
    X(0xCC, CPY, ABS, 3, 4, 0, READ, 0, 1) \
    X(0xCD, CMP, ABS, 3, 4, 0, READ, 0, 1) \
    X(0xCE, DEC, ABS, 3, 6, 0, MODIFY, 2, 1) \
    X(0xCF, DCP, ABS, 3, 6, 0, MODIFY, 2, 0) \
    X(0xD0, BNE, REL, 2, 2, 0, NONE, 0, 1) \
    X(0xD1, CMP, IZY, 2, 5, 1, READ, 0, 1) \
    X(0xD2, JAM, IMP, 1, 0, 0, NONE, 0, 0) \
    X(0xD3, DCP, IZY, 2, 8, 0, MODIFY, 2, 0) \
    X(0xD4, NOP, ZPX, 2, 4, 0, READ, 0, 0) \
    X(0xD5, CMP, ZPX, 2, 4, 0, READ, 0, 1) \
    X(0xD6, DEC, ZPX, 2, 6, 0, MODIFY, 2, 1) \
    X(0xD7, DCP, ZPX, 2, 6, 0, MODIFY, 2, 0) \
    X(0xD8, CLD, IMP, 1, 2, 0, NONE, 0, 1) \
    X(0xD9, CMP, ABY, 3, 4, 1, READ, 0, 1) \
    X(0xDA, NOP, IMP, 1, 2, 0, NONE, 0, 0) \
    X(0xDB, DCP, ABY, 3, 7, 0, MODIFY, 2, 0) \
    X(0xDC, NOP, ABX, 3, 4, 1, READ, 0, 0) \
    X(0xDD, CMP, ABX, 3, 4, 1, READ, 0, 1) \
    X(0xDE, DEC, ABX, 3, 7, 0, MODIFY, 2, 1) \
    X(0xDF, DCP, ABX, 3, 7, 0, MODIFY, 2, 0) \
    X(0xE0, CPX, IMM, 2, 2, 0, NONE, 0, 1) \
    X(0xE1, SBC, IZX, 2, 6, 0, READ, 0, 1) \
    X(0xE2, NOP, IMM, 2, 2, 0, NONE, 0, 0) \
    X(0xE3, ISC, IZX, 2, 8, 0, MODIFY, 2, 0) \
    X(0xE4, CPX, ZP, 2, 3, 0, READ, 0, 1) \
    X(0xE5, SBC, ZP, 2, 3, 0, READ, 0, 1) \
    X(0xE6, INC, ZP, 2, 5, 0, MODIFY, 2, 1) \
    X(0xE7, ISC, ZP, 2, 5, 0, MODIFY, 2, 0) \
    X(0xE8, INX, IMP, 1, 2, 0, NONE, 0, 1) \
    X(0xE9, SBC, IMM, 2, 2, 0, NONE, 0, 1) \
    X(0xEA, NOP, IMP, 1, 2, 0, NONE, 0, 1) \
    X(0xEB, SBC, IMM, 2, 2, 0, NONE, 0, 0) \
    X(0xEC, CPX, ABS, 3, 4, 0, READ, 0, 1) \
    X(0xED, SBC, ABS, 3, 4, 0, READ, 0, 1) \
    X(0xEE, INC, ABS, 3, 6, 0, MODIFY, 2, 1) \
    X(0xEF, ISC, ABS, 3, 6, 0, MODIFY, 2, 0) \
    X(0xF0, BEQ, REL, 2, 2, 0, NONE, 0, 1) \
    X(0xF1, SBC, IZY, 2, 5, 1, READ, 0, 1) \
    X(0xF2, JAM, IMP, 1, 0, 0, NONE, 0, 0) \
    X(0xF3, ISC, IZY, 2, 8, 0, MODIFY, 2, 0) \
    X(0xF4, NOP, ZPX, 2, 4, 0, READ, 0, 0) \
    X(0xF5, SBC, ZPX, 2, 4, 0, READ, 0, 1) \
    X(0xF6, INC, ZPX, 2, 6, 0, MODIFY, 2, 1) \
    X(0xF7, ISC, ZPX, 2, 6, 0, MODIFY, 2, 0) \
    X(0xF8, SED, IMP, 1, 2, 0, NONE, 0, 1) \
    X(0xF9, SBC, ABY, 3, 4, 1, READ, 0, 1) \
    X(0xFA, NOP, IMP, 1, 2, 0, NONE, 0, 0) \
    X(0xFB, ISC, ABY, 3, 7, 0, MODIFY, 2, 0) \
    X(0xFC, NOP, ABX, 3, 4, 1, READ, 0, 0) \
    X(0xFD, SBC, ABX, 3, 4, 1, READ, 0, 1) \
    X(0xFE, INC, ABX, 3, 7, 0, MODIFY, 2, 1) \
    X(0xFF, ISC, ABX, 3, 7, 0, MODIFY, 2, 0)

#endif
