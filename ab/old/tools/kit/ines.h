/* Reads the header of an iNES or NES 2.0 image, for the C tools. The rules are those of tools/kit/image.py,
 * crates/cart/src/ines.rt and src/image.rt; tests/test_kit.py compares this with the first on random headers.
 * https://www.nesdev.org/wiki/INES
 * https://www.nesdev.org/wiki/NES_2.0 */
#ifndef KIT_INES_H
#define KIT_INES_H

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "known.h"

typedef struct {
    uint32_t mapper, submapper;
    uint64_t prg_at, prg_len;       /* where the ROMs are in the file, in bytes */
    uint64_t chr_at, chr_len;       /* no length: the board has RAM there */
    uint32_t prg_ram, prg_nvram, chr_ram, chr_nvram;
    uint8_t wires;                  /* the nametables: one of KIT_* below */
    uint8_t battery, nes2;
    uint8_t region;                 /* 0 NTSC, 1 PAL, 3 Dendy */
} KitImage;

enum { KIT_HORIZONTAL, KIT_VERTICAL, KIT_FOUR };

static inline uint64_t kit_rom_size(uint32_t low, uint32_t high, uint32_t unit) {
    if (high != 15) return (uint64_t)(high << 8 | low) * unit;
    return (low >> 2) > 40 ? UINT64_MAX / 4 : (1ull << (low >> 2)) * ((low & 3) * 2 + 1);
}

static inline uint32_t kit_ram_size(uint32_t n) { return n ? 64u << n : 0; }

/* What a header says, by the format and nothing else. NULL, or what is wrong. */
static inline const char *kit_fields(const uint8_t *d, uint64_t size, KitImage *o) {
    memset(o, 0, sizeof *o);
    if (size < 16) return "shorter than a header";
    if (memcmp(d, "NES\x1a", 4)) return "not an iNES image";
    uint64_t start = 16 + (d[6] & 4 ? 512 : 0);
    o->nes2 = (d[7] & 0x0C) == 8;
    if (o->nes2) {
        o->prg_len = kit_rom_size(d[4], d[9] & 15, 0x4000);
        o->chr_len = kit_rom_size(d[5], d[9] >> 4, 0x2000);
        if (start + o->prg_len + o->chr_len > size) o->nes2 = 0;    /* garbage in byte 7 of an older header */
    }
    o->battery = d[6] >> 1 & 1;
    if (o->nes2) {
        o->mapper = d[6] >> 4 | (d[7] & 0xF0) | (d[8] & 15) << 8;
        o->submapper = d[8] >> 4;
        o->region = (d[12] & 3) == 2 ? 0 : d[12] & 3;
        o->prg_ram = kit_ram_size(d[10] & 15); o->prg_nvram = kit_ram_size(d[10] >> 4);
        o->chr_ram = kit_ram_size(d[11] & 15); o->chr_nvram = kit_ram_size(d[11] >> 4);
    } else {
        /* Old tools wrote text over the end of the header: then only the low half of the mapper counts. */
        int clean = !(d[7] & 0x0C) && !d[12] && !d[13] && !d[14] && !d[15];
        uint32_t ram = clean ? (d[8] ? d[8] : 1) * 0x2000u : 0x2000u;
        o->mapper = d[6] >> 4 | (clean ? d[7] & 0xF0 : 0);
        o->region = clean && (d[9] & 1);
        o->prg_len = d[4] * 0x4000u; o->chr_len = d[5] * 0x2000u;
        o->prg_ram = o->battery ? 0 : ram; o->prg_nvram = o->battery ? ram : 0;
        o->chr_ram = d[5] ? 0 : 0x2000;
    }
    o->prg_at = start;
    o->chr_at = start + o->prg_len;
    o->wires = (d[6] & 8) || o->mapper == 99 || o->mapper == 186 ? KIT_FOUR : d[6] & 1 ? KIT_VERTICAL : KIT_HORIZONTAL;
    if (!o->prg_len) return "no PRG ROM";
    if (o->chr_at + o->chr_len > size) return "the file ends before its ROM does";
    return NULL;
}

/* On mappers 70 and 78 bit 3 of byte 6 never meant four screens, but the other of two boards. Whether `h` has changed.
 * https://www.nesdev.org/wiki/INES_Mapper_070, https://www.nesdev.org/wiki/INES_Mapper_078 */
