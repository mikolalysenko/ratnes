/*
 * clocked.h: a step machine that counts every cycle, for NROM, UNROM, CNROM, AxROM, MMC2 and MMC5 games.
 *
 * tools/banked steps a game from handler to handler, which is enough when nothing happens in between.
 * Some games keep stirring a random number in the loop that waits for the next vertical blank, or
 * leave NMI on while the handler works, so that a long handler is interrupted by the next one. Then
 * what a frame does depends on how many cycles the last one took, exactly. This machine counts them:
 *   - the picture chip's dots, the dot that an odd frame leaves out, the vertical blank flag and the
 *     cycle in which the processor sees the NMI,
 *   - the interrupt poll before an instruction's last cycle,
 *   - sprite DMA (513 or 514 cycles) and the sample channel's DMA (3 or 4, in every relation to the
 *     processor's writes and to sprite DMA), with the controller bit that it can swallow.
 * A step goes from one NMI to the next, wherever the program is then: nested handlers need no care.
 *
 * It is untrusted: a tool for finding and measuring things, not for proving them. There is no picture
 * and no sound in it, and nothing about a particular game is in it. tests/test_clocked.py compares it
 * with `ratnes`, all 2,048 bytes of RAM after every frame.
 *
 * Built with -DCK_PICTURE it also keeps video memory and knows when sprite 0 is hit, which a game with
 * a split screen needs: AxROM and MMC2 are refused without it, and without it sprite 0 is never hit. A state is then
 * 10 KiB larger.
 * Only as much of the picture is followed as that takes: the address in the chip up to the last line of
 * sprite 0, and the background under it. After that the address counts as unknown until the program
 * sets it again, and using it before then is an error, not a guess. On an MMC2 the tiles that are fetched switch
 * the banks of patterns, so there the whole picture is followed, tile by tile.
 * Of $4015 only bit 4 is known, whether a sample plays, and a program may read it only to look at that bit alone.
 * The sprite overflow flag is left out: bit 5 of a read of $2002 is always 0 here. That is a guess, and
 * wrong in a frame that shows more than eight sprites in a line, so a program that uses the bit, or runs
 * what such a read left on the bus, has to be checked on `ratnes`.
 *
 * The MMC5 is here with its banks, its multiplier and the interrupt of its line counter, which follows from
 * when the picture is on, so it needs no CK_PICTURE. With this board sprite 0 is never hit, in either build, and
 * RAM on the cartridge, reads of the board's own RAM and its sound interrupt end a run with an error.
 *
 * https://www.nesdev.org/wiki/MMC5
 * https://www.nesdev.org/wiki/UxROM
 * https://www.nesdev.org/wiki/CNROM
 * https://www.nesdev.org/wiki/AxROM
 * https://www.nesdev.org/wiki/MMC2
 * https://www.nesdev.org/wiki/Mirroring
 * https://www.nesdev.org/wiki/PPU_scrolling
 * https://www.nesdev.org/wiki/PPU_OAM#Sprite_0_hits
 * https://www.nesdev.org/wiki/PPU_sprite_evaluation
 * https://www.nesdev.org/wiki/PPU_frame_timing
 * https://www.nesdev.org/wiki/CPU_interrupts
 * https://www.nesdev.org/wiki/DMA
 * https://www.nesdev.org/wiki/APU_DMC
 */
#ifndef CLOCKED_H
#define CLOCKED_H

#include <stddef.h>
#include <stdint.h>

#define CK_RAM 2048
#define CK_MAX_PRG (272 * 1024)
#define CK_MAX_CHR (128 * 1024)

