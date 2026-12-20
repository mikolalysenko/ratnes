/*
 * lifted.c — Self-contained 2A03 NROM lifted-machine (L) interpreter with
 *            RAM write-site PC tracing for tools/lift/gap.
 *
 * Hardware references:
 *   https://www.nesdev.org/6502_cpu.txt
 *   https://www.nesdev.org/wiki/CPU_memory_map
 *   https://www.nesdev.org/wiki/CPU_power_up_state
 *   https://www.nesdev.org/wiki/CPU_interrupts
 *   https://www.nesdev.org/wiki/Standard_controller
 *   https://www.nesdev.org/wiki/PPU_registers
 */

#include "lifted.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int gap_load_rom_mem(const uint8_t *buf, size_t len, GapRom *rom, char *err, size_t errlen) {
    if (!buf || !rom || len < 16) {
        if (err) snprintf(err, errlen, "ROM too small (%zu bytes)", len);
        return -1;
    }
    if (buf[0] != 'N' || buf[1] != 'E' || buf[2] != 'S' || buf[3] != 0x1A) {
        if (err) snprintf(err, errlen, "bad iNES magic");
        return -1;
    }
    uint8_t prg_banks = buf[4];
    uint8_t chr_banks = buf[5];
    uint8_t f6 = buf[6], f7 = buf[7];
    uint8_t mapper = (uint8_t)((f6 >> 4) | (f7 & 0xF0u));
    if ((f7 & 0x0Cu) == 0x08u && (buf[8] & 0x0Fu) != 0) {
        if (err) snprintf(err, errlen, "unsupported NES 2.0 mapper");
        return -1;
    }
    if (mapper != 0) {
        if (err) snprintf(err, errlen, "mapper %u not supported (NROM only)", mapper);
        return -1;
    }
    if (prg_banks != 1 && prg_banks != 2) {
        if (err) snprintf(err, errlen, "invalid PRG bank count %u", prg_banks);
        return -1;
    }
    size_t trainer = (f6 & 0x04u) ? 512u : 0u;
    size_t prg_sz = (size_t)prg_banks * 16384u;
    if (len < 16u + trainer + prg_sz) {
        if (err) snprintf(err, errlen, "truncated iNES image");
        return -1;
    }
    memset(rom, 0, sizeof(*rom));
    rom->prg_banks = prg_banks;
    rom->chr_banks = chr_banks;
    rom->mapper = mapper;
    const uint8_t *p = buf + 16u + trainer;
    if (prg_banks == 1) {
        memcpy(rom->prg, p, 16384u);
        memcpy(rom->prg + 16384u, p, 16384u);
    } else {
        memcpy(rom->prg, p, 32768u);
    }
    if (chr_banks >= 1 && len >= 16u + trainer + prg_sz + GAP_CHR_SIZE) {
        memcpy(rom->chr, p + prg_sz, GAP_CHR_SIZE);
    }
    return 0;
}

int gap_load_rom(const char *path, GapRom *rom, char *err, size_t errlen) {
    FILE *f = fopen(path, "rb");
    if (!f) {
        if (err) snprintf(err, errlen, "cannot open '%s'", path);
        return -1;
    }
    fseek(f, 0, SEEK_END);
    long sz = ftell(f);
    if (sz < 16 || sz > 4 * 1024 * 1024) {
        fclose(f);
        if (err) snprintf(err, errlen, "bad ROM size %ld", sz);
        return -1;
    }
    rewind(f);
    uint8_t *buf = (uint8_t *)malloc((size_t)sz);
    if (!buf) {
        fclose(f);
        if (err) snprintf(err, errlen, "out of memory");
        return -1;
    }
    size_t got = fread(buf, 1, (size_t)sz, f);
    fclose(f);
    if (got != (size_t)sz) {
        free(buf);
        if (err) snprintf(err, errlen, "short read");
        return -1;
    }
    int rc = gap_load_rom_mem(buf, (size_t)sz, rom, err, errlen);
    free(buf);
    return rc;
}

uint64_t gap_hash_bytes(const uint8_t *data, size_t len) {
    uint64_t h = 14695981039346656037ULL;
    size_t i = 0;
    for (; i + 8 <= len; i += 8) {
        uint64_t w;
        memcpy(&w, data + i, 8);
        h ^= w;
        h *= 1099511628211ULL;
    }
    for (; i < len; i++) {
        h ^= data[i];
        h *= 1099511628211ULL;
    }
    h ^= h >> 33;
    h *= 0xFF51AFD7ED558CCDULL;
    h ^= h >> 33;
    return h;
}

