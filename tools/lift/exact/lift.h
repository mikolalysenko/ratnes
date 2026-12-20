/*
 * lift.h — Exact interpreter for the lifted NES machine L (docs/optimality.md).
 *
 * Machine L models an NROM (mapper 0) game whose work happens in its NMI handler:
 * - 151 official 2A03 (NMOS 6502, no decimal mode) opcodes
 * - 2 KiB internal RAM ($0000-$07FF) mirrored through $1FFF
 * - 16 KiB or 32 KiB PRG-ROM at $8000-$FFFF
 * - Two standard controller ports ($4016/$4017) as shift registers
 * - NMI-enable bit from writes to $2000 (and PPU register mirrors)
 * - Vertical blank flag (set on tick, cleared on $2002 read)
 * - Everything else: oracle on reads, ignored on writes. No PPU, no APU, no cycles.
 *
 * Hardware references:
 * - https://www.nesdev.org/wiki/CPU_memory_map
 * - https://www.nesdev.org/wiki/CPU_power_up_state
 * - https://www.nesdev.org/wiki/CPU_interrupts
 * - https://www.nesdev.org/wiki/Standard_controller
 * - https://www.nesdev.org/wiki/PPU_registers
 */

#ifndef LIFT_H
#define LIFT_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define LIFT_RAM_SIZE 2048
#define LIFT_PRG_SIZE 32768
#define LIFT_CHR_SIZE 8192

/* CPU status flags (6502 P register). Bit 5 (U) is always 1, bit 4 (B) is 0 in register. */
#define LIFT_FLAG_C 0x01u
#define LIFT_FLAG_Z 0x02u
#define LIFT_FLAG_I 0x04u
#define LIFT_FLAG_D 0x08u
#define LIFT_FLAG_B 0x10u
#define LIFT_FLAG_U 0x20u
#define LIFT_FLAG_V 0x40u
#define LIFT_FLAG_N 0x80u

typedef struct {
    uint8_t prg[LIFT_PRG_SIZE];
    uint8_t chr[LIFT_CHR_SIZE];
    uint8_t prg_banks; /* 1 (16 KiB mirrored) or 2 (32 KiB) */
    uint8_t chr_banks; /* 0 (CHR-RAM/none) or 1 (8 KiB CHR-ROM) */
    uint8_t mapper;
    uint8_t flags6;
    uint8_t flags7;
} LiftRom;

/*
 * Plain-byte state of machine L at a step boundary (idle loop).
 * Contains no pointers and zero uninitialized padding when initialized via lift_init;
 * safe to memcpy, memcmp, and hash directly.
 */
typedef struct {
    uint8_t ram[LIFT_RAM_SIZE];
    uint8_t a;
    uint8_t x;
    uint8_t y;
    uint8_t s;
    uint8_t p;
    uint8_t nmi_enabled; /* bit 7 of last write to $2000 */
    uint8_t vblank;      /* vertical blank flag */
    uint8_t strobe;      /* bit 0 of last write to $4016 */
    uint8_t shift[2];    /* controller 1 and 2 shift registers */
    uint16_t pc;         /* current PC (idle loop address at step boundaries) */
    uint16_t idle_pc;    /* idle loop PC recorded at end of step 0 */
    uint8_t idle_s;      /* SP at idle loop */
    /* Optional minimal $2006/$2007 CHR-ROM read state (used only when cfg.chr_2007=1) */
    uint8_t vram_inc32;  /* bit 2 of last write to $2000 */
    uint8_t ppu_w;       /* $2005/$2006 write latch (cleared by $2002 read) */
    uint8_t ppu_buf;     /* $2007 1-byte read buffer */
    uint16_t ppu_v;      /* current PPU address ($0000-$3FFF) */
    uint16_t ppu_t;      /* temporary PPU address latch */
} LiftState;

typedef enum {
    LIFT_OK = 0,
    LIFT_ERR_UNOFFICIAL_OPCODE = 1,
    LIFT_ERR_JUMP_RAM = 2,
    LIFT_ERR_PC_OUT_OF_ROM = 3,
    LIFT_ERR_SP_OUT_OF_RANGE = 4,
    LIFT_ERR_EARLY_NMI_ENABLE = 5,
    LIFT_ERR_NO_2002_READ = 6,
    LIFT_ERR_IDLE_WRITE_2000 = 7,
    LIFT_ERR_NMI_DISABLED_AT_RTI = 8,
    LIFT_ERR_RTI_BAD_RETURN = 9,
    LIFT_ERR_STEP_LIMIT = 10,
    LIFT_ERR_NMI_NOT_ENABLED = 11,
    LIFT_ERR_SP_WRAP = 12
} LiftError;

