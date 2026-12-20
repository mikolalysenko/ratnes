#ifndef LIFT_ABS_ROM_H
#define LIFT_ABS_ROM_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef struct {
    uint8_t prg[32768];
    uint16_t prg_mask;    /* 0x3FFF for 16 KiB NROM, 0x7FFF for 32 KiB NROM */
    uint8_t chr[8192];    /* 8 KiB NROM CHR-ROM (if has_chr_rom) */
    bool    has_chr_rom;
    uint8_t sha1[20];     /* SHA-1 of entire iNES file */
    uint8_t prg_sha1[20]; /* SHA-1 of PRG-ROM bytes (canonical 32 KiB mirrored) */
} NromRom;

bool rom_load_file(const char *path, NromRom *out, char *err, size_t err_len);
bool rom_load_bytes(const uint8_t *data, size_t len, NromRom *out, char *err, size_t err_len);

static inline uint8_t rom_read8(const NromRom *rom, uint16_t addr) {
    return rom->prg[(addr - 0x8000u) & rom->prg_mask];
}

static inline uint16_t rom_read16(const NromRom *rom, uint16_t addr) {
    uint8_t lo = rom_read8(rom, addr);
    uint8_t hi = rom_read8(rom, (uint16_t)(addr + 1u));
    return (uint16_t)((uint16_t)lo | ((uint16_t)hi << 8));
}

void sha1_compute(const uint8_t *data, size_t len, uint8_t out[20]);
void sha1_hex(const uint8_t sha1[20], char out[41]);

#endif /* LIFT_ABS_ROM_H */