uint64_t gap_state_hash(const GapState *st) {
    return gap_hash_bytes((const uint8_t *)st, sizeof(GapState));
}

int gap_state_eq(const GapState *a, const GapState *b) {
    return memcmp(a, b, sizeof(GapState)) == 0;
}

/* ---------- Execution engine ---------- */

typedef struct {
    const GapRom *rom;
    GapState *st;
    uint8_t pad[2];
    uint32_t poll2002;
    int in_init;
    uint16_t cur_pc;
    GapWatch *watch;
} CpuCtx;

static inline uint8_t bus_read(CpuCtx *c, uint16_t addr) {
    if (addr < 0x2000u) {
        uint16_t r = addr & 0x7FFu;
        if (c->watch && c->watch->track_live) {
            uint64_t bit = 1ULL << (r & 63u);
            if ((c->watch->written[r >> 6] & bit) == 0) {
                c->watch->live_in[r >> 6] |= bit;
            }
        }
        return c->st->ram[r];
    }
    if (addr >= 0x8000u) {
        return c->rom->prg[addr & 0x7FFFu];
    }
    if (addr < 0x4000u) {
        uint8_t reg = (uint8_t)(addr & 7u);
        if (reg == 2u) {
            uint8_t v = (c->st->vblank ? 0x80u : 0x00u);
            if (c->in_init) {
                /* During reset VBlank waits, alternate bit 7 on $2002 polls. */
                v = (c->poll2002 & 1u) ? 0x80u : 0x00u;
            } else {
                /* Alternate sprite-0/overflow bits 0..6 on consecutive $2002 polls. */
                v |= (c->poll2002 & 1u) ? 0x7Fu : 0x00u;
            }
            c->poll2002++;
            c->st->vblank = 0;
            c->st->ppu_w = 0;
            return v;
        }
        if (reg == 7u) {
            uint16_t vaddr = c->st->ppu_v & 0x3FFFu;
            uint8_t ret = c->st->ppu_buf;
            if (vaddr < 0x2000u) {
                c->st->ppu_buf = c->rom->chr[vaddr];
            } else {
                c->st->ppu_buf = 0x00u;
            }
            if (vaddr >= 0x3F00u) ret = 0x00u;
            c->st->ppu_v = (uint16_t)((c->st->ppu_v + (c->st->vram_inc32 ? 32u : 1u)) & 0x3FFFu);
            return ret;
        }
        return 0x00u;
    }
    if (addr == 0x4016u || addr == 0x4017u) {
        int port = (int)(addr - 0x4016u);
        if (c->st->strobe) {
            return (uint8_t)(c->pad[port] & 1u);
        }
        uint8_t bit = (uint8_t)(c->st->shift[port] & 1u);
        c->st->shift[port] = (uint8_t)((c->st->shift[port] >> 1) | 0x80u);
        return bit;
    }
    return 0x00u;
}

static inline void bus_write(CpuCtx *c, uint16_t addr, uint8_t val) {
    if (addr < 0x2000u) {
        uint16_t r = addr & 0x7FFu;
        if (c->watch) {
            if (c->watch->track_live) {
                c->watch->written[r >> 6] |= (1ULL << (r & 63u));
            }
            if (gap_watch_has(c->watch, r)) {
                if (c->watch->count < c->watch->cap) {
                    GapWriteEvent *e = &c->watch->events[c->watch->count++];
                    e->pc = c->cur_pc;
                    e->addr = r;
                    e->old_val = c->st->ram[r];
                    e->new_val = val;
                } else {
                    c->watch->overflow = 1;
                }
            }
        }
        c->st->ram[r] = val;
        return;
    }
    if (addr < 0x4000u) {
        uint8_t reg = (uint8_t)(addr & 7u);
        if (reg == 0u) {
            c->st->nmi_enabled = (val & 0x80u) ? 1u : 0u;
            c->st->vram_inc32 = (val & 0x04u) ? 1u : 0u;
        } else if (reg == 5u) {
            c->st->ppu_w ^= 1u;
        } else if (reg == 6u) {
            if (c->st->ppu_w == 0u) {
                c->st->ppu_t = (uint16_t)((c->st->ppu_t & 0x00FFu) | ((uint16_t)(val & 0x3Fu) << 8));
                c->st->ppu_w = 1u;
            } else {
                c->st->ppu_t = (uint16_t)((c->st->ppu_t & 0xFF00u) | val);
                c->st->ppu_v = c->st->ppu_t;
                c->st->ppu_w = 0u;
            }
        } else if (reg == 7u) {
            c->st->ppu_v = (uint16_t)((c->st->ppu_v + (c->st->vram_inc32 ? 32u : 1u)) & 0x3FFFu);
        }
        return;
    }
    if (addr == 0x4016u) {
        uint8_t ns = val & 1u;
        if (ns) {
            c->st->shift[0] = c->pad[0];
            c->st->shift[1] = c->pad[1];
        } else if (c->st->strobe) {
            c->st->shift[0] = c->pad[0];
            c->st->shift[1] = c->pad[1];
        }
        c->st->strobe = ns;
    }
}

