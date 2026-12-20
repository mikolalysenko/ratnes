#ifndef LIFT_VSA_ROM_H
#define LIFT_VSA_ROM_H

#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "cpu6502.h"

/*
 * Generic NROM (iNES mapper 0) image loader and pattern recognizer.
 * Reference: https://www.nesdev.org/wiki/INES
 * Reference: https://www.nesdev.org/wiki/NROM
 */

typedef struct {
    uint8_t  prg[32768]; /* $8000-$FFFF (16 KiB PRG is mirrored to both halves) */
    uint16_t prg_size;   /* 16384 or 32768 */
    uint16_t nmi_vec;
    uint16_t reset_vec;
    uint16_t irq_vec;
} NromRom;

static inline bool nrom_load(const char *path, NromRom *rom, char *errbuf, size_t errlen) {
    FILE *f = fopen(path, "rb");
    if (!f) {
        if (errbuf) snprintf(errbuf, errlen, "cannot open %s", path);
        return false;
    }
    uint8_t hdr[16];
    if (fread(hdr, 1, 16, f) != 16) {
        fclose(f);
        if (errbuf) snprintf(errbuf, errlen, "short iNES header");
        return false;
    }
    if (hdr[0] != 'N' || hdr[1] != 'E' || hdr[2] != 'S' || hdr[3] != 0x1A) {
        fclose(f);
        if (errbuf) snprintf(errbuf, errlen, "bad iNES magic");
        return false;
    }
    uint8_t prg_banks = hdr[4];
    uint8_t mapper = (uint8_t)((hdr[6] >> 4) | (hdr[7] & 0xF0));
    if (mapper != 0) {
        fclose(f);
        if (errbuf) snprintf(errbuf, errlen, "unsupported mapper %u (expected NROM=0)", mapper);
        return false;
    }
    if (prg_banks != 1 && prg_banks != 2) {
        fclose(f);
        if (errbuf) snprintf(errbuf, errlen, "unsupported PRG banks %u (expected 1 or 2)", prg_banks);
        return false;
    }
    if (hdr[6] & 0x04) {
        /* 512-byte trainer */
        if (fseek(f, 512, SEEK_CUR) != 0) {
            fclose(f);
            if (errbuf) snprintf(errbuf, errlen, "cannot skip trainer");
            return false;
        }
    }
    size_t prg_bytes = (size_t)prg_banks * 16384u;
    if (fread(rom->prg, 1, prg_bytes, f) != prg_bytes) {
        fclose(f);
        if (errbuf) snprintf(errbuf, errlen, "short PRG ROM");
        return false;
    }
    fclose(f);
    if (prg_banks == 1) {
        memcpy(rom->prg + 16384, rom->prg, 16384);
    }
    rom->prg_size = (uint16_t)prg_bytes;
    rom->nmi_vec   = (uint16_t)(rom->prg[0x7FFA] | ((uint16_t)rom->prg[0x7FFB] << 8));
    rom->reset_vec = (uint16_t)(rom->prg[0x7FFC] | ((uint16_t)rom->prg[0x7FFD] << 8));
    rom->irq_vec   = (uint16_t)(rom->prg[0x7FFE] | ((uint16_t)rom->prg[0x7FFF] << 8));
    return true;
}

static inline uint8_t nrom_read(const NromRom *rom, uint16_t addr) {
    return rom->prg[addr & 0x7FFFu];
}

/*
 * Recognizes a return-address jump-table dispatch routine directly from code
 * (no hard-coded addresses): a straight-line routine entered via JSR that
 *   1. pops two bytes from the stack (PLA; STA zp1; PLA; STA zp1+1)
 *   2. indexes a table via A (ASL A; TAY; ... INY; LDA (zp1),Y; STA zp2;
 *      INY; LDA (zp1),Y; STA zp2+1)
 *   3. finishes with JMP (zp2)
 * More generally, any straight-line sequence of <= 24 official instructions
 * containing two PLAs (no JSR/RTS/RTI/branch) and terminating in JMP (zp)
 * where the routine reads (zp1),Y into zp2.
 */
typedef struct {
    bool     matched;
    uint16_t entry;
    uint16_t jmp_pc;
    uint8_t  ret_zp; /* zp where return address is stored */
    uint8_t  dst_zp; /* zp passed to JMP (dst_zp) */
    uint8_t  instr_count;
} TableDispatchInfo;

static inline bool nrom_is_table_dispatch(const NromRom *rom, uint16_t entry, TableDispatchInfo *out) {
    if (entry < 0x8000u) return false;
    uint16_t pc = entry;
    int pla_count = 0;
    bool has_asl = false;
    bool has_ind_y = false;
    uint8_t zp_after_pla[2] = {0, 0};
    int zp_pla_n = 0;
    bool prev_pla = false;
    for (int step = 0; step < 24; step++) {
        if (pc < 0x8000u) return false;
        uint8_t op = nrom_read(rom, pc);
        InstrInfo inf = CPU6502_TABLE[op];
        if (inf.op == OP_ILL) return false;
        if (inf.op == OP_JSR || inf.op == OP_RTS || inf.op == OP_RTI ||
            inf.op == OP_BRK || inf.mode == AM_REL) {
            return false;
        }
        if (inf.op == OP_ASL && inf.mode == AM_ACC) has_asl = true;
        if (inf.op == OP_PLA) {
            pla_count++;
            prev_pla = true;
        } else if (prev_pla && inf.op == OP_STA && inf.mode == AM_ZP) {
            if (zp_pla_n < 2) zp_after_pla[zp_pla_n++] = nrom_read(rom, (uint16_t)(pc + 1));
            prev_pla = false;
        } else {
            prev_pla = false;
        }
        if (inf.op == OP_LDA && inf.mode == AM_IZY) has_ind_y = true;
        if (inf.op == OP_JMP && inf.mode == AM_JMP_IND) {
            uint16_t ptr = (uint16_t)(nrom_read(rom, (uint16_t)(pc + 1)) |
                                      ((uint16_t)nrom_read(rom, (uint16_t)(pc + 2)) << 8));
            if (pla_count == 2 && has_asl && has_ind_y && ptr < 0x00FFu &&
                zp_pla_n == 2 && (uint8_t)(zp_after_pla[0] + 1) == zp_after_pla[1]) {
                if (out) {
                    out->matched = true;
                    out->entry = entry;
                    out->jmp_pc = pc;
                    out->ret_zp = zp_after_pla[0];
                    out->dst_zp = (uint8_t)ptr;
                    out->instr_count = (uint8_t)(step + 1);
                }
                return true;
            }
            return false;
        }
        if (inf.op == OP_JMP) return false;
        pc = (uint16_t)(pc + inf.len);
    }
    return false;
}

#endif /* LIFT_VSA_ROM_H */
