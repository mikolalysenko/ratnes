#include "rom.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static uint32_t rol32(uint32_t v, int n) {
    return (v << n) | (v >> (32 - n));
}

static void sha1_block(uint32_t h[5], const uint8_t block[64]) {
    uint32_t w[80];
    for (int i = 0; i < 16; i++) {
        w[i] = ((uint32_t)block[i * 4] << 24) |
               ((uint32_t)block[i * 4 + 1] << 16) |
               ((uint32_t)block[i * 4 + 2] << 8) |
               ((uint32_t)block[i * 4 + 3]);
    }
    for (int i = 16; i < 80; i++) {
        w[i] = rol32(w[i - 3] ^ w[i - 8] ^ w[i - 14] ^ w[i - 16], 1);
    }
    uint32_t a = h[0], b = h[1], c = h[2], d = h[3], e = h[4];
    for (int i = 0; i < 80; i++) {
        uint32_t f, k;
        if (i < 20) {
            f = (b & c) | ((~b) & d);
            k = 0x5A827999u;
        } else if (i < 40) {
            f = b ^ c ^ d;
            k = 0x6ED9EBA1u;
        } else if (i < 60) {
            f = (b & c) | (b & d) | (c & d);
            k = 0x8F1BBCDCu;
        } else {
            f = b ^ c ^ d;
            k = 0xCA62C1D6u;
        }
        uint32_t tmp = rol32(a, 5) + f + e + k + w[i];
        e = d;
        d = c;
        c = rol32(b, 30);
        b = a;
        a = tmp;
    }
    h[0] += a;
    h[1] += b;
    h[2] += c;
    h[3] += d;
    h[4] += e;
}

void sha1_compute(const uint8_t *data, size_t len, uint8_t out[20]) {
    uint32_t h[5] = {
        0x67452301u, 0xEFCDAB89u, 0x98BADCFEu, 0x10325476u, 0xC3D2E1F0u
    };
    size_t i = 0;
    while (i + 64 <= len) {
        sha1_block(h, data + i);
        i += 64;
    }
    uint8_t tail[128];
    memset(tail, 0, sizeof(tail));
    size_t rem = len - i;
    if (rem > 0) memcpy(tail, data + i, rem);
    tail[rem] = 0x80u;
    size_t pad_len = (rem < 56) ? 64 : 128;
    uint64_t bit_len = (uint64_t)len * 8u;
    for (int j = 0; j < 8; j++) {
        tail[pad_len - 1 - (size_t)j] = (uint8_t)(bit_len >> (j * 8));
    }
    sha1_block(h, tail);
    if (pad_len == 128) sha1_block(h, tail + 64);
    for (int j = 0; j < 5; j++) {
        out[j * 4 + 0] = (uint8_t)(h[j] >> 24);
        out[j * 4 + 1] = (uint8_t)(h[j] >> 16);
        out[j * 4 + 2] = (uint8_t)(h[j] >> 8);
        out[j * 4 + 3] = (uint8_t)(h[j]);
    }
}

void sha1_hex(const uint8_t sha1[20], char out[41]) {
    static const char HEX[] = "0123456789abcdef";
    for (int i = 0; i < 20; i++) {
        out[i * 2]     = HEX[sha1[i] >> 4];
        out[i * 2 + 1] = HEX[sha1[i] & 0x0Fu];
    }
    out[40] = '\0';
}

bool rom_load_bytes(const uint8_t *data, size_t len, NromRom *out, char *err, size_t err_len) {
    if (len < 16 || data[0] != 'N' || data[1] != 'E' || data[2] != 'S' || data[3] != 0x1Au) {
        snprintf(err, err_len, "not an iNES / NES 2.0 image");
        return false;
    }
    bool is_nes2 = (data[7] & 0x0Cu) == 0x08u;
    uint16_t mapper = (uint16_t)(((data[6] >> 4) & 0x0Fu) | (data[7] & 0xF0u));
    if (is_nes2) {
        mapper |= (uint16_t)((data[8] & 0x0Fu) << 8);
    }
    if (mapper != 0) {
        snprintf(err, err_len, "unsupported mapper %u (only NROM mapper 0 is supported)", mapper);
        return false;
    }
    size_t prg_banks = data[4];
    size_t chr_banks = data[5];
    if (is_nes2) {
        prg_banks |= (size_t)(data[9] & 0x0Fu) << 8;
        chr_banks |= (size_t)((data[9] >> 4) & 0x0Fu) << 8;
    }
    if (prg_banks != 1 && prg_banks != 2) {
        snprintf(err, err_len, "unsupported NROM PRG size: %zu x 16 KiB", prg_banks);
        return false;
    }
    size_t trainer = (data[6] & 0x04u) ? 512u : 0u;
    size_t prg_bytes = prg_banks * 16384u;
    size_t chr_bytes = chr_banks * 8192u;
    if (16u + trainer + prg_bytes + chr_bytes > len) {
        snprintf(err, err_len, "truncated iNES image (need %zu bytes, have %zu)",
                 16u + trainer + prg_bytes + chr_bytes, len);
        return false;
    }
    memset(out, 0, sizeof(*out));
    sha1_compute(data, len, out->sha1);
    const uint8_t *prg_src = data + 16u + trainer;
    if (prg_banks == 1) {
        memcpy(out->prg, prg_src, 16384u);
        memcpy(out->prg + 16384u, prg_src, 16384u);
        out->prg_mask = 0x3FFFu;
    } else {
        memcpy(out->prg, prg_src, 32768u);
        out->prg_mask = 0x7FFFu;
    }
    if (chr_banks >= 1) {
        memcpy(out->chr, prg_src + prg_bytes, 8192u);
        out->has_chr_rom = true;
    }
    sha1_compute(out->prg, 32768u, out->prg_sha1);
    return true;
}

bool rom_load_file(const char *path, NromRom *out, char *err, size_t err_len) {
    FILE *f = fopen(path, "rb");
    if (!f) {
        snprintf(err, err_len, "cannot open ROM file: %s", path);
        return false;
    }
    if (fseek(f, 0, SEEK_END) != 0) {
        fclose(f);
        snprintf(err, err_len, "fseek failed");
        return false;
    }
    long sz = ftell(f);
    if (sz < 0 || sz > 16 * 1024 * 1024) {
        fclose(f);
        snprintf(err, err_len, "invalid ROM size: %ld", sz);
        return false;
    }
    rewind(f);
    uint8_t *buf = (uint8_t *)malloc((size_t)sz);
    if (!buf) {
        fclose(f);
        snprintf(err, err_len, "out of memory");
        return false;
    }
    size_t got = fread(buf, 1, (size_t)sz, f);
    fclose(f);
    if (got != (size_t)sz) {
        free(buf);
        snprintf(err, err_len, "short read");
        return false;
    }
    bool ok = rom_load_bytes(buf, (size_t)sz, out, err, err_len);
    free(buf);
    return ok;
}