static inline uint8_t fetch8(CpuCtx *c) {
    uint16_t pc = c->st->pc;
    c->st->pc = (uint16_t)(pc + 1u);
    return (pc >= 0x8000u) ? c->rom->prg[pc & 0x7FFFu] : bus_read(c, pc);
}

static inline uint16_t fetch16(CpuCtx *c) {
    uint8_t lo = fetch8(c);
    uint8_t hi = fetch8(c);
    return (uint16_t)(lo | ((uint16_t)hi << 8));
}

static inline void push8(CpuCtx *c, uint8_t v) {
    bus_write(c, (uint16_t)(0x0100u | c->st->s), v);
    c->st->s = (uint8_t)(c->st->s - 1u);
}

static inline uint8_t pull8(CpuCtx *c) {
    c->st->s = (uint8_t)(c->st->s + 1u);
    return bus_read(c, (uint16_t)(0x0100u | c->st->s));
}

static inline void set_zn(GapState *st, uint8_t v) {
    st->p = (uint8_t)((st->p & ~(FLAG_Z | FLAG_N)) | (v == 0u ? FLAG_Z : 0u) | (v & 0x80u));
}

/* Addressing mode helpers */
static inline uint16_t am_zp(CpuCtx *c) { return fetch8(c); }
static inline uint16_t am_zpx(CpuCtx *c) { return (uint8_t)(fetch8(c) + c->st->x); }
static inline uint16_t am_zpy(CpuCtx *c) { return (uint8_t)(fetch8(c) + c->st->y); }
static inline uint16_t am_abs(CpuCtx *c) { return fetch16(c); }
static inline uint16_t am_abx(CpuCtx *c) { return (uint16_t)(fetch16(c) + c->st->x); }
static inline uint16_t am_aby(CpuCtx *c) { return (uint16_t)(fetch16(c) + c->st->y); }

static inline uint16_t am_izx(CpuCtx *c) {
    uint8_t zp = (uint8_t)(fetch8(c) + c->st->x);
    uint8_t lo = c->st->ram[zp];
    uint8_t hi = c->st->ram[(uint8_t)(zp + 1u)];
    return (uint16_t)(lo | ((uint16_t)hi << 8));
}

static inline uint16_t am_izy(CpuCtx *c) {
    uint8_t zp = fetch8(c);
    uint8_t lo = c->st->ram[zp];
    uint8_t hi = c->st->ram[(uint8_t)(zp + 1u)];
    return (uint16_t)(((uint16_t)(lo | ((uint16_t)hi << 8))) + c->st->y);
}

static inline void op_adc(GapState *st, uint8_t v) {
    uint16_t sum = (uint16_t)st->a + (uint16_t)v + (uint16_t)(st->p & FLAG_C);
    uint8_t res = (uint8_t)sum;
    uint8_t ovf = (uint8_t)((~(st->a ^ v) & (st->a ^ res) & 0x80u) ? FLAG_V : 0u);
    st->p = (uint8_t)((st->p & ~(FLAG_C | FLAG_V)) | (sum > 0xFFu ? FLAG_C : 0u) | ovf);
    st->a = res;
    set_zn(st, res);
}

static inline void op_cmp(GapState *st, uint8_t reg, uint8_t v) {
    uint16_t diff = (uint16_t)reg - (uint16_t)v;
    st->p = (uint8_t)((st->p & ~FLAG_C) | (reg >= v ? FLAG_C : 0u));
    set_zn(st, (uint8_t)diff);
}

static inline void op_branch(CpuCtx *c, int cond) {
    int8_t off = (int8_t)fetch8(c);
    if (cond) {
        c->st->pc = (uint16_t)(c->st->pc + (int16_t)off);
    }
}