/*
 * Oracle policies for reads outside RAM, PRG-ROM, and controller ports
 * (in particular $2002 bits 0-6, reset VBlank wait ticks, and unmapped/PPU/APU reads).
 */
typedef enum {
    LIFT_POLICY_ALT1 = 0,       /* Toggle oracle bits every 1 $2002 poll (0x00, 0x7F, ...) */
    LIFT_POLICY_DELAY5 = 1,     /* 5 polls low (0x00), 5 polls high (0x7F), repeating */
    LIFT_POLICY_RANDOM = 2,     /* xorshift64 random bytes on every oracle read */
    LIFT_POLICY_ALT1_INV = 3,   /* Opposite phase of ALT1 (0x7F, 0x00, ...), 0xFF other reads */
    LIFT_POLICY_DELAY13 = 4,    /* 13 polls low, 13 polls high, 0x55 other reads */
    LIFT_POLICY_COUNT = 5
} LiftOraclePolicy;

typedef struct {
    LiftOraclePolicy policy;
    uint64_t seed;              /* PRNG seed for LIFT_POLICY_RANDOM */
    uint8_t sp_min;             /* Inclusive minimum allowed stack pointer (default 0x00) */
    uint8_t sp_max;             /* Inclusive maximum allowed stack pointer (default 0xFF) */
    uint32_t max_instrs;        /* Safety cap per step (default 500000) */
    uint8_t check_side_conds;   /* 1 to enforce all L side conditions (default 1) */
    uint8_t joy_open_bus;       /* Bits 5-7 ORed into $4016/$4017 reads (0x00, 0x40, or 0xFF=oracle) */
    uint8_t chr_2007;           /* 1: serve $2007 reads < $2000 from CHR-ROM via $2006; 0: oracle */
    const uint8_t *init_ram;    /* Optional 2048-byte power-on RAM (NULL => all 0x00) */
} LiftConfig;

/* Diagnostic details returned from lift_init / lift_step (optional, pass NULL for max speed). */
typedef struct {
    uint64_t instrs;            /* Instructions executed in this step */
    uint64_t poll_2002_count;   /* Reads of $2002 during this step */
    uint64_t oracle_reads;      /* Total non-RAM/ROM/joypad reads (including $2002) */
    uint64_t joy_reads;         /* Reads of $4016/$4017 */
    uint64_t writes_after_nmi_enable; /* Writes between enabling NMI ($2000 bit 7=1) and RTI */
    uint64_t instrs_after_nmi_enable; /* Instructions between enabling NMI and RTI */
    uint16_t err_pc;            /* PC where an error occurred */
    uint16_t err_addr;          /* Target/faulting address if applicable */
    uint8_t err_opcode;         /* Opcode if LIFT_ERR_UNOFFICIAL_OPCODE */
    uint8_t min_sp;             /* Lowest SP observed during step */
    uint8_t max_sp;             /* Highest SP observed during step */
    uint8_t saw_disable_nmi;
    uint8_t saw_read_2002;
    uint8_t saw_enable_nmi;
    uint64_t prng_state;        /* Updated PRNG state (pass back in cfg.seed if chaining) */
} LiftStepInfo;

/* Load an iNES image from a file or memory buffer. Checks mapper 0 and valid PRG size. */
int lift_load_rom(const char *path, LiftRom *rom, char *errbuf, size_t errlen);
int lift_load_rom_mem(const uint8_t *data, size_t len, LiftRom *rom, char *errbuf, size_t errlen);

/* Default configuration: ALT1 policy, sp_min=0x00, sp_max=0xFF, all side conditions checked. */
LiftConfig lift_default_config(void);

/* Step 0: power-on reset routine until the idle loop. */
LiftError lift_init(const LiftRom *rom, const LiftConfig *cfg, LiftState *state, LiftStepInfo *info);

/* One NMI handler step: tick -> NMI entry -> instructions until RTI back to idle loop. */
LiftError lift_step(const LiftRom *rom, const LiftConfig *cfg, LiftState *state,
                    uint8_t pad1, uint8_t pad2, LiftStepInfo *info);

/* Fast path for benchmarking and BFS (uses ALT1 policy, enforces side conditions, no info stats). */
LiftError lift_step_fast(const LiftRom *rom, LiftState *state, uint8_t pad1, uint8_t pad2);

const char *lift_error_name(LiftError err);
const char *lift_policy_name(LiftOraclePolicy policy);
int lift_parse_policy(const char *name, LiftOraclePolicy *out);

uint64_t lift_state_hash(const LiftState *state);
int lift_state_eq(const LiftState *a, const LiftState *b);

#ifdef __cplusplus
}
#endif

#endif /* LIFT_H */
