/*
 * banked.h: step-level interpreter for games on NROM or MMC1 whose work happens in the NMI handler.
 *
 * It is the machine of tools/lift/exact with three things added, each of which a banked game needs:
 *   - the program counter is a (bank, address) pair: PRG ROM is switched by the MMC1,
 *   - 8 KiB of cartridge RAM at $6000-$7FFF is part of the state, and code may run from it,
 *   - cycles are counted, so that $2002 and a handler that overruns its frame behave as on a console.
 * It is untrusted: a tool for finding and measuring things, not for proving them. It has no PPU and
 * no APU. Nothing about a particular game is in it.
 *
 * https://www.nesdev.org/wiki/MMC1
 * https://www.nesdev.org/wiki/CPU_memory_map
 * https://www.nesdev.org/wiki/PPU_registers
 * https://www.nesdev.org/wiki/Standard_controller
 */
#ifndef BANKED_H
#define BANKED_H

#include <stddef.h>
#include <stdint.h>

#define BK_RAM 2048
#define BK_WRAM 8192
#define BK_MAX_PRG (512 * 1024)
#define BK_CHR 8192

/* A physical code or data place: PRG ROM offset, or BK_PHYS_WRAM + offset, or BK_PHYS_RAM + offset. */
#define BK_PHYS_WRAM BK_MAX_PRG
#define BK_PHYS_RAM (BK_PHYS_WRAM + BK_WRAM)
#define BK_PHYS_SIZE (BK_PHYS_RAM + BK_RAM)

typedef struct {
    uint8_t prg[BK_MAX_PRG];
    uint32_t prg_len;
    uint8_t chr[BK_CHR]; /* the first 8 KiB of CHR ROM, which a game can read back through $2007 */
    uint32_t chr_len;    /* 0: CHR RAM, whose content is not modelled and reads as 0 */
    uint8_t mapper;      /* 0 or 1 */
} BkRom;

/* Plain bytes without pointers; bk_init clears it whole, so memcpy, memcmp and hashing are safe. */
typedef struct {
    uint8_t ram[BK_RAM];
    uint8_t wram[BK_WRAM];
    uint8_t a, x, y, s, p;
    uint8_t nmi_on;       /* bit 7 of the last write to $2000 */
    uint8_t vblank;       /* the flag that $2002 shows and clears */
    uint8_t strobe, shift[2];
    uint8_t ppu_w, ppu_inc, ppu_buf; /* the $2005/$2006 toggle, bit 2 of $2000, $2007's buffer */
    uint16_t ppu_v;       /* the address in $2006 */
    uint8_t mask;         /* the last write to $2001 */
    uint8_t spr_y, spr_tile, spr_x; /* sprite 0 at the last OAM DMA */
    uint8_t hit;          /* sprite 0's flag as the last frame left it */
    uint8_t m_shift, m_count, m_ctrl, m_chr0, m_chr1, m_prg; /* MMC1 */
    uint8_t idle_s;
    uint16_t pc, idle_pc;
} BkState;

typedef enum {
    BK_OK = 0,
    BK_BAD_OPCODE,    /* an opcode outside the 151 official ones */
    BK_PC_OPEN,       /* the PC is in RAM below $2000, in registers or in $4020-$5FFF */
    BK_STEP_LIMIT,    /* more instructions in a step than allowed */
    BK_BAD_RETURN,    /* RTI did not come back to the idle loop */
    BK_NMI_OFF        /* the handler came back with NMI off: no further step */
} BkError;

/* What a run is told and what it reports. Any pointer may be NULL. */
#define BK_CUT_OWN (-1)
#define BK_CUT_NEVER (-2)
typedef struct {
    uint32_t max_instrs;    /* per step; 0: 2,000,000 */
    uint32_t hit_row, hit_col; /* the first dot of sprite 0, by rows, that lies over a dot of the background */
    int miss_tile;          /* a tile with which sprite 0 is never hit, for example an empty one; -1: none */
    uint8_t allow_ram_code; /* 1: go on when the PC is below $2000 */
    uint8_t plain_loop;     /* 1: never use the fast loop (fast.inc); the results are the same */
    /* Nested handlers. A game that switches NMI on some instructions before its RTI can get the next
     * NMI there, when the handler ran for almost exactly a frame. The step then ends early, inside the
     * handler, and the next step starts from that place; its own RTI comes back to the rest of the old
     * handler, which it finishes. BK_CUT_OWN lets the tool's cycle count decide; BK_CUT_NEVER runs to
     * the idle loop; a number c >= 0 ends the step c instructions after the one that switched NMI on. */
    int cut;

    /* If not NULL: the pads of the frames from the step's first on, used in place of bk_step's pads.
     * A handler that overruns reads the controllers of the frame in which it reads them. */
    const uint8_t (*pads)[2];
    uint32_t npads;

    uint32_t *exec;         /* [BK_PHYS_SIZE] times the instruction at this place was run */
    uint16_t *wr_lo, *wr_hi;/* [BK_PHYS_SIZE] lowest and highest address written by it */
    uint32_t *wr_n;         /* [BK_PHYS_SIZE] number of writes by it */

    /* Called for each write below $8000 inside [watch_lo, watch_hi], if not NULL. */
    void (*watch)(void *user, const BkState *s, uint16_t pc, uint16_t addr, uint8_t old, uint8_t val);
    void *user;
    uint16_t watch_lo, watch_hi;

    /* results of the last step */
    uint64_t instrs, cycles;
    uint64_t in_blocks;     /* instructions so far, over all steps, that ran in translated code (trans.inc) */
    uint32_t frames;        /* frames the step took: 1, or more if the handler overran.
                               After bk_init: the frame in which the idle loop was reached. */
    uint32_t late;          /* cycles of the next frame that the step used up, if it was cut */
    uint8_t was_cut;
    uint8_t min_s;
    uint16_t err_pc, err_addr;
} BkRun;

int bk_load(const char *path, BkRom *rom, char *err, size_t errlen);
void bk_run_default(BkRun *r);
/* Power-on with RAM and cartridge RAM as given (NULL: zero), up to the idle loop. */
BkError bk_init(const BkRom *rom, BkRun *r, BkState *s, const uint8_t *ram, const uint8_t *wram);
/* One vertical blank and the handler it starts, up to the RTI. */
BkError bk_step(const BkRom *rom, BkRun *r, BkState *s, uint8_t pad1, uint8_t pad2);
/* The physical place that a CPU address names now. */
uint32_t bk_phys(const BkRom *rom, const BkState *s, uint16_t addr);
const char *bk_error(BkError e);

#endif
