/*
 * lifted.h — Self-contained NROM lifted-machine (L) interpreter with
 *            RAM write-site PC tracing for tools/lift/gap.
 *
 * Implements the lifted machine L of docs/optimality.md for any NROM
 * (mapper 0) NES image whose work happens in its NMI handler:
 *   - 151 official 2A03 (NMOS 6502, BCD ignored) opcodes
 *   - 2 KiB RAM ($0000-$07FF, mirrored through $1FFF)
 *   - 16 KiB or 32 KiB PRG-ROM ($8000-$FFFF)
 *   - Minimal $2000/$2002/$2006/$2007 PPU interface (NMI enable, vblank flag,
 *     CHR-ROM reads via $2006/$2007)
 *   - Standard controller shift registers ($4016/$4017)
 *   - Optional RAM write-site watcher recording (pc, addr, old_val, new_val)
 *
 * Hardware references:
 *   https://www.nesdev.org/wiki/CPU_memory_map
 *   https://www.nesdev.org/wiki/CPU_interrupts
 *   https://www.nesdev.org/wiki/Standard_controller
 *   https://www.nesdev.org/wiki/PPU_registers
 */

#ifndef LIFT_GAP_LIFTED_H
#define LIFT_GAP_LIFTED_H

#include <stddef.h>
#include <stdint.h>

#define GAP_RAM_SIZE 2048
#define GAP_PRG_SIZE 32768
#define GAP_CHR_SIZE 8192

#define FLAG_C 0x01u
#define FLAG_Z 0x02u
#define FLAG_I 0x04u
#define FLAG_D 0x08u
#define FLAG_B 0x10u
#define FLAG_U 0x20u
#define FLAG_V 0x40u
#define FLAG_N 0x80u

typedef struct {
    uint8_t prg[GAP_PRG_SIZE];
    uint8_t chr[GAP_CHR_SIZE];
    uint8_t prg_banks;
    uint8_t chr_banks;
    uint8_t mapper;
} GapRom;

typedef struct {
    uint8_t ram[GAP_RAM_SIZE];
    uint8_t a, x, y, s, p;
    uint8_t nmi_enabled;
    uint8_t vblank;
    uint8_t strobe;
    uint8_t shift[2];
    uint16_t pc;
    uint16_t idle_pc;
    uint8_t idle_s;
    uint8_t vram_inc32;
    uint8_t ppu_w;
    uint8_t ppu_buf;
    uint16_t ppu_v;
    uint16_t ppu_t;
} GapState;

typedef struct {
    uint16_t pc;
    uint16_t addr;
    uint8_t old_val;
    uint8_t new_val;
} GapWriteEvent;

typedef struct {
    uint64_t mask[32]; /* 2048-bit bitmap of watched RAM addresses */
    GapWriteEvent *events;
    size_t count;
    size_t cap;
    int overflow;
    /* Optional per-step live-in (read-before-write) tracking */
    int track_live;
    uint64_t written[32];
    uint64_t live_in[32];
} GapWatch;

typedef enum {
    GAP_OK = 0,
    GAP_ERR_UNOFFICIAL = 1,
    GAP_ERR_PC_RANGE = 2,
    GAP_ERR_STEP_LIMIT = 3,
    GAP_ERR_NO_NMI = 4,
    GAP_ERR_BAD_RTI = 5
} GapError;

int gap_load_rom(const char *path, GapRom *rom, char *err, size_t errlen);
int gap_load_rom_mem(const uint8_t *buf, size_t len, GapRom *rom, char *err, size_t errlen);

/* Run reset routine until the idle loop (backward branch/jump self-loop with NMI enabled). */
GapError gap_init(const GapRom *rom, GapState *st, uint32_t max_instrs);

/* Execute one NMI step (tick + NMI entry + instructions until RTI returns to idle_pc). */
GapError gap_step(const GapRom *rom, GapState *st, uint8_t pad1, uint8_t pad2,
                  GapWatch *watch, uint32_t max_instrs);

/* Fast NMI step without watch overhead. */
GapError gap_step_fast(const GapRom *rom, GapState *st, uint8_t pad1, uint8_t pad2);

uint64_t gap_hash_bytes(const uint8_t *data, size_t len);
uint64_t gap_state_hash(const GapState *st);
int gap_state_eq(const GapState *a, const GapState *b);

static inline void gap_watch_clear(GapWatch *w) {
    w->count = 0;
    w->overflow = 0;
}

static inline void gap_watch_add(GapWatch *w, uint16_t addr) {
    addr &= 0x7FFu;
    w->mask[addr >> 6] |= (1ULL << (addr & 63u));
}

static inline int gap_watch_has(const GapWatch *w, uint16_t addr) {
    addr &= 0x7FFu;
    return (int)((w->mask[addr >> 6] >> (addr & 63u)) & 1ULL);
}

#endif /* LIFT_GAP_LIFTED_H */