/* Execute one 2A03 instruction. Returns 0=ok, 1=RTI executed, -1=error. */
static inline int exec_one(CpuCtx *c, GapError *err_out) {
    GapState *st = c->st;
    if (st->pc < 0x8000u) {
        *err_out = GAP_ERR_PC_RANGE;
        return -1;
    }
    c->cur_pc = st->pc;
    uint8_t op = c->rom->prg[st->pc & 0x7FFFu];
    st->pc = (uint16_t)(st->pc + 1u);

    uint16_t addr;
    uint8_t v, tmp;

    switch (op) {
        /* LDA */
        case 0xA9: st->a = fetch8(c); set_zn(st, st->a); return 0;
        case 0xA5: st->a = bus_read(c, am_zp(c)); set_zn(st, st->a); return 0;
        case 0xB5: st->a = bus_read(c, am_zpx(c)); set_zn(st, st->a); return 0;
        case 0xAD: st->a = bus_read(c, am_abs(c)); set_zn(st, st->a); return 0;
        case 0xBD: st->a = bus_read(c, am_abx(c)); set_zn(st, st->a); return 0;
        case 0xB9: st->a = bus_read(c, am_aby(c)); set_zn(st, st->a); return 0;
        case 0xA1: st->a = bus_read(c, am_izx(c)); set_zn(st, st->a); return 0;
        case 0xB1: st->a = bus_read(c, am_izy(c)); set_zn(st, st->a); return 0;

        /* LDX */
        case 0xA2: st->x = fetch8(c); set_zn(st, st->x); return 0;
        case 0xA6: st->x = bus_read(c, am_zp(c)); set_zn(st, st->x); return 0;
        case 0xB6: st->x = bus_read(c, am_zpy(c)); set_zn(st, st->x); return 0;
        case 0xAE: st->x = bus_read(c, am_abs(c)); set_zn(st, st->x); return 0;
        case 0xBE: st->x = bus_read(c, am_aby(c)); set_zn(st, st->x); return 0;

        /* LDY */
        case 0xA0: st->y = fetch8(c); set_zn(st, st->y); return 0;
        case 0xA4: st->y = bus_read(c, am_zp(c)); set_zn(st, st->y); return 0;
        case 0xB4: st->y = bus_read(c, am_zpx(c)); set_zn(st, st->y); return 0;
        case 0xAC: st->y = bus_read(c, am_abs(c)); set_zn(st, st->y); return 0;
        case 0xBC: st->y = bus_read(c, am_abx(c)); set_zn(st, st->y); return 0;

        /* STA */
        case 0x85: bus_write(c, am_zp(c), st->a); return 0;
        case 0x95: bus_write(c, am_zpx(c), st->a); return 0;
        case 0x8D: bus_write(c, am_abs(c), st->a); return 0;
        case 0x9D: bus_write(c, am_abx(c), st->a); return 0;
        case 0x99: bus_write(c, am_aby(c), st->a); return 0;
        case 0x81: bus_write(c, am_izx(c), st->a); return 0;
        case 0x91: bus_write(c, am_izy(c), st->a); return 0;

        /* STX */
        case 0x86: bus_write(c, am_zp(c), st->x); return 0;
        case 0x96: bus_write(c, am_zpy(c), st->x); return 0;
        case 0x8E: bus_write(c, am_abs(c), st->x); return 0;

        /* STY */
        case 0x84: bus_write(c, am_zp(c), st->y); return 0;
        case 0x94: bus_write(c, am_zpx(c), st->y); return 0;
        case 0x8C: bus_write(c, am_abs(c), st->y); return 0;

        /* Transfers */
        case 0xAA: st->x = st->a; set_zn(st, st->x); return 0;
        case 0xA8: st->y = st->a; set_zn(st, st->y); return 0;
        case 0x8A: st->a = st->x; set_zn(st, st->a); return 0;
        case 0x98: st->a = st->y; set_zn(st, st->a); return 0;
        case 0xBA: st->x = st->s; set_zn(st, st->x); return 0;
        case 0x9A: st->s = st->x; return 0;

        /* Stack */
        case 0x48: push8(c, st->a); return 0;
        case 0x08: push8(c, (uint8_t)(st->p | FLAG_B | FLAG_U)); return 0;
        case 0x68: st->a = pull8(c); set_zn(st, st->a); return 0;
        case 0x28: st->p = (uint8_t)((pull8(c) & ~FLAG_B) | FLAG_U); return 0;

        /* AND */
        case 0x29: st->a &= fetch8(c); set_zn(st, st->a); return 0;
        case 0x25: st->a &= bus_read(c, am_zp(c)); set_zn(st, st->a); return 0;
        case 0x35: st->a &= bus_read(c, am_zpx(c)); set_zn(st, st->a); return 0;
        case 0x2D: st->a &= bus_read(c, am_abs(c)); set_zn(st, st->a); return 0;
        case 0x3D: st->a &= bus_read(c, am_abx(c)); set_zn(st, st->a); return 0;
        case 0x39: st->a &= bus_read(c, am_aby(c)); set_zn(st, st->a); return 0;
        case 0x21: st->a &= bus_read(c, am_izx(c)); set_zn(st, st->a); return 0;
        case 0x31: st->a &= bus_read(c, am_izy(c)); set_zn(st, st->a); return 0;

        /* ORA */
        case 0x09: st->a |= fetch8(c); set_zn(st, st->a); return 0;
        case 0x05: st->a |= bus_read(c, am_zp(c)); set_zn(st, st->a); return 0;
        case 0x15: st->a |= bus_read(c, am_zpx(c)); set_zn(st, st->a); return 0;
        case 0x0D: st->a |= bus_read(c, am_abs(c)); set_zn(st, st->a); return 0;
        case 0x1D: st->a |= bus_read(c, am_abx(c)); set_zn(st, st->a); return 0;
        case 0x19: st->a |= bus_read(c, am_aby(c)); set_zn(st, st->a); return 0;
        case 0x01: st->a |= bus_read(c, am_izx(c)); set_zn(st, st->a); return 0;
        case 0x11: st->a |= bus_read(c, am_izy(c)); set_zn(st, st->a); return 0;

        /* EOR */
        case 0x49: st->a ^= fetch8(c); set_zn(st, st->a); return 0;
        case 0x45: st->a ^= bus_read(c, am_zp(c)); set_zn(st, st->a); return 0;
        case 0x55: st->a ^= bus_read(c, am_zpx(c)); set_zn(st, st->a); return 0;
        case 0x4D: st->a ^= bus_read(c, am_abs(c)); set_zn(st, st->a); return 0;
        case 0x5D: st->a ^= bus_read(c, am_abx(c)); set_zn(st, st->a); return 0;
        case 0x59: st->a ^= bus_read(c, am_aby(c)); set_zn(st, st->a); return 0;
        case 0x41: st->a ^= bus_read(c, am_izx(c)); set_zn(st, st->a); return 0;
        case 0x51: st->a ^= bus_read(c, am_izy(c)); set_zn(st, st->a); return 0;

        /* BIT */
        case 0x24:
            v = bus_read(c, am_zp(c));
            st->p = (uint8_t)((st->p & ~(FLAG_Z | FLAG_V | FLAG_N)) |
                              ((st->a & v) == 0u ? FLAG_Z : 0u) | (v & 0xC0u));
            return 0;
        case 0x2C:
            v = bus_read(c, am_abs(c));
            st->p = (uint8_t)((st->p & ~(FLAG_Z | FLAG_V | FLAG_N)) |
                              ((st->a & v) == 0u ? FLAG_Z : 0u) | (v & 0xC0u));
            return 0;

        /* ADC */
        case 0x69: op_adc(st, fetch8(c)); return 0;
        case 0x65: op_adc(st, bus_read(c, am_zp(c))); return 0;
        case 0x75: op_adc(st, bus_read(c, am_zpx(c))); return 0;
        case 0x6D: op_adc(st, bus_read(c, am_abs(c))); return 0;
        case 0x7D: op_adc(st, bus_read(c, am_abx(c))); return 0;
        case 0x79: op_adc(st, bus_read(c, am_aby(c))); return 0;
        case 0x61: op_adc(st, bus_read(c, am_izx(c))); return 0;
        case 0x71: op_adc(st, bus_read(c, am_izy(c))); return 0;

        /* SBC */
        case 0xE9: op_adc(st, (uint8_t)(fetch8(c) ^ 0xFFu)); return 0;
        case 0xE5: op_adc(st, (uint8_t)(bus_read(c, am_zp(c)) ^ 0xFFu)); return 0;
        case 0xF5: op_adc(st, (uint8_t)(bus_read(c, am_zpx(c)) ^ 0xFFu)); return 0;
        case 0xED: op_adc(st, (uint8_t)(bus_read(c, am_abs(c)) ^ 0xFFu)); return 0;
        case 0xFD: op_adc(st, (uint8_t)(bus_read(c, am_abx(c)) ^ 0xFFu)); return 0;
        case 0xF9: op_adc(st, (uint8_t)(bus_read(c, am_aby(c)) ^ 0xFFu)); return 0;
        case 0xE1: op_adc(st, (uint8_t)(bus_read(c, am_izx(c)) ^ 0xFFu)); return 0;
        case 0xF1: op_adc(st, (uint8_t)(bus_read(c, am_izy(c)) ^ 0xFFu)); return 0;

        /* CMP */
        case 0xC9: op_cmp(st, st->a, fetch8(c)); return 0;
        case 0xC5: op_cmp(st, st->a, bus_read(c, am_zp(c))); return 0;
        case 0xD5: op_cmp(st, st->a, bus_read(c, am_zpx(c))); return 0;
        case 0xCD: op_cmp(st, st->a, bus_read(c, am_abs(c))); return 0;
        case 0xDD: op_cmp(st, st->a, bus_read(c, am_abx(c))); return 0;
        case 0xD9: op_cmp(st, st->a, bus_read(c, am_aby(c))); return 0;
        case 0xC1: op_cmp(st, st->a, bus_read(c, am_izx(c))); return 0;
        case 0xD1: op_cmp(st, st->a, bus_read(c, am_izy(c))); return 0;

        /* CPX */
        case 0xE0: op_cmp(st, st->x, fetch8(c)); return 0;
        case 0xE4: op_cmp(st, st->x, bus_read(c, am_zp(c))); return 0;
        case 0xEC: op_cmp(st, st->x, bus_read(c, am_abs(c))); return 0;

        /* CPY */
        case 0xC0: op_cmp(st, st->y, fetch8(c)); return 0;
        case 0xC4: op_cmp(st, st->y, bus_read(c, am_zp(c))); return 0;
        case 0xCC: op_cmp(st, st->y, bus_read(c, am_abs(c))); return 0;

        /* INC / DEC / INX / DEX / INY / DEY */
        case 0xE6: addr = am_zp(c); v = (uint8_t)(bus_read(c, addr) + 1u); bus_write(c, addr, v); set_zn(st, v); return 0;
        case 0xF6: addr = am_zpx(c); v = (uint8_t)(bus_read(c, addr) + 1u); bus_write(c, addr, v); set_zn(st, v); return 0;
        case 0xEE: addr = am_abs(c); v = (uint8_t)(bus_read(c, addr) + 1u); bus_write(c, addr, v); set_zn(st, v); return 0;
        case 0xFE: addr = am_abx(c); v = (uint8_t)(bus_read(c, addr) + 1u); bus_write(c, addr, v); set_zn(st, v); return 0;

        case 0xC6: addr = am_zp(c); v = (uint8_t)(bus_read(c, addr) - 1u); bus_write(c, addr, v); set_zn(st, v); return 0;
        case 0xD6: addr = am_zpx(c); v = (uint8_t)(bus_read(c, addr) - 1u); bus_write(c, addr, v); set_zn(st, v); return 0;
        case 0xCE: addr = am_abs(c); v = (uint8_t)(bus_read(c, addr) - 1u); bus_write(c, addr, v); set_zn(st, v); return 0;
        case 0xDE: addr = am_abx(c); v = (uint8_t)(bus_read(c, addr) - 1u); bus_write(c, addr, v); set_zn(st, v); return 0;

        case 0xE8: st->x = (uint8_t)(st->x + 1u); set_zn(st, st->x); return 0;
        case 0xCA: st->x = (uint8_t)(st->x - 1u); set_zn(st, st->x); return 0;
        case 0xC8: st->y = (uint8_t)(st->y + 1u); set_zn(st, st->y); return 0;
        case 0x88: st->y = (uint8_t)(st->y - 1u); set_zn(st, st->y); return 0;

        /* ASL */
        case 0x0A:
            st->p = (uint8_t)((st->p & ~FLAG_C) | ((st->a >> 7) & 1u));
            st->a = (uint8_t)(st->a << 1); set_zn(st, st->a); return 0;
        case 0x06: addr = am_zp(c); goto do_asl;
        case 0x16: addr = am_zpx(c); goto do_asl;
        case 0x0E: addr = am_abs(c); goto do_asl;
        case 0x1E: addr = am_abx(c);
        do_asl:
            v = bus_read(c, addr);
            st->p = (uint8_t)((st->p & ~FLAG_C) | ((v >> 7) & 1u));
            v = (uint8_t)(v << 1);
            bus_write(c, addr, v); set_zn(st, v); return 0;

        /* LSR */
        case 0x4A:
            st->p = (uint8_t)((st->p & ~FLAG_C) | (st->a & 1u));
            st->a >>= 1; set_zn(st, st->a); return 0;
        case 0x46: addr = am_zp(c); goto do_lsr;
        case 0x56: addr = am_zpx(c); goto do_lsr;
        case 0x4E: addr = am_abs(c); goto do_lsr;
        case 0x5E: addr = am_abx(c);
        do_lsr:
            v = bus_read(c, addr);
            st->p = (uint8_t)((st->p & ~FLAG_C) | (v & 1u));
            v >>= 1;
            bus_write(c, addr, v); set_zn(st, v); return 0;

        /* ROL */
        case 0x2A:
            tmp = st->p & FLAG_C;
            st->p = (uint8_t)((st->p & ~FLAG_C) | ((st->a >> 7) & 1u));
            st->a = (uint8_t)((st->a << 1) | tmp); set_zn(st, st->a); return 0;
        case 0x26: addr = am_zp(c); goto do_rol;
        case 0x36: addr = am_zpx(c); goto do_rol;
        case 0x2E: addr = am_abs(c); goto do_rol;
        case 0x3E: addr = am_abx(c);
        do_rol:
            v = bus_read(c, addr);
            tmp = st->p & FLAG_C;
            st->p = (uint8_t)((st->p & ~FLAG_C) | ((v >> 7) & 1u));
            v = (uint8_t)((v << 1) | tmp);
            bus_write(c, addr, v); set_zn(st, v); return 0;

        /* ROR */
        case 0x6A:
            tmp = (uint8_t)((st->p & FLAG_C) << 7);
            st->p = (uint8_t)((st->p & ~FLAG_C) | (st->a & 1u));
            st->a = (uint8_t)((st->a >> 1) | tmp); set_zn(st, st->a); return 0;
        case 0x66: addr = am_zp(c); goto do_ror;
        case 0x76: addr = am_zpx(c); goto do_ror;
        case 0x6E: addr = am_abs(c); goto do_ror;
        case 0x7E: addr = am_abx(c);
        do_ror:
            v = bus_read(c, addr);
            tmp = (uint8_t)((st->p & FLAG_C) << 7);
            st->p = (uint8_t)((st->p & ~FLAG_C) | (v & 1u));
            v = (uint8_t)((v >> 1) | tmp);
            bus_write(c, addr, v); set_zn(st, v); return 0;

        /* Branches */
        case 0x10: op_branch(c, (st->p & FLAG_N) == 0u); return 0;
        case 0x30: op_branch(c, (st->p & FLAG_N) != 0u); return 0;
        case 0x50: op_branch(c, (st->p & FLAG_V) == 0u); return 0;
        case 0x70: op_branch(c, (st->p & FLAG_V) != 0u); return 0;
        case 0x90: op_branch(c, (st->p & FLAG_C) == 0u); return 0;
        case 0xB0: op_branch(c, (st->p & FLAG_C) != 0u); return 0;
        case 0xD0: op_branch(c, (st->p & FLAG_Z) == 0u); return 0;
        case 0xF0: op_branch(c, (st->p & FLAG_Z) != 0u); return 0;

        /* Jumps & Calls */
        case 0x4C: st->pc = fetch16(c); return 0;
        case 0x6C: {
            /* 6502 page-wrapping indirect JMP bug */
            uint16_t ptr = fetch16(c);
            uint16_t hi_ptr = (uint16_t)((ptr & 0xFF00u) | ((ptr + 1u) & 0x00FFu));
            st->pc = (uint16_t)(bus_read(c, ptr) | ((uint16_t)bus_read(c, hi_ptr) << 8));
            return 0;
        }
        case 0x20: {
            uint16_t target = fetch16(c);
            uint16_t ret = (uint16_t)(st->pc - 1u);
            push8(c, (uint8_t)(ret >> 8));
            push8(c, (uint8_t)(ret & 0xFFu));
            st->pc = target;
            return 0;
        }
        case 0x60: {
            uint8_t lo = pull8(c);
            uint8_t hi = pull8(c);
            st->pc = (uint16_t)(((uint16_t)(lo | ((uint16_t)hi << 8))) + 1u);
            return 0;
        }
        case 0x40: {
            st->p = (uint8_t)((pull8(c) & ~FLAG_B) | FLAG_U);
            uint8_t lo = pull8(c);
            uint8_t hi = pull8(c);
            st->pc = (uint16_t)(lo | ((uint16_t)hi << 8));
            return 1;
        }
        case 0x00: {
            /* BRK */
            st->pc = (uint16_t)(st->pc + 1u);
            push8(c, (uint8_t)(st->pc >> 8));
            push8(c, (uint8_t)(st->pc & 0xFFu));
            push8(c, (uint8_t)(st->p | FLAG_B | FLAG_U));
            st->p |= FLAG_I;
            st->pc = (uint16_t)(c->rom->prg[0x7FFEu] | ((uint16_t)c->rom->prg[0x7FFFu] << 8));
            return 0;
        }

        /* Flags & NOP */
        case 0x18: st->p &= (uint8_t)~FLAG_C; return 0;
        case 0x38: st->p |= FLAG_C; return 0;
        case 0x58: st->p &= (uint8_t)~FLAG_I; return 0;
        case 0x78: st->p |= FLAG_I; return 0;
        case 0xB8: st->p &= (uint8_t)~FLAG_V; return 0;
        case 0xD8: st->p &= (uint8_t)~FLAG_D; return 0;
        case 0xF8: st->p |= FLAG_D; return 0;
        case 0xEA: return 0;

        default:
            *err_out = GAP_ERR_UNOFFICIAL;
            return -1;
    }
}