static inline int kit_by_flag(uint8_t h[16]) {
    int mapper = h[6] >> 4 | (h[7] & 0xF0);
    if ((h[7] & 0x0C) || !(h[6] & 8) || h[12] || h[13] || h[14] || h[15] || (mapper != 70 && mapper != 78)) return 0;
    h[6] &= 0xF7;
    if (mapper == 70) { h[6] = (h[6] & 15) | 0x80; h[7] = (h[7] & 15) | 0x90; return 1; }
    h[7] |= 8; h[8] = 0x30; h[12] = h[9] & 1; h[9] = 0;
    h[10] = h[6] & 2 ? 0x70 : 7; h[11] = h[5] ? 0 : 7;
    return 1;
}

/* The same as `kit_image` for one who has only the first 16 bytes: a board that takes a checksum isn't found. */
static inline const char *kit_header(const uint8_t *d, uint64_t size, KitImage *o) {
    uint8_t h[16];
    memset(o, 0, sizeof *o);
    if (size < 16) return "shorter than a header";
    memcpy(h, d, 16);
    if (kit_by_flag(h)) return kit_fields(h, size, o);
    /* 8 KiB of PRG ROM, which an old header can't say. https://www.nesdev.org/wiki/NROM */
    int plain = !h[4] && !(h[6] & 4) && !(h[7] & 15) && size == 16 + 0x2000 + h[5] * 0x2000u;
    for (int i = 8; i < 16; i++) plain = plain && !h[i];
    if (!plain) return kit_fields(h, size, o);
    h[4] = 13 << 2; h[7] |= 8; h[9] = 15;
    h[10] = h[6] & 2 ? 0x70 : 7; h[11] = h[5] ? 0 : 7;
    const char *why = kit_fields(h, size, o);
    o->nes2 = 0;
    return why;
}

/* What is in the `size` bytes of an image. NULL, or what is wrong. */
static inline const char *kit_image(const uint8_t *d, uint64_t size, KitImage *o) {
    if (size >= 16 && (d[7] & 0x0C) != 8 && !(d[6] & 4) && d[4] && size == 16 + d[4] * 0x4000u + d[5] * 0x2000u) {
        uint32_t crc = 0xFFFFFFFFu;
        for (uint64_t i = 16; i < size; i++) {
            crc ^= d[i];
            for (int b = 0; b < 8; b++) crc = crc >> 1 ^ (0xEDB88320u & (0u - (crc & 1u)));
        }
        for (size_t i = 0; i < sizeof KIT_KNOWN / sizeof *KIT_KNOWN; i++) if (KIT_KNOWN[i].crc == ~crc) {
            uint8_t h[16] = {0};
            memcpy(h, d, 6);
            memcpy(h + 6, KIT_KNOWN[i].head, 7);
            return kit_fields(h, size, o);
        }
    }
    return kit_header(d, size, o);
}

/* The bytes of a file with an image, to be freed, or NULL with what is wrong in `why`. */
static inline uint8_t *kit_load(const char *path, KitImage *o, const char **why) {
    FILE *f = fopen(path, "rb");
    uint8_t *d = NULL;
    long n = 0;
    *why = "cannot open the image";
    if (!f) return NULL;
    if (!fseek(f, 0, SEEK_END) && (n = ftell(f)) >= 0 && !fseek(f, 0, SEEK_SET) && (d = malloc((size_t)n + 1))) {
        *why = "cannot read the image";
        if (fread(d, 1, (size_t)n, f) == (size_t)n) *why = kit_image(d, (uint64_t)n, o);
    }
    fclose(f);
    if (*why) { free(d); return NULL; }
    return d;
}

/* An NROM image for the tools that know no other board: PRG ROM of 16 KiB twice in the 32 KiB of `prg`, and in
 * `chr`, if that isn't NULL, the first 8 KiB of CHR ROM or zeros. NULL, or what is wrong. */
static inline const char *kit_nrom(const uint8_t *d, uint64_t size, KitImage *o, uint8_t *prg, uint8_t *chr) {
    const char *why = kit_image(d, size, o);
    if (why) return why;
    if (o->mapper) return "only NROM (mapper 0) is supported here";
    if (o->prg_len != 0x4000 && o->prg_len != 0x8000) return "NROM has 16 or 32 KiB of PRG ROM";
    memcpy(prg, d + o->prg_at, 0x4000);
    memcpy(prg + 0x4000, d + o->prg_at + (o->prg_len - 0x4000), 0x4000);
    if (chr) {
        uint64_t n = o->chr_len < 0x2000 ? o->chr_len : 0x2000;
        memset(chr, 0, 0x2000);
        memcpy(chr, d + o->chr_at, n);
    }
    return NULL;
}

#endif