typedef struct {
    /* An MMC2's banks of 8 KiB are laid out as sixteen banks of 16 KiB, each with the fixed one at A000 as its
     * upper half, and the last 16 KiB: the fixed page can then use the fast 16 KiB mapping. */
    uint8_t prg[CK_MAX_PRG];
    uint32_t prg_len;
    uint8_t mapper; /* 0, 2, 3, 5, 7 or 9 */
    uint8_t conflicts; /* a write to the board meets the byte that the ROM puts on the bus */
    uint8_t open;   /* there is nothing at 4020 to 7FFF */
    uint8_t wires;  /* the nametables: KIT_HORIZONTAL or KIT_VERTICAL (tools/kit/ines.h); AxROM shows one at a time */
    uint32_t chr_len; /* 0: character RAM */
    uint8_t chr[CK_MAX_CHR];
    /* The JMP at this offset closes a waiting loop, which is run in one go:
     * 1: LDA zp; ADC zp2; STA zp2; JMP back, 2: JMP to itself, 3: INC zp2; CLC; LDA zp2; ADC zp; STA zp2; JMP back. */
    uint8_t stirs[CK_MAX_PRG];
} CkRom;

/* Plain bytes without pointers; ck_init clears it whole, so memcpy, memcmp and hashing are safe.
 * Times are CPU cycles or dots since power-on. ck_rebase makes states of different age comparable. */
typedef struct {
    uint8_t ram[CK_RAM];
    uint64_t cyc;      /* the first cycle of the next instruction */
    uint64_t vbl;      /* the dot that sets the next vertical blank flag */
    uint64_t tick;     /* sample channel: the cycle of the timer's next tick */
    uint64_t request;  /* ... the first cycle in which its DMA may stop the processor, or CK_NEVER */
    uint64_t starts;   /* ... until this cycle a sample that was just started waits like a first byte */
    uint64_t loaded;   /* ... the cycle in which a sample's first byte came */
    uint64_t stops;    /* ... until this cycle a sample that was just stopped may still stop the processor */
    uint32_t frame;    /* vertical blanks begun so far */
    uint16_t pc, left; /* left: bytes of the sample still to fetch */
    uint16_t length, period;
    uint16_t begin, next; /* sample channel: where the sample starts, and the address of its next byte */
    uint8_t a, x, y, s, p;
    uint8_t bank;
    uint8_t ctrl, mask;
    uint8_t flag;      /* the vertical blank flag */
    uint8_t seen;      /* bit 0: the flag's end has been done for this frame, bit 1: the dot left out */
    uint8_t nmi;       /* an NMI is due */
    uint8_t oam;       /* a sprite DMA is due before the next instruction */
    uint8_t bits, full, kind; /* sample channel: bits left, buffer full, kind of request: 0 next byte, 1 first byte, 2 broken off */
    uint8_t strobe, shift[2];
    uint8_t rate;      /* sample channel: $4010 as written; its upper bits matter once a sample plays */
    uint8_t pad_[2];
    /* MMC5 */
    uint64_t asked;    /* the cycle since which its interrupt is pending, or CK_NEVER */
    uint8_t mode, page[4]; /* $5100, $5114 to $5117 */
    uint8_t factor[2]; /* $5205, $5206 */
    uint8_t target, enabled; /* $5203, bit 7 of $5204 */
    uint8_t in_frame, counter; /* bit 6 of $5204, and the lines counted */
    uint8_t mmc5_line;      /* lines of this picture whose start is done */
    uint8_t resume;    /* the first line that can be found since the picture went on */
    uint8_t kept;      /* the board still knows the nametable address that the chip reads next */
    uint8_t pad5_[2];
#ifdef CK_PICTURE
    int32_t drawn;     /* the dot of this picture up to which it was followed: 0 is the start of line 0 */
    int32_t fetched;   /* the last line in which sprites were looked up for the next one */
    uint16_t v, t;     /* the chip's address, and the one it is reloaded from */
    uint16_t v0;       /* `v` at the start of the line */
    uint8_t fine, second, buffer, known; /* fine x, the write toggle, the read buffer, whether `v` is known */
    uint8_t hit, past; /* sprite 0 was hit; its last line is over, or it was hit */
    uint8_t upper;     /* the nametable that the board shows, if it shows one at a time */
    uint8_t wires;     /* 0 that, else 1 + CkRom's */
    uint8_t fixed;     /* the patterns are ROM: `chr` holds the bank that is switched in */
    uint8_t oam_at;
    uint8_t bus;       /* the byte that last went over the chip's data pins; it doesn't fade here */
    uint8_t blind;     /* the board's own nametables and banks aren't followed, so nothing of this is */
    uint8_t sprite[4]; /* the first sprite */
    /* MMC2 only */
    uint8_t banks[4];  /* what B000, C000, D000 and E000 were given */
    uint8_t latch[2];  /* for each half of the patterns: 0 after tile FD, 1 after tile FE */
    uint8_t line[34];  /* the background's patterns in this line, the first two fetched in the line before */
    uint8_t row;       /* the pattern of sprite 0 in this line */
    uint8_t sprites[256];
    uint8_t found[24]; /* place, tile and attributes of the eight sprites found for the next line */
    uint8_t pal[32];
    uint8_t nt[2048];
    uint8_t chr[8192];
#endif
} CkState;