GapError gap_init(const GapRom *rom, GapState *st, uint32_t max_instrs) {
    memset(st, 0, sizeof(*st));
    st->s = 0xFDu;
    st->p = (uint8_t)(FLAG_I | FLAG_U);
    st->pc = (uint16_t)(rom->prg[0x7FFCu] | ((uint16_t)rom->prg[0x7FFDu] << 8));
    if (max_instrs == 0) max_instrs = 500000u;

    CpuCtx c;
    c.rom = rom;
    c.st = st;
    c.pad[0] = 0;
    c.pad[1] = 0;
    c.poll2002 = 0;
    c.in_init = 1;
    c.cur_pc = st->pc;
    c.watch = NULL;

    for (uint32_t i = 0; i < max_instrs; i++) {
        uint16_t before_pc = st->pc;
        GapError err = GAP_OK;
        int rc = exec_one(&c, &err);
        if (rc < 0) return err;
        /* Idle loop reached: NMI enabled and instruction jumped back to itself (e.g. JMP self or BEQ/BNE self). */
        if (st->nmi_enabled && st->pc == before_pc) {
            st->idle_pc = st->pc;
            st->idle_s = st->s;
            return GAP_OK;
        }
    }
    return GAP_ERR_STEP_LIMIT;
}

GapError gap_step(const GapRom *rom, GapState *st, uint8_t pad1, uint8_t pad2,
                  GapWatch *watch, uint32_t max_instrs) {
    if (!st->nmi_enabled) return GAP_ERR_NO_NMI;
    if (max_instrs == 0) max_instrs = 500000u;

    CpuCtx c;
    c.rom = rom;
    c.st = st;
    c.pad[0] = pad1;
    c.pad[1] = pad2;
    c.poll2002 = 0;
    c.in_init = 0;
    c.cur_pc = st->pc;
    c.watch = watch;

    /* Tick + NMI entry */
    st->vblank = 1u;
    push8(&c, (uint8_t)(st->pc >> 8));
    push8(&c, (uint8_t)(st->pc & 0xFFu));
    push8(&c, (uint8_t)((st->p & ~FLAG_B) | FLAG_U));
    st->p |= FLAG_I;
    st->pc = (uint16_t)(rom->prg[0x7FFAu] | ((uint16_t)rom->prg[0x7FFBu] << 8));

    for (uint32_t i = 0; i < max_instrs; i++) {
        GapError err = GAP_OK;
        int rc = exec_one(&c, &err);
        if (rc < 0) return err;
        if (rc == 1) {
            if (st->pc != st->idle_pc) return GAP_ERR_BAD_RTI;
            return GAP_OK;
        }
    }
    return GAP_ERR_STEP_LIMIT;
}

GapError gap_step_fast(const GapRom *rom, GapState *st, uint8_t pad1, uint8_t pad2) {
    return gap_step(rom, st, pad1, pad2, NULL, 500000u);
}