#define CK_NEVER 0xFFFFFFFFFFFFFFFFull

typedef enum {
    CK_OK = 0,
    CK_BAD_OPCODE, /* an opcode that stops the processor, or one outside the official 151 if those are not allowed */
    CK_PC_OPEN,    /* the program counter left ROM, and RAM code is not allowed */
    CK_STUCK,      /* no NMI for 16 frames */
    CK_UNMODELLED  /* a sample that asks for an interrupt, or another register of that kind */
} CkError;

/* What a run is told and what it reports. Pointers may be NULL. */
typedef struct {
    uint8_t allow_ram_code;
    uint8_t unofficial;      /* run the unofficial opcodes too, but for the few that no two consoles agree on */
    uint8_t open_bus;        /* run code at 4020 to 7FFF on boards with nothing there: it reads what is left on the bus */
    uint64_t opened;         /* result: instructions run there, over all steps */
    uint32_t *exec;          /* [CK_MAX_PRG] times the instruction at this place was run */
    uint8_t *exec_page;      /* [CK_MAX_PRG] and the upper three bits of its address, the last time */
    uint32_t *exec_ram;      /* [CK_RAM] the same for code in RAM */
    void (*watch)(void *user, const CkState *s, uint16_t pc, uint16_t addr, uint8_t old, uint8_t val);
    void *user;
    uint16_t watch_lo, watch_hi; /* RAM addresses for which `watch` is called on a write */
    /* results */
    uint8_t late, late_old[8]; /* writes of the last step that came after the vertical blank had begun */
    uint16_t late_at[8];
    uint16_t err_pc, err_addr;
    uint64_t instrs;         /* over all steps */
} CkRun;

/* Which of the console's power-on phases: docs/nondeterminism.md. */
typedef struct { uint8_t dot_offset, get_first; } CkPhase;

int ck_load(const char *path, CkRom *rom, char *err, size_t errlen);
/* Power-on with RAM as given (NULL: zero), up to the first vertical blank. */
CkError ck_init(const CkRom *rom, CkRun *r, CkState *s, CkPhase phase, const uint8_t *ram);
/* From one vertical blank to the next: the NMI if one is due, and the program until the next is.
 * The pads hold for the whole frame, A in bit 0 to Right in bit 7. */
CkError ck_frame(const CkRom *rom, CkRun *r, CkState *s, uint8_t pad1, uint8_t pad2);
/* RAM as it was when the vertical blank began, which is what `ratnes` shows after a frame. */
void ck_sample(const CkRun *r, const CkState *s, uint8_t out[CK_RAM]);
/* Shifts all times by whole pairs of cycles so that equal machines have equal bytes. */
void ck_rebase(CkState *s);
/* The place in PRG ROM that the processor finds at `pc`, from 8000 on. */
uint32_t ck_place(const CkRom *rom, const CkState *s, uint16_t pc);
const char *ck_error(CkError e);

#endif
