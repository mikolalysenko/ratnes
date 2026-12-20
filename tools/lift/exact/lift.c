/*
 * lift.c — Exact interpreter for the lifted NES machine L (docs/optimality.md).
 *
 * Implements the 151 official 2A03 (NMOS 6502, no decimal mode) opcodes,
 * 2 KiB mirrored RAM, NROM PRG-ROM, controller shift registers, NMI-enable bit,
 * vertical blank flag, configurable oracle policies, and all side-condition checks.
 *
 * Hardware references:
 * - https://www.nesdev.org/6502_cpu.txt
 * - https://www.nesdev.org/wiki/CPU_memory_map
 * - https://www.nesdev.org/wiki/CPU_power_up_state
 * - https://www.nesdev.org/wiki/CPU_interrupts
 * - https://www.nesdev.org/wiki/Standard_controller
 * - https://www.nesdev.org/wiki/PPU_registers
 */

#include "lift.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* ---------- iNES loader (mapper 0 only) ---------- */

int lift_load_rom_mem(const uint8_t *data, size_t len, LiftRom *rom, char *errbuf, size_t errlen) {
    if (!data || !rom || len < 16) {
        if (errbuf) snprintf(errbuf, errlen, "ROM too small (%zu bytes)", len);
        return -1;
    }
    if (data[0] != 'N' || data[1] != 'E' || data[2] != 'S' || data[3] != 0x1A) {
        if (errbuf) snprintf(errbuf, errlen, "invalid iNES magic");
        return -1;
    }
    uint8_t prg_banks = data[4];
    uint8_t chr_banks = data[5];
    uint8_t flags6 = data[6];
    uint8_t flags7 = data[7];
    uint8_t mapper = (uint8_t)((flags6 >> 4) | (flags7 & 0xF0u));
    /* NES 2.0 header check: mapper bits 8..11 in byte 8 */
    int is_nes2 = ((flags7 & 0x0Cu) == 0x08u);
    if (is_nes2 && (data[8] & 0x0Fu) != 0) {
        if (errbuf) snprintf(errbuf, errlen, "unsupported NES 2.0 mapper (not 0)");
        return -1;
    }
    if (mapper != 0) {
        if (errbuf) snprintf(errbuf, errlen, "unsupported mapper %u (mapper 0 NROM only)", mapper);
        return -1;
    }
    if (prg_banks != 1 && prg_banks != 2) {
        if (errbuf) snprintf(errbuf, errlen, "unsupported NROM PRG bank count %u (expected 1 or 2)", prg_banks);
        return -1;
    }
    size_t trainer = (flags6 & 0x04u) ? 512 : 0;
    size_t prg_bytes = (size_t)prg_banks * 16384u;
    if (len < 16 + trainer + prg_bytes) {
        if (errbuf) snprintf(errbuf, errlen, "truncated iNES image (need %zu, got %zu)",
                             16 + trainer + prg_bytes, len);
        return -1;
    }

    memset(rom, 0, sizeof(*rom));
    rom->prg_banks = prg_banks;
    rom->chr_banks = chr_banks;
    rom->mapper = mapper;
    rom->flags6 = flags6;
    rom->flags7 = flags7;

    const uint8_t *prg_src = data + 16 + trainer;
    if (prg_banks == 1) {
        /* 16 KiB NROM-128: mirrored across $8000-$BFFF and $C000-$FFFF. */
        memcpy(rom->prg, prg_src, 16384);
        memcpy(rom->prg + 16384, prg_src, 16384);
    } else {
        memcpy(rom->prg, prg_src, 32768);
    }
    if (chr_banks >= 1 && len >= 16 + trainer + prg_bytes + LIFT_CHR_SIZE) {
        memcpy(rom->chr, prg_src + prg_bytes, LIFT_CHR_SIZE);
    }
    return 0;
}

int lift_load_rom(const char *path, LiftRom *rom, char *errbuf, size_t errlen) {
    FILE *f = fopen(path, "rb");
    if (!f) {
        if (errbuf) snprintf(errbuf, errlen, "cannot open ROM '%s'", path);
        return -1;
    }
    if (fseek(f, 0, SEEK_END) != 0) {
        fclose(f);
        if (errbuf) snprintf(errbuf, errlen, "fseek failed on '%s'", path);
        return -1;
    }
    long sz = ftell(f);
    if (sz < 0 || sz > 4 * 1024 * 1024) {
        fclose(f);
        if (errbuf) snprintf(errbuf, errlen, "invalid ROM size %ld", sz);
        return -1;
    }
    rewind(f);
    uint8_t *buf = (uint8_t *)malloc((size_t)sz);
    if (!buf) {
        fclose(f);
        if (errbuf) snprintf(errbuf, errlen, "out of memory reading ROM");
        return -1;
    }
    size_t got = fread(buf, 1, (size_t)sz, f);
    fclose(f);
    if (got != (size_t)sz) {
        free(buf);
        if (errbuf) snprintf(errbuf, errlen, "short read on ROM '%s'", path);
        return -1;
    }
    int rc = lift_load_rom_mem(buf, (size_t)sz, rom, errbuf, errlen);
    free(buf);
    return rc;
}

LiftConfig lift_default_config(void) {
    LiftConfig cfg;
    memset(&cfg, 0, sizeof(cfg));
    cfg.policy = LIFT_POLICY_ALT1;
    cfg.seed = 0x9E3779B97F4A7C15ULL;
    cfg.sp_min = 0x00u;
    cfg.sp_max = 0xFFu;
    cfg.max_instrs = 500000u;
    cfg.check_side_conds = 1u;
    cfg.joy_open_bus = 0x00u;
    cfg.chr_2007 = 1u;
    cfg.init_ram = NULL;
    return cfg;
}

const char *lift_error_name(LiftError err) {
    switch (err) {
        case LIFT_OK: return "ok";
        case LIFT_ERR_UNOFFICIAL_OPCODE: return "unofficial_opcode";
        case LIFT_ERR_JUMP_RAM: return "jump_or_return_into_ram";
        case LIFT_ERR_PC_OUT_OF_ROM: return "pc_outside_rom";
        case LIFT_ERR_SP_OUT_OF_RANGE: return "sp_out_of_range";
        case LIFT_ERR_EARLY_NMI_ENABLE: return "nmi_enabled_before_last_write";
        case LIFT_ERR_NO_2002_READ: return "no_2002_read_between_nmi_disable_and_enable";
        case LIFT_ERR_IDLE_WRITE_2000: return "write_2000_in_idle_loop";
        case LIFT_ERR_NMI_DISABLED_AT_RTI: return "nmi_disabled_at_rti";
        case LIFT_ERR_RTI_BAD_RETURN: return "rti_bad_return_target";
        case LIFT_ERR_STEP_LIMIT: return "step_instruction_limit_exceeded";
        case LIFT_ERR_NMI_NOT_ENABLED: return "nmi_not_enabled_for_step";
        case LIFT_ERR_SP_WRAP: return "sp_wraparound";
        default: return "unknown_error";
    }
}

const char *lift_policy_name(LiftOraclePolicy policy) {
    switch (policy) {
        case LIFT_POLICY_ALT1: return "alt1";
        case LIFT_POLICY_DELAY5: return "delay5";
        case LIFT_POLICY_RANDOM: return "random";
        case LIFT_POLICY_ALT1_INV: return "alt1_inv";
        case LIFT_POLICY_DELAY13: return "delay13";
        default: return "unknown";
    }
}

int lift_parse_policy(const char *name, LiftOraclePolicy *out) {
    if (strcmp(name, "alt1") == 0) { *out = LIFT_POLICY_ALT1; return 0; }
    if (strcmp(name, "delay5") == 0) { *out = LIFT_POLICY_DELAY5; return 0; }
    if (strcmp(name, "random") == 0) { *out = LIFT_POLICY_RANDOM; return 0; }
    if (strcmp(name, "alt1_inv") == 0) { *out = LIFT_POLICY_ALT1_INV; return 0; }
    if (strcmp(name, "delay13") == 0) { *out = LIFT_POLICY_DELAY13; return 0; }
    return -1;
}

/* FNV-1a / splitmix-mixed 64-bit hash over LiftState bytes. */
uint64_t lift_state_hash(const LiftState *state) {
    const uint8_t *p = (const uint8_t *)state;
    uint64_t h = 14695981039346656037ULL;
    size_t n = sizeof(LiftState);
    size_t i = 0;
    for (; i + 8 <= n; i += 8) {
        uint64_t w;
        memcpy(&w, p + i, 8);
        h ^= w;
        h *= 1099511628211ULL;
    }
    for (; i < n; i++) {
        h ^= p[i];
        h *= 1099511628211ULL;
    }
    h ^= h >> 33;
    h *= 0xFF51AFD7ED558CCDULL;
    h ^= h >> 33;
    return h;
}

int lift_state_eq(const LiftState *a, const LiftState *b) {
    return memcmp(a, b, sizeof(LiftState)) == 0;
}

/* ---------- Internal execution context ---------- */

typedef struct {
    const LiftRom *rom;
    const LiftConfig *cfg;
    LiftState *st;
    uint8_t pads[2];
    int is_init; /* 1 during step 0 (reset), 0 during NMI handler step */

    /* Oracle state */
    uint64_t poll_2002_count;
    uint64_t oracle_reads;
    uint64_t joy_reads;
    uint64_t prng;

    /* Side-condition tracking during NMI handler */
    uint8_t saw_disable_nmi;
    uint8_t saw_read_2002_after_disable;
    uint8_t saw_enable_nmi;
    uint64_t writes_after_nmi_enable;
    uint64_t instrs_after_nmi_enable;
    uint8_t min_sp;
    uint8_t max_sp;
    uint8_t sp_check_active; /* 1 during step, or after first TXS in init */

    /* Step-0 idle-loop detection */
    uint32_t instr_count;
    uint32_t first_nmi_enable_step;
    uint32_t last_2000_write_step;
    uint8_t saw_nmi_enable_ever;

    /* Error reporting */
    LiftError err;
    uint16_t err_pc;
    uint16_t err_addr;
    uint8_t err_opcode;
} ExecCtx;

static inline uint64_t xorshift64(uint64_t *s) {
    uint64_t x = *s;
    if (x == 0) x = 0x9E3779B97F4A7C15ULL;
    x ^= x << 13;
    x ^= x >> 7;
    x ^= x << 17;
    *s = x;
    return x;
}

static inline uint8_t oracle_other_byte(ExecCtx *ctx) {
    ctx->oracle_reads++;
    switch (ctx->cfg->policy) {
        case LIFT_POLICY_ALT1:
            return 0x00u;
        case LIFT_POLICY_DELAY5:
            return 0x00u;
        case LIFT_POLICY_RANDOM:
            return (uint8_t)(xorshift64(&ctx->prng) & 0xFFu);
        case LIFT_POLICY_ALT1_INV:
            return 0xFFu;
        case LIFT_POLICY_DELAY13:
            return 0x55u;
        default:
            return 0x00u;
    }
}

static inline uint8_t oracle_2002_read(ExecCtx *ctx) {
    uint64_t n = ctx->poll_2002_count++;
    ctx->oracle_reads++;

    /*
     * During step 0 (reset), NMI is disabled and the game polls $2002.7 waiting
     * for vertical blank ticks. Inject a tick according to the policy so reset
     * exits its VBlank wait loops.
     */
    if (ctx->is_init && !ctx->st->vblank) {
        int tick_now = 0;
        switch (ctx->cfg->policy) {
            case LIFT_POLICY_ALT1:
            case LIFT_POLICY_ALT1_INV:
                tick_now = 1;
                break;
            case LIFT_POLICY_DELAY5:
                tick_now = ((n % 5u) == 4u);
                break;
            case LIFT_POLICY_DELAY13:
                tick_now = ((n % 13u) == 12u);
                break;
            case LIFT_POLICY_RANDOM:
                tick_now = ((xorshift64(&ctx->prng) & 3u) == 0u);
                break;
            default:
                tick_now = 1;
                break;
        }
        if (tick_now) {
            ctx->st->vblank = 1u;
        }
    }

    uint8_t vbl_bit = ctx->st->vblank ? 0x80u : 0x00u;
    /* Reading $2002 clears the vertical blank flag and the $2005/$2006 write latch.
     * https://www.nesdev.org/wiki/PPU_registers#PPUSTATUS */
    ctx->st->vblank = 0u;
    ctx->st->ppu_w = 0u;

    if (!ctx->is_init && ctx->saw_disable_nmi && !ctx->st->nmi_enabled) {
        ctx->saw_read_2002_after_disable = 1u;
    }

    uint8_t low7 = 0;
    switch (ctx->cfg->policy) {
        case LIFT_POLICY_ALT1:
            low7 = (n & 1u) ? 0x7Fu : 0x00u;
            break;
        case LIFT_POLICY_ALT1_INV:
            low7 = (n & 1u) ? 0x00u : 0x7Fu;
            break;
        case LIFT_POLICY_DELAY5:
            low7 = ((n / 5u) & 1u) ? 0x7Fu : 0x00u;
            break;
        case LIFT_POLICY_DELAY13:
            low7 = ((n / 13u) & 1u) ? 0x7Fu : 0x00u;
            break;
        case LIFT_POLICY_RANDOM:
            low7 = (uint8_t)(xorshift64(&ctx->prng) & 0x7Fu);
            break;
        default:
            low7 = (n & 1u) ? 0x7Fu : 0x00u;
            break;
    }
    return (uint8_t)(vbl_bit | low7);
}

static inline uint8_t mem_read(ExecCtx *ctx, uint16_t addr) {
    if (addr < 0x2000u) {
        return ctx->st->ram[addr & 0x07FFu];
    }
    if (addr >= 0x8000u) {
        return ctx->rom->prg[addr & 0x7FFFu];
    }
    if (addr < 0x4000u) {
        uint8_t reg = (uint8_t)(addr & 7u);
        if (reg == 2u) {
            return oracle_2002_read(ctx);
        }
        if (reg == 7u && ctx->cfg->chr_2007) {
            /* Buffered PPUDATA ($2007) read from CHR-ROM ($0000-$1FFF).
             * https://www.nesdev.org/wiki/PPU_registers#PPUDATA */
            uint8_t ret = ctx->st->ppu_buf;
            uint16_t v = ctx->st->ppu_v & 0x3FFFu;
            if (v < LIFT_CHR_SIZE && ctx->rom->chr_banks >= 1) {
                ctx->st->ppu_buf = ctx->rom->chr[v];
            } else {
                ctx->st->ppu_buf = oracle_other_byte(ctx);
            }
            ctx->st->ppu_v = (uint16_t)((ctx->st->ppu_v + (ctx->st->vram_inc32 ? 32u : 1u)) & 0x3FFFu);
            return ret;
        }
        return oracle_other_byte(ctx);
    }
    if (addr == 0x4016u || addr == 0x4017u) {
        /* Standard NES controller shift register (https://www.nesdev.org/wiki/Standard_controller). */
        int port = (int)(addr - 0x4016u);
        ctx->joy_reads++;
        if (ctx->st->strobe) {
            ctx->st->shift[0] = ctx->pads[0];
            ctx->st->shift[1] = ctx->pads[1];
        }
        uint8_t bit = ctx->st->shift[port] & 1u;
        if (!ctx->st->strobe) {
            ctx->st->shift[port] = (uint8_t)((ctx->st->shift[port] >> 1) | 0x80u);
        }
        uint8_t hi = ctx->cfg->joy_open_bus;
        if (hi == 0xFFu) {
            hi = (uint8_t)(oracle_other_byte(ctx) & 0xE0u);
        } else {
            hi &= 0xE0u;
        }
        return (uint8_t)(hi | bit);
    }
    return oracle_other_byte(ctx);
}

static inline void mem_write(ExecCtx *ctx, uint16_t addr, uint8_t val, uint16_t cur_pc) {
    if (!ctx->is_init && ctx->saw_enable_nmi) {
        ctx->writes_after_nmi_enable++;
        if (ctx->cfg->check_side_conds && ctx->err == LIFT_OK) {
            ctx->err = LIFT_ERR_EARLY_NMI_ENABLE;
            ctx->err_pc = cur_pc;
            ctx->err_addr = addr;
        }
    }

    if (addr < 0x2000u) {
        ctx->st->ram[addr & 0x07FFu] = val;
        return;
    }
    if (addr < 0x4000u) {
        uint8_t reg = (uint8_t)(addr & 7u);
        if (reg == 0u) {
            uint8_t en = (val & 0x80u) ? 1u : 0u;
            ctx->st->vram_inc32 = (val & 0x04u) ? 1u : 0u;
            if (ctx->is_init) {
                ctx->last_2000_write_step = ctx->instr_count + 1u;
                if (en && !ctx->saw_nmi_enable_ever) {
                    ctx->saw_nmi_enable_ever = 1u;
                    ctx->first_nmi_enable_step = ctx->instr_count + 1u;
                }
            } else if (ctx->cfg->check_side_conds) {
                if (!en) {
                    ctx->saw_disable_nmi = 1u;
                    ctx->saw_read_2002_after_disable = 0u;
                } else {
                    if (!ctx->saw_disable_nmi || !ctx->saw_read_2002_after_disable) {
                        if (ctx->err == LIFT_OK) {
                            ctx->err = LIFT_ERR_NO_2002_READ;
                            ctx->err_pc = cur_pc;
                            ctx->err_addr = addr;
                        }
                    } else if (ctx->saw_enable_nmi) {
                        if (ctx->err == LIFT_OK) {
                            ctx->err = LIFT_ERR_EARLY_NMI_ENABLE;
                            ctx->err_pc = cur_pc;
                            ctx->err_addr = addr;
                        }
                    } else {
                        ctx->saw_enable_nmi = 1u;
                    }
                }
            } else {
                if (!en) {
                    ctx->saw_disable_nmi = 1u;
                    ctx->saw_read_2002_after_disable = 0u;
                } else if (ctx->saw_disable_nmi && ctx->saw_read_2002_after_disable) {
                    ctx->saw_enable_nmi = 1u;
                }
            }
            ctx->st->nmi_enabled = en;
        } else if (ctx->cfg->chr_2007) {
            if (reg == 5u) {
                ctx->st->ppu_w ^= 1u;
            } else if (reg == 6u) {
                if (!ctx->st->ppu_w) {
                    ctx->st->ppu_t = (uint16_t)((ctx->st->ppu_t & 0x00FFu) | (((uint16_t)val & 0x3Fu) << 8));
                    ctx->st->ppu_w = 1u;
                } else {
                    ctx->st->ppu_t = (uint16_t)((ctx->st->ppu_t & 0xFF00u) | val);
                    ctx->st->ppu_v = ctx->st->ppu_t;
                    ctx->st->ppu_w = 0u;
                }
            } else if (reg == 7u) {
                ctx->st->ppu_v = (uint16_t)((ctx->st->ppu_v + (ctx->st->vram_inc32 ? 32u : 1u)) & 0x3FFFu);
            }
        }
        return;
    }
    if (addr == 0x4016u) {
        uint8_t s = val & 1u;
        if (s || ctx->st->strobe) {
            ctx->st->shift[0] = ctx->pads[0];
            ctx->st->shift[1] = ctx->pads[1];
        }
        ctx->st->strobe = s;
        return;
    }
    /* All other writes (other PPU/APU regs, ROM) are ignored in machine L. */
}

static inline void check_sp(ExecCtx *ctx, uint16_t cur_pc) {
    uint8_t s = ctx->st->s;
    if (s < ctx->min_sp) ctx->min_sp = s;
    if (s > ctx->max_sp) ctx->max_sp = s;
    if (ctx->cfg->check_side_conds && ctx->sp_check_active) {
        if (s < ctx->cfg->sp_min || s > ctx->cfg->sp_max) {
            if (ctx->err == LIFT_OK) {
                ctx->err = LIFT_ERR_SP_OUT_OF_RANGE;
                ctx->err_pc = cur_pc;
                ctx->err_addr = (uint16_t)(0x0100u | s);
            }
        }
    }
}

static inline void push(ExecCtx *ctx, uint8_t val, uint16_t cur_pc) {
    if (ctx->cfg->check_side_conds && ctx->st->s == 0x00u && ctx->err == LIFT_OK) {
        ctx->err = LIFT_ERR_SP_WRAP;
        ctx->err_pc = cur_pc;
        ctx->err_addr = 0x0100u;
    }
    ctx->st->ram[0x0100u | ctx->st->s] = val;
    ctx->st->s = (uint8_t)(ctx->st->s - 1u);
    check_sp(ctx, cur_pc);
}

static inline uint8_t pop(ExecCtx *ctx, uint16_t cur_pc) {
    if (ctx->cfg->check_side_conds && ctx->st->s == 0xFFu && ctx->err == LIFT_OK) {
        ctx->err = LIFT_ERR_SP_WRAP;
        ctx->err_pc = cur_pc;
        ctx->err_addr = 0x01FFu;
    }
    ctx->st->s = (uint8_t)(ctx->st->s + 1u);
    check_sp(ctx, cur_pc);
    return ctx->st->ram[0x0100u | ctx->st->s];
}

static inline void check_jump_target(ExecCtx *ctx, uint16_t target, uint16_t cur_pc) {
    if (!ctx->cfg->check_side_conds) return;
    if (target < 0x2000u) {
        if (ctx->err == LIFT_OK) {
            ctx->err = LIFT_ERR_JUMP_RAM;
            ctx->err_pc = cur_pc;
            ctx->err_addr = target;
        }
    } else if (target < 0x8000u) {
        if (ctx->err == LIFT_OK) {
            ctx->err = LIFT_ERR_PC_OUT_OF_ROM;
            ctx->err_pc = cur_pc;
            ctx->err_addr = target;
        }
    }
}

static inline void set_nz(LiftState *st, uint8_t v) {
    st->p = (uint8_t)((st->p & ~(LIFT_FLAG_N | LIFT_FLAG_Z)) |
                      (v & 0x80u) | (v == 0 ? LIFT_FLAG_Z : 0u));
}

static inline void do_adc(LiftState *st, uint8_t val) {
    /* 2A03 has no BCD decimal mode (https://www.nesdev.org/wiki/CPU). */
    uint16_t carry = (st->p & LIFT_FLAG_C) ? 1u : 0u;
    uint16_t sum = (uint16_t)st->a + (uint16_t)val + carry;
    uint8_t res = (uint8_t)(sum & 0xFFu);
    uint8_t ov = (~(st->a ^ val) & (st->a ^ res) & 0x80u) ? LIFT_FLAG_V : 0u;
    st->a = res;
    st->p = (uint8_t)((st->p & ~(LIFT_FLAG_C | LIFT_FLAG_V | LIFT_FLAG_N | LIFT_FLAG_Z)) |
                      (sum > 0xFFu ? LIFT_FLAG_C : 0u) | ov |
                      (res & 0x80u) | (res == 0 ? LIFT_FLAG_Z : 0u));
}

static inline void do_cmp(LiftState *st, uint8_t reg, uint8_t val) {
    uint8_t res = (uint8_t)(reg - val);
    st->p = (uint8_t)((st->p & ~(LIFT_FLAG_C | LIFT_FLAG_N | LIFT_FLAG_Z)) |
                      (reg >= val ? LIFT_FLAG_C : 0u) |
                      (res & 0x80u) | (res == 0 ? LIFT_FLAG_Z : 0u));
}

static inline uint8_t do_asl(LiftState *st, uint8_t v) {
    uint8_t c = (v & 0x80u) ? LIFT_FLAG_C : 0u;
    uint8_t r = (uint8_t)(v << 1);
    st->p = (uint8_t)((st->p & ~(LIFT_FLAG_C | LIFT_FLAG_N | LIFT_FLAG_Z)) |
                      c | (r & 0x80u) | (r == 0 ? LIFT_FLAG_Z : 0u));
    return r;
}

static inline uint8_t do_lsr(LiftState *st, uint8_t v) {
    uint8_t c = (v & 0x01u) ? LIFT_FLAG_C : 0u;
    uint8_t r = (uint8_t)(v >> 1);
    st->p = (uint8_t)((st->p & ~(LIFT_FLAG_C | LIFT_FLAG_N | LIFT_FLAG_Z)) |
                      c | (r == 0 ? LIFT_FLAG_Z : 0u));
    return r;
}

static inline uint8_t do_rol(LiftState *st, uint8_t v) {
    uint8_t old_c = (st->p & LIFT_FLAG_C) ? 1u : 0u;
    uint8_t new_c = (v & 0x80u) ? LIFT_FLAG_C : 0u;
    uint8_t r = (uint8_t)((v << 1) | old_c);
    st->p = (uint8_t)((st->p & ~(LIFT_FLAG_C | LIFT_FLAG_N | LIFT_FLAG_Z)) |
                      new_c | (r & 0x80u) | (r == 0 ? LIFT_FLAG_Z : 0u));
    return r;
}

static inline uint8_t do_ror(LiftState *st, uint8_t v) {
    uint8_t old_c = (st->p & LIFT_FLAG_C) ? 0x80u : 0u;
    uint8_t new_c = (v & 0x01u) ? LIFT_FLAG_C : 0u;
    uint8_t r = (uint8_t)((v >> 1) | old_c);
    st->p = (uint8_t)((st->p & ~(LIFT_FLAG_C | LIFT_FLAG_N | LIFT_FLAG_Z)) |
                      new_c | (r & 0x80u) | (r == 0 ? LIFT_FLAG_Z : 0u));
    return r;
}

static inline uint8_t fetch8(const LiftRom *rom, uint16_t *pc) {
    uint8_t v = rom->prg[(*pc) & 0x7FFFu];
    (*pc)++;
    return v;
}

static inline uint16_t fetch16(const LiftRom *rom, uint16_t *pc) {
    uint8_t lo = rom->prg[(*pc) & 0x7FFFu];
    (*pc)++;
    uint8_t hi = rom->prg[(*pc) & 0x7FFFu];
    (*pc)++;
    return (uint16_t)(lo | ((uint16_t)hi << 8));
}

/* Address-mode helpers */
static inline uint16_t addr_zp(const LiftRom *rom, uint16_t *pc) {
    return (uint16_t)fetch8(rom, pc);
}
static inline uint16_t addr_zpx(const LiftRom *rom, const LiftState *st, uint16_t *pc) {
    return (uint16_t)((uint8_t)(fetch8(rom, pc) + st->x));
}
static inline uint16_t addr_zpy(const LiftRom *rom, const LiftState *st, uint16_t *pc) {
    return (uint16_t)((uint8_t)(fetch8(rom, pc) + st->y));
}
static inline uint16_t addr_abs(const LiftRom *rom, uint16_t *pc) {
    return fetch16(rom, pc);
}
static inline uint16_t addr_abx(const LiftRom *rom, const LiftState *st, uint16_t *pc) {
    return (uint16_t)(fetch16(rom, pc) + st->x);
}
static inline uint16_t addr_aby(const LiftRom *rom, const LiftState *st, uint16_t *pc) {
    return (uint16_t)(fetch16(rom, pc) + st->y);
}
static inline uint16_t addr_izx(const LiftRom *rom, const LiftState *st, uint16_t *pc) {
    uint8_t ptr = (uint8_t)(fetch8(rom, pc) + st->x);
    uint8_t lo = st->ram[ptr];
    uint8_t hi = st->ram[(uint8_t)(ptr + 1u)];
    return (uint16_t)(lo | ((uint16_t)hi << 8));
}
static inline uint16_t addr_izy(const LiftRom *rom, const LiftState *st, uint16_t *pc) {
    uint8_t ptr = fetch8(rom, pc);
    uint8_t lo = st->ram[ptr];
    uint8_t hi = st->ram[(uint8_t)(ptr + 1u)];
    return (uint16_t)((uint16_t)(lo | ((uint16_t)hi << 8)) + st->y);
}

/*
 * Execute a single official 6502 instruction.
 * Returns 1 if RTI executed (caller checks handler completion), 0 otherwise.
 */
static inline int exec_one(ExecCtx *ctx) {
    LiftState *st = ctx->st;
    const LiftRom *rom = ctx->rom;
    uint16_t pc = st->pc;

    if (pc < 0x8000u) {
        ctx->err = LIFT_ERR_PC_OUT_OF_ROM;
        ctx->err_pc = pc;
        ctx->err_addr = pc;
        return 0;
    }

    uint16_t cur_pc = pc;
    uint8_t op = rom->prg[pc & 0x7FFFu];
    pc++;

    if (!ctx->is_init && ctx->saw_enable_nmi && op != 0x40u) {
        ctx->instrs_after_nmi_enable++;
    }

    uint16_t a;
    uint8_t v;
    int8_t rel;

    switch (op) {
        /* ---- ORA ---- */
        case 0x09: st->a |= fetch8(rom, &pc); set_nz(st, st->a); break;
        case 0x05: st->a |= st->ram[addr_zp(rom, &pc)]; set_nz(st, st->a); break;
        case 0x15: st->a |= st->ram[addr_zpx(rom, st, &pc)]; set_nz(st, st->a); break;
        case 0x0D: a = addr_abs(rom, &pc); st->a |= mem_read(ctx, a); set_nz(st, st->a); break;
        case 0x1D: a = addr_abx(rom, st, &pc); st->a |= mem_read(ctx, a); set_nz(st, st->a); break;
        case 0x19: a = addr_aby(rom, st, &pc); st->a |= mem_read(ctx, a); set_nz(st, st->a); break;
        case 0x01: a = addr_izx(rom, st, &pc); st->a |= mem_read(ctx, a); set_nz(st, st->a); break;
        case 0x11: a = addr_izy(rom, st, &pc); st->a |= mem_read(ctx, a); set_nz(st, st->a); break;

        /* ---- AND ---- */
        case 0x29: st->a &= fetch8(rom, &pc); set_nz(st, st->a); break;
        case 0x25: st->a &= st->ram[addr_zp(rom, &pc)]; set_nz(st, st->a); break;
        case 0x35: st->a &= st->ram[addr_zpx(rom, st, &pc)]; set_nz(st, st->a); break;
        case 0x2D: a = addr_abs(rom, &pc); st->a &= mem_read(ctx, a); set_nz(st, st->a); break;
        case 0x3D: a = addr_abx(rom, st, &pc); st->a &= mem_read(ctx, a); set_nz(st, st->a); break;
        case 0x39: a = addr_aby(rom, st, &pc); st->a &= mem_read(ctx, a); set_nz(st, st->a); break;
        case 0x21: a = addr_izx(rom, st, &pc); st->a &= mem_read(ctx, a); set_nz(st, st->a); break;
        case 0x31: a = addr_izy(rom, st, &pc); st->a &= mem_read(ctx, a); set_nz(st, st->a); break;

        /* ---- EOR ---- */
        case 0x49: st->a ^= fetch8(rom, &pc); set_nz(st, st->a); break;
        case 0x45: st->a ^= st->ram[addr_zp(rom, &pc)]; set_nz(st, st->a); break;
        case 0x55: st->a ^= st->ram[addr_zpx(rom, st, &pc)]; set_nz(st, st->a); break;
        case 0x4D: a = addr_abs(rom, &pc); st->a ^= mem_read(ctx, a); set_nz(st, st->a); break;
        case 0x5D: a = addr_abx(rom, st, &pc); st->a ^= mem_read(ctx, a); set_nz(st, st->a); break;
        case 0x59: a = addr_aby(rom, st, &pc); st->a ^= mem_read(ctx, a); set_nz(st, st->a); break;
        case 0x41: a = addr_izx(rom, st, &pc); st->a ^= mem_read(ctx, a); set_nz(st, st->a); break;
        case 0x51: a = addr_izy(rom, st, &pc); st->a ^= mem_read(ctx, a); set_nz(st, st->a); break;

        /* ---- ADC ---- */
        case 0x69: do_adc(st, fetch8(rom, &pc)); break;
        case 0x65: do_adc(st, st->ram[addr_zp(rom, &pc)]); break;
        case 0x75: do_adc(st, st->ram[addr_zpx(rom, st, &pc)]); break;
        case 0x6D: a = addr_abs(rom, &pc); do_adc(st, mem_read(ctx, a)); break;
        case 0x7D: a = addr_abx(rom, st, &pc); do_adc(st, mem_read(ctx, a)); break;
        case 0x79: a = addr_aby(rom, st, &pc); do_adc(st, mem_read(ctx, a)); break;
        case 0x61: a = addr_izx(rom, st, &pc); do_adc(st, mem_read(ctx, a)); break;
        case 0x71: a = addr_izy(rom, st, &pc); do_adc(st, mem_read(ctx, a)); break;

        /* ---- SBC ---- */
        case 0xE9: do_adc(st, (uint8_t)(fetch8(rom, &pc) ^ 0xFFu)); break;
        case 0xE5: do_adc(st, (uint8_t)(st->ram[addr_zp(rom, &pc)] ^ 0xFFu)); break;
        case 0xF5: do_adc(st, (uint8_t)(st->ram[addr_zpx(rom, st, &pc)] ^ 0xFFu)); break;
        case 0xED: a = addr_abs(rom, &pc); do_adc(st, (uint8_t)(mem_read(ctx, a) ^ 0xFFu)); break;
        case 0xFD: a = addr_abx(rom, st, &pc); do_adc(st, (uint8_t)(mem_read(ctx, a) ^ 0xFFu)); break;
        case 0xF9: a = addr_aby(rom, st, &pc); do_adc(st, (uint8_t)(mem_read(ctx, a) ^ 0xFFu)); break;
        case 0xE1: a = addr_izx(rom, st, &pc); do_adc(st, (uint8_t)(mem_read(ctx, a) ^ 0xFFu)); break;
        case 0xF1: a = addr_izy(rom, st, &pc); do_adc(st, (uint8_t)(mem_read(ctx, a) ^ 0xFFu)); break;

        /* ---- CMP / CPX / CPY ---- */
        case 0xC9: do_cmp(st, st->a, fetch8(rom, &pc)); break;
        case 0xC5: do_cmp(st, st->a, st->ram[addr_zp(rom, &pc)]); break;
        case 0xD5: do_cmp(st, st->a, st->ram[addr_zpx(rom, st, &pc)]); break;
        case 0xCD: a = addr_abs(rom, &pc); do_cmp(st, st->a, mem_read(ctx, a)); break;
        case 0xDD: a = addr_abx(rom, st, &pc); do_cmp(st, st->a, mem_read(ctx, a)); break;
        case 0xD9: a = addr_aby(rom, st, &pc); do_cmp(st, st->a, mem_read(ctx, a)); break;
        case 0xC1: a = addr_izx(rom, st, &pc); do_cmp(st, st->a, mem_read(ctx, a)); break;
        case 0xD1: a = addr_izy(rom, st, &pc); do_cmp(st, st->a, mem_read(ctx, a)); break;

        case 0xE0: do_cmp(st, st->x, fetch8(rom, &pc)); break;
        case 0xE4: do_cmp(st, st->x, st->ram[addr_zp(rom, &pc)]); break;
        case 0xEC: a = addr_abs(rom, &pc); do_cmp(st, st->x, mem_read(ctx, a)); break;

        case 0xC0: do_cmp(st, st->y, fetch8(rom, &pc)); break;
        case 0xC4: do_cmp(st, st->y, st->ram[addr_zp(rom, &pc)]); break;
        case 0xCC: a = addr_abs(rom, &pc); do_cmp(st, st->y, mem_read(ctx, a)); break;

        /* ---- BIT ---- */
        case 0x24:
            v = st->ram[addr_zp(rom, &pc)];
            st->p = (uint8_t)((st->p & ~(LIFT_FLAG_N | LIFT_FLAG_V | LIFT_FLAG_Z)) |
                              (v & (LIFT_FLAG_N | LIFT_FLAG_V)) |
                              ((st->a & v) == 0 ? LIFT_FLAG_Z : 0u));
            break;
        case 0x2C:
            a = addr_abs(rom, &pc);
            v = mem_read(ctx, a);
            st->p = (uint8_t)((st->p & ~(LIFT_FLAG_N | LIFT_FLAG_V | LIFT_FLAG_Z)) |
                              (v & (LIFT_FLAG_N | LIFT_FLAG_V)) |
                              ((st->a & v) == 0 ? LIFT_FLAG_Z : 0u));
            break;

        /* ---- LDA / LDX / LDY ---- */
        case 0xA9: st->a = fetch8(rom, &pc); set_nz(st, st->a); break;
        case 0xA5: st->a = st->ram[addr_zp(rom, &pc)]; set_nz(st, st->a); break;
        case 0xB5: st->a = st->ram[addr_zpx(rom, st, &pc)]; set_nz(st, st->a); break;
        case 0xAD: a = addr_abs(rom, &pc); st->a = mem_read(ctx, a); set_nz(st, st->a); break;
        case 0xBD: a = addr_abx(rom, st, &pc); st->a = mem_read(ctx, a); set_nz(st, st->a); break;
        case 0xB9: a = addr_aby(rom, st, &pc); st->a = mem_read(ctx, a); set_nz(st, st->a); break;
        case 0xA1: a = addr_izx(rom, st, &pc); st->a = mem_read(ctx, a); set_nz(st, st->a); break;
        case 0xB1: a = addr_izy(rom, st, &pc); st->a = mem_read(ctx, a); set_nz(st, st->a); break;

        case 0xA2: st->x = fetch8(rom, &pc); set_nz(st, st->x); break;
        case 0xA6: st->x = st->ram[addr_zp(rom, &pc)]; set_nz(st, st->x); break;
        case 0xB6: st->x = st->ram[addr_zpy(rom, st, &pc)]; set_nz(st, st->x); break;
        case 0xAE: a = addr_abs(rom, &pc); st->x = mem_read(ctx, a); set_nz(st, st->x); break;
        case 0xBE: a = addr_aby(rom, st, &pc); st->x = mem_read(ctx, a); set_nz(st, st->x); break;

        case 0xA0: st->y = fetch8(rom, &pc); set_nz(st, st->y); break;
        case 0xA4: st->y = st->ram[addr_zp(rom, &pc)]; set_nz(st, st->y); break;
        case 0xB4: st->y = st->ram[addr_zpx(rom, st, &pc)]; set_nz(st, st->y); break;
        case 0xAC: a = addr_abs(rom, &pc); st->y = mem_read(ctx, a); set_nz(st, st->y); break;
        case 0xBC: a = addr_abx(rom, st, &pc); st->y = mem_read(ctx, a); set_nz(st, st->y); break;

        /* ---- STA / STX / STY ---- */
        case 0x85: a = addr_zp(rom, &pc); mem_write(ctx, a, st->a, cur_pc); break;
        case 0x95: a = addr_zpx(rom, st, &pc); mem_write(ctx, a, st->a, cur_pc); break;
        case 0x8D: a = addr_abs(rom, &pc); mem_write(ctx, a, st->a, cur_pc); break;
        case 0x9D: a = addr_abx(rom, st, &pc); mem_write(ctx, a, st->a, cur_pc); break;
        case 0x99: a = addr_aby(rom, st, &pc); mem_write(ctx, a, st->a, cur_pc); break;
        case 0x81: a = addr_izx(rom, st, &pc); mem_write(ctx, a, st->a, cur_pc); break;
        case 0x91: a = addr_izy(rom, st, &pc); mem_write(ctx, a, st->a, cur_pc); break;

        case 0x86: a = addr_zp(rom, &pc); mem_write(ctx, a, st->x, cur_pc); break;
        case 0x96: a = addr_zpy(rom, st, &pc); mem_write(ctx, a, st->x, cur_pc); break;
        case 0x8E: a = addr_abs(rom, &pc); mem_write(ctx, a, st->x, cur_pc); break;

        case 0x84: a = addr_zp(rom, &pc); mem_write(ctx, a, st->y, cur_pc); break;
        case 0x94: a = addr_zpx(rom, st, &pc); mem_write(ctx, a, st->y, cur_pc); break;
        case 0x8C: a = addr_abs(rom, &pc); mem_write(ctx, a, st->y, cur_pc); break;

        /* ---- RMW: ASL / LSR / ROL / ROR / INC / DEC ---- */
        case 0x0A: st->a = do_asl(st, st->a); break;
        case 0x06: a = addr_zp(rom, &pc); v = do_asl(st, st->ram[a]); mem_write(ctx, a, v, cur_pc); break;
        case 0x16: a = addr_zpx(rom, st, &pc); v = do_asl(st, st->ram[a]); mem_write(ctx, a, v, cur_pc); break;
        case 0x0E: a = addr_abs(rom, &pc); v = do_asl(st, mem_read(ctx, a)); mem_write(ctx, a, v, cur_pc); break;
        case 0x1E: a = addr_abx(rom, st, &pc); v = do_asl(st, mem_read(ctx, a)); mem_write(ctx, a, v, cur_pc); break;

        case 0x4A: st->a = do_lsr(st, st->a); break;
        case 0x46: a = addr_zp(rom, &pc); v = do_lsr(st, st->ram[a]); mem_write(ctx, a, v, cur_pc); break;
        case 0x56: a = addr_zpx(rom, st, &pc); v = do_lsr(st, st->ram[a]); mem_write(ctx, a, v, cur_pc); break;
        case 0x4E: a = addr_abs(rom, &pc); v = do_lsr(st, mem_read(ctx, a)); mem_write(ctx, a, v, cur_pc); break;
        case 0x5E: a = addr_abx(rom, st, &pc); v = do_lsr(st, mem_read(ctx, a)); mem_write(ctx, a, v, cur_pc); break;

        case 0x2A: st->a = do_rol(st, st->a); break;
        case 0x26: a = addr_zp(rom, &pc); v = do_rol(st, st->ram[a]); mem_write(ctx, a, v, cur_pc); break;
        case 0x36: a = addr_zpx(rom, st, &pc); v = do_rol(st, st->ram[a]); mem_write(ctx, a, v, cur_pc); break;
        case 0x2E: a = addr_abs(rom, &pc); v = do_rol(st, mem_read(ctx, a)); mem_write(ctx, a, v, cur_pc); break;
        case 0x3E: a = addr_abx(rom, st, &pc); v = do_rol(st, mem_read(ctx, a)); mem_write(ctx, a, v, cur_pc); break;

        case 0x6A: st->a = do_ror(st, st->a); break;
        case 0x66: a = addr_zp(rom, &pc); v = do_ror(st, st->ram[a]); mem_write(ctx, a, v, cur_pc); break;
        case 0x76: a = addr_zpx(rom, st, &pc); v = do_ror(st, st->ram[a]); mem_write(ctx, a, v, cur_pc); break;
        case 0x6E: a = addr_abs(rom, &pc); v = do_ror(st, mem_read(ctx, a)); mem_write(ctx, a, v, cur_pc); break;
        case 0x7E: a = addr_abx(rom, st, &pc); v = do_ror(st, mem_read(ctx, a)); mem_write(ctx, a, v, cur_pc); break;

        case 0xE6: a = addr_zp(rom, &pc); v = (uint8_t)(st->ram[a] + 1u); set_nz(st, v); mem_write(ctx, a, v, cur_pc); break;
        case 0xF6: a = addr_zpx(rom, st, &pc); v = (uint8_t)(st->ram[a] + 1u); set_nz(st, v); mem_write(ctx, a, v, cur_pc); break;
        case 0xEE: a = addr_abs(rom, &pc); v = (uint8_t)(mem_read(ctx, a) + 1u); set_nz(st, v); mem_write(ctx, a, v, cur_pc); break;
        case 0xFE: a = addr_abx(rom, st, &pc); v = (uint8_t)(mem_read(ctx, a) + 1u); set_nz(st, v); mem_write(ctx, a, v, cur_pc); break;

        case 0xC6: a = addr_zp(rom, &pc); v = (uint8_t)(st->ram[a] - 1u); set_nz(st, v); mem_write(ctx, a, v, cur_pc); break;
        case 0xD6: a = addr_zpx(rom, st, &pc); v = (uint8_t)(st->ram[a] - 1u); set_nz(st, v); mem_write(ctx, a, v, cur_pc); break;
        case 0xCE: a = addr_abs(rom, &pc); v = (uint8_t)(mem_read(ctx, a) - 1u); set_nz(st, v); mem_write(ctx, a, v, cur_pc); break;
        case 0xDE: a = addr_abx(rom, st, &pc); v = (uint8_t)(mem_read(ctx, a) - 1u); set_nz(st, v); mem_write(ctx, a, v, cur_pc); break;

        /* ---- Register inc/dec/transfer ---- */
        case 0xE8: st->x = (uint8_t)(st->x + 1u); set_nz(st, st->x); break;
        case 0xC8: st->y = (uint8_t)(st->y + 1u); set_nz(st, st->y); break;
        case 0xCA: st->x = (uint8_t)(st->x - 1u); set_nz(st, st->x); break;
        case 0x88: st->y = (uint8_t)(st->y - 1u); set_nz(st, st->y); break;

        case 0xAA: st->x = st->a; set_nz(st, st->x); break;
        case 0xA8: st->y = st->a; set_nz(st, st->y); break;
        case 0x8A: st->a = st->x; set_nz(st, st->a); break;
        case 0x98: st->a = st->y; set_nz(st, st->a); break;
        case 0xBA: st->x = st->s; set_nz(st, st->x); break;
        case 0x9A:
            st->s = st->x;
            ctx->sp_check_active = 1u;
            check_sp(ctx, cur_pc);
            break;

        /* ---- Flags ---- */
        case 0x18: st->p &= (uint8_t)~LIFT_FLAG_C; break;
        case 0x38: st->p |= LIFT_FLAG_C; break;
        case 0x58: st->p &= (uint8_t)~LIFT_FLAG_I; break;
        case 0x78: st->p |= LIFT_FLAG_I; break;
        case 0xB8: st->p &= (uint8_t)~LIFT_FLAG_V; break;
        case 0xD8: st->p &= (uint8_t)~LIFT_FLAG_D; break;
        case 0xF8: st->p |= LIFT_FLAG_D; break;

        /* ---- Stack ---- */
        case 0x48: push(ctx, st->a, cur_pc); break;
        case 0x08: push(ctx, (uint8_t)(st->p | LIFT_FLAG_U | LIFT_FLAG_B), cur_pc); break;
        case 0x68: st->a = pop(ctx, cur_pc); set_nz(st, st->a); break;
        case 0x28: st->p = (uint8_t)((pop(ctx, cur_pc) | LIFT_FLAG_U) & ~LIFT_FLAG_B); break;

        /* ---- Branches ---- */
        case 0x10: rel = (int8_t)fetch8(rom, &pc); if (!(st->p & LIFT_FLAG_N)) pc = (uint16_t)(pc + (int16_t)rel); break;
        case 0x30: rel = (int8_t)fetch8(rom, &pc); if (st->p & LIFT_FLAG_N) pc = (uint16_t)(pc + (int16_t)rel); break;
        case 0x50: rel = (int8_t)fetch8(rom, &pc); if (!(st->p & LIFT_FLAG_V)) pc = (uint16_t)(pc + (int16_t)rel); break;
        case 0x70: rel = (int8_t)fetch8(rom, &pc); if (st->p & LIFT_FLAG_V) pc = (uint16_t)(pc + (int16_t)rel); break;
        case 0x90: rel = (int8_t)fetch8(rom, &pc); if (!(st->p & LIFT_FLAG_C)) pc = (uint16_t)(pc + (int16_t)rel); break;
        case 0xB0: rel = (int8_t)fetch8(rom, &pc); if (st->p & LIFT_FLAG_C) pc = (uint16_t)(pc + (int16_t)rel); break;
        case 0xD0: rel = (int8_t)fetch8(rom, &pc); if (!(st->p & LIFT_FLAG_Z)) pc = (uint16_t)(pc + (int16_t)rel); break;
        case 0xF0: rel = (int8_t)fetch8(rom, &pc); if (st->p & LIFT_FLAG_Z) pc = (uint16_t)(pc + (int16_t)rel); break;

        /* ---- Jumps / Subroutines / Interrupts ---- */
        case 0x4C: /* JMP abs */
            pc = fetch16(rom, &pc);
            check_jump_target(ctx, pc, cur_pc);
            break;
        case 0x6C: { /* JMP (ind) with NMOS 6502 page-wrap bug */
            uint16_t ptr = fetch16(rom, &pc);
            uint8_t lo = mem_read(ctx, ptr);
            uint16_t ptr_hi = (uint16_t)((ptr & 0xFF00u) | ((ptr + 1u) & 0x00FFu));
            uint8_t hi = mem_read(ctx, ptr_hi);
            pc = (uint16_t)(lo | ((uint16_t)hi << 8));
            check_jump_target(ctx, pc, cur_pc);
            break;
        }
        case 0x20: { /* JSR abs */
            uint16_t target = fetch16(rom, &pc);
            uint16_t ret = (uint16_t)(pc - 1u);
            push(ctx, (uint8_t)(ret >> 8), cur_pc);
            push(ctx, (uint8_t)(ret & 0xFFu), cur_pc);
            pc = target;
            check_jump_target(ctx, pc, cur_pc);
            break;
        }
        case 0x60: { /* RTS */
            uint8_t lo = pop(ctx, cur_pc);
            uint8_t hi = pop(ctx, cur_pc);
            pc = (uint16_t)((uint16_t)(lo | ((uint16_t)hi << 8)) + 1u);
            check_jump_target(ctx, pc, cur_pc);
            break;
        }
        case 0x40: { /* RTI */
            st->p = (uint8_t)((pop(ctx, cur_pc) | LIFT_FLAG_U) & ~LIFT_FLAG_B);
            uint8_t lo = pop(ctx, cur_pc);
            uint8_t hi = pop(ctx, cur_pc);
            pc = (uint16_t)(lo | ((uint16_t)hi << 8));
            check_jump_target(ctx, pc, cur_pc);
            st->pc = pc;
            return 1;
        }
        case 0x00: { /* BRK */
            pc++;
            push(ctx, (uint8_t)(pc >> 8), cur_pc);
            push(ctx, (uint8_t)(pc & 0xFFu), cur_pc);
            push(ctx, (uint8_t)(st->p | LIFT_FLAG_U | LIFT_FLAG_B), cur_pc);
            st->p |= LIFT_FLAG_I;
            uint8_t lo = rom->prg[0x7FFEu];
            uint8_t hi = rom->prg[0x7FFFu];
            pc = (uint16_t)(lo | ((uint16_t)hi << 8));
            check_jump_target(ctx, pc, cur_pc);
            break;
        }
        case 0xEA: /* NOP (official) */
            break;

        default:
            ctx->err = LIFT_ERR_UNOFFICIAL_OPCODE;
            ctx->err_pc = cur_pc;
            ctx->err_opcode = op;
            return 0;
    }

    st->pc = pc;
    return 0;
}

static void fill_info(const ExecCtx *ctx, LiftStepInfo *info) {
    if (!info) return;
    info->instrs = ctx->instr_count;
    info->poll_2002_count = ctx->poll_2002_count;
    info->oracle_reads = ctx->oracle_reads;
    info->joy_reads = ctx->joy_reads;
    info->writes_after_nmi_enable = ctx->writes_after_nmi_enable;
    info->instrs_after_nmi_enable = ctx->instrs_after_nmi_enable;
    info->err_pc = ctx->err_pc;
    info->err_addr = ctx->err_addr;
    info->err_opcode = ctx->err_opcode;
    info->min_sp = ctx->min_sp;
    info->max_sp = ctx->max_sp;
    info->saw_disable_nmi = ctx->saw_disable_nmi;
    info->saw_read_2002 = ctx->saw_read_2002_after_disable;
    info->saw_enable_nmi = ctx->saw_enable_nmi;
    info->prng_state = ctx->prng;
}

LiftError lift_init(const LiftRom *rom, const LiftConfig *cfg, LiftState *state, LiftStepInfo *info) {
    LiftConfig def = lift_default_config();
    if (!cfg) cfg = &def;

    memset(state, 0, sizeof(*state));
    if (cfg->init_ram) {
        memcpy(state->ram, cfg->init_ram, LIFT_RAM_SIZE);
    }
    /* Power-on 2A03 CPU state after 7-cycle reset sequence (https://www.nesdev.org/wiki/CPU_power_up_state). */
    state->a = 0;
    state->x = 0;
    state->y = 0;
    state->s = 0xFDu;
    state->p = LIFT_FLAG_U | LIFT_FLAG_I;
    state->nmi_enabled = 0;
    state->vblank = 0;
    state->strobe = 0;
    state->shift[0] = 0;
    state->shift[1] = 0;
    state->pc = (uint16_t)(rom->prg[0x7FFCu] | ((uint16_t)rom->prg[0x7FFDu] << 8));

    ExecCtx ctx;
    memset(&ctx, 0, sizeof(ctx));
    ctx.rom = rom;
    ctx.cfg = cfg;
    ctx.st = state;
    ctx.is_init = 1;
    ctx.prng = cfg->seed;
    ctx.min_sp = state->s;
    ctx.max_sp = state->s;
    ctx.sp_check_active = 0;

    if (cfg->check_side_conds) {
        check_jump_target(&ctx, state->pc, 0xFFFCu);
        if (ctx.err != LIFT_OK) {
            fill_info(&ctx, info);
            return ctx.err;
        }
    }

    uint32_t *visit = (uint32_t *)calloc(LIFT_PRG_SIZE, sizeof(uint32_t));
    if (!visit) {
        ctx.err = LIFT_ERR_STEP_LIMIT;
        fill_info(&ctx, info);
        return ctx.err;
    }

    uint32_t limit = cfg->max_instrs ? cfg->max_instrs : 500000u;
    while (ctx.instr_count < limit) {
        uint16_t pc = state->pc;
        if (pc < 0x8000u) {
            ctx.err = LIFT_ERR_PC_OUT_OF_ROM;
            ctx.err_pc = pc;
            ctx.err_addr = pc;
            break;
        }
        uint32_t idx = (uint32_t)(pc - 0x8000u);
        uint32_t prev = visit[idx];
        if (state->nmi_enabled && ctx.saw_nmi_enable_ever && prev >= ctx.first_nmi_enable_step) {
            /* Closed a loop while NMI is enabled. Check for $2000 writes inside the loop. */
            if (cfg->check_side_conds && ctx.last_2000_write_step >= prev) {
                ctx.err = LIFT_ERR_IDLE_WRITE_2000;
                ctx.err_pc = pc;
                ctx.err_addr = 0x2000u;
                break;
            }
            state->idle_pc = pc;
            state->idle_s = state->s;
            free(visit);
            fill_info(&ctx, info);
            return LIFT_OK;
        }
        visit[idx] = ctx.instr_count + 1u;

        exec_one(&ctx);
        ctx.instr_count++;
        if (ctx.err != LIFT_OK) {
            break;
        }
    }

    free(visit);
    if (ctx.err == LIFT_OK) {
        ctx.err = LIFT_ERR_STEP_LIMIT;
        ctx.err_pc = state->pc;
    }
    fill_info(&ctx, info);
    return ctx.err;
}

LiftError lift_step(const LiftRom *rom, const LiftConfig *cfg, LiftState *state,
                    uint8_t pad1, uint8_t pad2, LiftStepInfo *info) {
    LiftConfig def = lift_default_config();
    if (!cfg) cfg = &def;

    ExecCtx ctx;
    memset(&ctx, 0, sizeof(ctx));
    ctx.rom = rom;
    ctx.cfg = cfg;
    ctx.st = state;
    ctx.pads[0] = pad1;
    ctx.pads[1] = pad2;
    ctx.is_init = 0;
    ctx.prng = cfg->seed;
    ctx.min_sp = state->s;
    ctx.max_sp = state->s;
    ctx.sp_check_active = 1;

    if (!state->nmi_enabled) {
        ctx.err = LIFT_ERR_NMI_NOT_ENABLED;
        ctx.err_pc = state->pc;
        fill_info(&ctx, info);
        return ctx.err;
    }

    uint16_t expected_ret_pc = state->idle_pc;
    uint8_t expected_ret_s = state->s;

    /* Tick: vertical blank begins, setting the flag. */
    state->vblank = 1u;

    /* NMI entry: push PC and P (U=1, B=0), set I=1, jump through $FFFA/$FFFB. */
    push(&ctx, (uint8_t)(state->pc >> 8), state->pc);
    push(&ctx, (uint8_t)(state->pc & 0xFFu), state->pc);
    push(&ctx, (uint8_t)((state->p & ~LIFT_FLAG_B) | LIFT_FLAG_U), state->pc);
    state->p |= LIFT_FLAG_I;
    uint16_t nmi_vec = (uint16_t)(rom->prg[0x7FFAu] | ((uint16_t)rom->prg[0x7FFBu] << 8));
    check_jump_target(&ctx, nmi_vec, 0xFFFAu);
    state->pc = nmi_vec;

    if (ctx.err != LIFT_OK) {
        fill_info(&ctx, info);
        return ctx.err;
    }

    uint32_t limit = cfg->max_instrs ? cfg->max_instrs : 500000u;
    while (ctx.instr_count < limit) {
        int is_rti = exec_one(&ctx);
        ctx.instr_count++;
        if (ctx.err != LIFT_OK) {
            fill_info(&ctx, info);
            return ctx.err;
        }
        if (is_rti) {
            if (cfg->check_side_conds) {
                if (state->pc != expected_ret_pc || state->s != expected_ret_s) {
                    ctx.err = LIFT_ERR_RTI_BAD_RETURN;
                    ctx.err_pc = state->pc;
                    ctx.err_addr = expected_ret_pc;
                    fill_info(&ctx, info);
                    return ctx.err;
                }
                if (!state->nmi_enabled) {
                    ctx.err = LIFT_ERR_NMI_DISABLED_AT_RTI;
                    ctx.err_pc = state->pc;
                    fill_info(&ctx, info);
                    return ctx.err;
                }
                if (!ctx.saw_disable_nmi || !ctx.saw_read_2002_after_disable || !ctx.saw_enable_nmi) {
                    ctx.err = LIFT_ERR_NO_2002_READ;
                    ctx.err_pc = state->pc;
                    fill_info(&ctx, info);
                    return ctx.err;
                }
            }
            fill_info(&ctx, info);
            return LIFT_OK;
        }
    }

    ctx.err = LIFT_ERR_STEP_LIMIT;
    ctx.err_pc = state->pc;
    fill_info(&ctx, info);
    return ctx.err;
}

static const uint8_t NZ_TBL[256] = {
    0x02,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,
    0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,
    0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,
    0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,
    0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,
    0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,
    0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,
    0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,
    0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,
    0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,
    0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,
    0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,
    0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,
    0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,
    0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,
    0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80,0x80
};

static __attribute__((noinline)) uint8_t fast_mmio_read(
    const LiftRom *rom, LiftState *st, uint16_t addr,
    uint8_t pad1, uint8_t pad2, uint32_t *poll_cnt,
    uint8_t saw_dis, uint8_t *saw_2002)
{
    if (addr < 0x4000u) {
        uint8_t reg = (uint8_t)(addr & 7u);
        if (reg == 2u) {
            uint32_t n = (*poll_cnt)++;
            uint8_t vbl = st->vblank ? 0x80u : 0x00u;
            st->vblank = 0u;
            st->ppu_w = 0u;
            if (saw_dis && !st->nmi_enabled) *saw_2002 = 1u;
            return (uint8_t)(vbl | ((n & 1u) ? 0x7Fu : 0x00u));
        }
        if (reg == 7u) {
            uint8_t ret = st->ppu_buf;
            uint16_t v = st->ppu_v & 0x3FFFu;
            st->ppu_buf = (v < LIFT_CHR_SIZE && rom->chr_banks >= 1) ? rom->chr[v] : 0u;
            st->ppu_v = (uint16_t)((st->ppu_v + (st->vram_inc32 ? 32u : 1u)) & 0x3FFFu);
            return ret;
        }
        return 0u;
    }
    if (addr == 0x4016u || addr == 0x4017u) {
        int port = (int)(addr - 0x4016u);
        if (st->strobe) {
            st->shift[0] = pad1;
            st->shift[1] = pad2;
        }
        uint8_t bit = st->shift[port] & 1u;
        if (!st->strobe) {
            st->shift[port] = (uint8_t)((st->shift[port] >> 1) | 0x80u);
        }
        return bit;
    }
    return 0u;
}

static __attribute__((noinline)) LiftError fast_mmio_write(
    LiftState *st, uint16_t addr, uint8_t val,
    uint8_t pad1, uint8_t pad2,
    uint8_t *saw_dis, uint8_t *saw_2002, uint8_t *saw_en)
{
    if (*saw_en) return LIFT_ERR_EARLY_NMI_ENABLE;
    if (addr < 0x4000u) {
        uint8_t reg = (uint8_t)(addr & 7u);
        if (reg == 0u) {
            uint8_t en = (val & 0x80u) ? 1u : 0u;
            st->vram_inc32 = (val & 0x04u) ? 1u : 0u;
            if (!en) {
                *saw_dis = 1u;
                *saw_2002 = 0u;
            } else {
                if (!*saw_dis || !*saw_2002) return LIFT_ERR_NO_2002_READ;
                *saw_en = 1u;
            }
            st->nmi_enabled = en;
        } else if (reg == 5u) {
            st->ppu_w ^= 1u;
        } else if (reg == 6u) {
            if (!st->ppu_w) {
                st->ppu_t = (uint16_t)((st->ppu_t & 0x00FFu) | (((uint16_t)val & 0x3Fu) << 8));
                st->ppu_w = 1u;
            } else {
                st->ppu_t = (uint16_t)((st->ppu_t & 0xFF00u) | val);
                st->ppu_v = st->ppu_t;
                st->ppu_w = 0u;
            }
        } else if (reg == 7u) {
            st->ppu_v = (uint16_t)((st->ppu_v + (st->vram_inc32 ? 32u : 1u)) & 0x3FFFu);
        }
        return LIFT_OK;
    }
    if (addr == 0x4016u) {
        uint8_t s = val & 1u;
        if (s || st->strobe) {
            st->shift[0] = pad1;
            st->shift[1] = pad2;
        }
        st->strobe = s;
    }
    return LIFT_OK;
}

/*
 * Fast register-local execution loop for benchmarking, BFS, and button sweeps.
 * Uses ALT1 oracle + CHR-ROM $2007 reads, enforcing all L side conditions.
 */
LiftError lift_step_fast(const LiftRom *rom, LiftState *state, uint8_t pad1, uint8_t pad2) {
    if (!state->nmi_enabled) return LIFT_ERR_NMI_NOT_ENABLED;

    uint8_t * restrict ram = state->ram;
    const uint8_t * restrict prg = rom->prg;
    uint16_t expected_ret_pc = state->idle_pc;
    uint8_t expected_ret_s = state->s;

    uint8_t A = state->a;
    uint8_t X = state->x;
    uint8_t Y = state->y;
    uint8_t S = state->s;
    uint8_t P = state->p;
    uint16_t pc = state->pc;

    state->vblank = 1u;
    if (S < 3u) return LIFT_ERR_SP_WRAP;
    ram[0x0100u | S] = (uint8_t)(pc >> 8); S--;
    ram[0x0100u | S] = (uint8_t)(pc & 0xFFu); S--;
    ram[0x0100u | S] = (uint8_t)((P & ~LIFT_FLAG_B) | LIFT_FLAG_U); S--;
    P |= LIFT_FLAG_I;
    pc = (uint16_t)(prg[0x7FFAu] | ((uint16_t)prg[0x7FFBu] << 8));
    if (pc < 0x8000u) return (pc < 0x2000u) ? LIFT_ERR_JUMP_RAM : LIFT_ERR_PC_OUT_OF_ROM;

    uint32_t poll_cnt = 0;
    uint8_t saw_dis = 0, saw_2002 = 0, saw_en = 0;
    uint32_t limit = 500000u;

    #define F_NZ(v) do { P = (uint8_t)((P & ~(LIFT_FLAG_N | LIFT_FLAG_Z)) | NZ_TBL[(uint8_t)(v)]); } while (0)
    #define F_FETCH8() (prg[(pc++) & 0x7FFFu])
    #define F_FETCH16(dst) do { uint8_t _lo = prg[(pc++) & 0x7FFFu]; uint8_t _hi = prg[(pc++) & 0x7FFFu]; dst = (uint16_t)(_lo | ((uint16_t)_hi << 8)); } while (0)
    #define F_READ(addr, dst) do { \
        uint16_t _a = (addr); \
        if (_a < 0x2000u) dst = ram[_a & 0x07FFu]; \
        else if (_a >= 0x8000u) dst = prg[_a & 0x7FFFu]; \
        else dst = fast_mmio_read(rom, state, _a, pad1, pad2, &poll_cnt, saw_dis, &saw_2002); \
    } while (0)
    #define F_WRITE(addr, val) do { \
        uint16_t _a = (addr); uint8_t _v = (val); \
        if (_a < 0x2000u) { \
            if (__builtin_expect(saw_en, 0)) return LIFT_ERR_EARLY_NMI_ENABLE; \
            ram[_a & 0x07FFu] = _v; \
        } else { \
            LiftError _e = fast_mmio_write(state, _a, _v, pad1, pad2, &saw_dis, &saw_2002, &saw_en); \
            if (__builtin_expect(_e != LIFT_OK, 0)) return _e; \
        } \
    } while (0)
    #define F_ADC(val) do { \
        uint8_t _v = (val); \
        uint16_t _sum = (uint16_t)A + (uint16_t)_v + (P & LIFT_FLAG_C); \
        uint8_t _r = (uint8_t)_sum; \
        uint8_t _ov = (~(A ^ _v) & (A ^ _r) & 0x80u) ? LIFT_FLAG_V : 0u; \
        A = _r; \
        P = (uint8_t)((P & ~(LIFT_FLAG_C | LIFT_FLAG_V | LIFT_FLAG_N | LIFT_FLAG_Z)) | (_sum >> 8) | _ov | NZ_TBL[_r]); \
    } while (0)
    #define F_CMP(reg, val) do { \
        uint8_t _v = (val); \
        uint8_t _r = (uint8_t)((reg) - _v); \
        P = (uint8_t)((P & ~(LIFT_FLAG_C | LIFT_FLAG_N | LIFT_FLAG_Z)) | ((reg) >= _v ? LIFT_FLAG_C : 0u) | NZ_TBL[_r]); \
    } while (0)
    #define F_ZP() (F_FETCH8())
    #define F_ZPX() ((uint8_t)(F_FETCH8() + X))
    #define F_ZPY() ((uint8_t)(F_FETCH8() + Y))
    #define F_ABX(dst) do { F_FETCH16(dst); dst = (uint16_t)(dst + X); } while (0)
    #define F_ABY(dst) do { F_FETCH16(dst); dst = (uint16_t)(dst + Y); } while (0)
    #define F_IZX(dst) do { uint8_t _p = (uint8_t)(F_FETCH8() + X); dst = (uint16_t)(ram[_p] | ((uint16_t)ram[(uint8_t)(_p + 1u)] << 8)); } while (0)
    #define F_IZY(dst) do { uint8_t _p = F_FETCH8(); dst = (uint16_t)((uint16_t)(ram[_p] | ((uint16_t)ram[(uint8_t)(_p + 1u)] << 8)) + Y); } while (0)

    while (limit--) {
        if (__builtin_expect(pc < 0x8000u, 0)) return LIFT_ERR_PC_OUT_OF_ROM;
        uint8_t op = prg[(pc++) & 0x7FFFu];
        uint16_t a;
        uint8_t v;

        switch (op) {
            /* ORA */
            case 0x09: A |= F_FETCH8(); F_NZ(A); break;
            case 0x05: A |= ram[F_ZP()]; F_NZ(A); break;
            case 0x15: A |= ram[F_ZPX()]; F_NZ(A); break;
            case 0x0D: F_FETCH16(a); F_READ(a, v); A |= v; F_NZ(A); break;
            case 0x1D: F_ABX(a); F_READ(a, v); A |= v; F_NZ(A); break;
            case 0x19: F_ABY(a); F_READ(a, v); A |= v; F_NZ(A); break;
            case 0x01: F_IZX(a); F_READ(a, v); A |= v; F_NZ(A); break;
            case 0x11: F_IZY(a); F_READ(a, v); A |= v; F_NZ(A); break;

            /* AND */
            case 0x29: A &= F_FETCH8(); F_NZ(A); break;
            case 0x25: A &= ram[F_ZP()]; F_NZ(A); break;
            case 0x35: A &= ram[F_ZPX()]; F_NZ(A); break;
            case 0x2D: F_FETCH16(a); F_READ(a, v); A &= v; F_NZ(A); break;
            case 0x3D: F_ABX(a); F_READ(a, v); A &= v; F_NZ(A); break;
            case 0x39: F_ABY(a); F_READ(a, v); A &= v; F_NZ(A); break;
            case 0x21: F_IZX(a); F_READ(a, v); A &= v; F_NZ(A); break;
            case 0x31: F_IZY(a); F_READ(a, v); A &= v; F_NZ(A); break;

            /* EOR */
            case 0x49: A ^= F_FETCH8(); F_NZ(A); break;
            case 0x45: A ^= ram[F_ZP()]; F_NZ(A); break;
            case 0x55: A ^= ram[F_ZPX()]; F_NZ(A); break;
            case 0x4D: F_FETCH16(a); F_READ(a, v); A ^= v; F_NZ(A); break;
            case 0x5D: F_ABX(a); F_READ(a, v); A ^= v; F_NZ(A); break;
            case 0x59: F_ABY(a); F_READ(a, v); A ^= v; F_NZ(A); break;
            case 0x41: F_IZX(a); F_READ(a, v); A ^= v; F_NZ(A); break;
            case 0x51: F_IZY(a); F_READ(a, v); A ^= v; F_NZ(A); break;

            /* ADC */
            case 0x69: F_ADC(F_FETCH8()); break;
            case 0x65: F_ADC(ram[F_ZP()]); break;
            case 0x75: F_ADC(ram[F_ZPX()]); break;
            case 0x6D: F_FETCH16(a); F_READ(a, v); F_ADC(v); break;
            case 0x7D: F_ABX(a); F_READ(a, v); F_ADC(v); break;
            case 0x79: F_ABY(a); F_READ(a, v); F_ADC(v); break;
            case 0x61: F_IZX(a); F_READ(a, v); F_ADC(v); break;
            case 0x71: F_IZY(a); F_READ(a, v); F_ADC(v); break;

            /* SBC */
            case 0xE9: F_ADC((uint8_t)(F_FETCH8() ^ 0xFFu)); break;
            case 0xE5: F_ADC((uint8_t)(ram[F_ZP()] ^ 0xFFu)); break;
            case 0xF5: F_ADC((uint8_t)(ram[F_ZPX()] ^ 0xFFu)); break;
            case 0xED: F_FETCH16(a); F_READ(a, v); F_ADC((uint8_t)(v ^ 0xFFu)); break;
            case 0xFD: F_ABX(a); F_READ(a, v); F_ADC((uint8_t)(v ^ 0xFFu)); break;
            case 0xF9: F_ABY(a); F_READ(a, v); F_ADC((uint8_t)(v ^ 0xFFu)); break;
            case 0xE1: F_IZX(a); F_READ(a, v); F_ADC((uint8_t)(v ^ 0xFFu)); break;
            case 0xF1: F_IZY(a); F_READ(a, v); F_ADC((uint8_t)(v ^ 0xFFu)); break;

            /* CMP / CPX / CPY */
            case 0xC9: F_CMP(A, F_FETCH8()); break;
            case 0xC5: F_CMP(A, ram[F_ZP()]); break;
            case 0xD5: F_CMP(A, ram[F_ZPX()]); break;
            case 0xCD: F_FETCH16(a); F_READ(a, v); F_CMP(A, v); break;
            case 0xDD: F_ABX(a); F_READ(a, v); F_CMP(A, v); break;
            case 0xD9: F_ABY(a); F_READ(a, v); F_CMP(A, v); break;
            case 0xC1: F_IZX(a); F_READ(a, v); F_CMP(A, v); break;
            case 0xD1: F_IZY(a); F_READ(a, v); F_CMP(A, v); break;

            case 0xE0: F_CMP(X, F_FETCH8()); break;
            case 0xE4: F_CMP(X, ram[F_ZP()]); break;
            case 0xEC: F_FETCH16(a); F_READ(a, v); F_CMP(X, v); break;

            case 0xC0: F_CMP(Y, F_FETCH8()); break;
            case 0xC4: F_CMP(Y, ram[F_ZP()]); break;
            case 0xCC: F_FETCH16(a); F_READ(a, v); F_CMP(Y, v); break;

            /* BIT */
            case 0x24:
                v = ram[F_ZP()];
                P = (uint8_t)((P & ~(LIFT_FLAG_N | LIFT_FLAG_V | LIFT_FLAG_Z)) | (v & 0xC0u) | ((A & v) == 0 ? LIFT_FLAG_Z : 0u));
                break;
            case 0x2C:
                F_FETCH16(a); F_READ(a, v);
                P = (uint8_t)((P & ~(LIFT_FLAG_N | LIFT_FLAG_V | LIFT_FLAG_Z)) | (v & 0xC0u) | ((A & v) == 0 ? LIFT_FLAG_Z : 0u));
                break;

            /* LDA / LDX / LDY */
            case 0xA9: A = F_FETCH8(); F_NZ(A); break;
            case 0xA5: A = ram[F_ZP()]; F_NZ(A); break;
            case 0xB5: A = ram[F_ZPX()]; F_NZ(A); break;
            case 0xAD: F_FETCH16(a); F_READ(a, A); F_NZ(A); break;
            case 0xBD: F_ABX(a); F_READ(a, A); F_NZ(A); break;
            case 0xB9: F_ABY(a); F_READ(a, A); F_NZ(A); break;
            case 0xA1: F_IZX(a); F_READ(a, A); F_NZ(A); break;
            case 0xB1: F_IZY(a); F_READ(a, A); F_NZ(A); break;

            case 0xA2: X = F_FETCH8(); F_NZ(X); break;
            case 0xA6: X = ram[F_ZP()]; F_NZ(X); break;
            case 0xB6: X = ram[F_ZPY()]; F_NZ(X); break;
            case 0xAE: F_FETCH16(a); F_READ(a, X); F_NZ(X); break;
            case 0xBE: F_ABY(a); F_READ(a, X); F_NZ(X); break;

            case 0xA0: Y = F_FETCH8(); F_NZ(Y); break;
            case 0xA4: Y = ram[F_ZP()]; F_NZ(Y); break;
            case 0xB4: Y = ram[F_ZPX()]; F_NZ(Y); break;
            case 0xAC: F_FETCH16(a); F_READ(a, Y); F_NZ(Y); break;
            case 0xBC: F_ABX(a); F_READ(a, Y); F_NZ(Y); break;

            /* STA / STX / STY */
            case 0x85: if (__builtin_expect(saw_en, 0)) return LIFT_ERR_EARLY_NMI_ENABLE; ram[F_ZP()] = A; break;
            case 0x95: if (__builtin_expect(saw_en, 0)) return LIFT_ERR_EARLY_NMI_ENABLE; ram[F_ZPX()] = A; break;
            case 0x8D: F_FETCH16(a); F_WRITE(a, A); break;
            case 0x9D: F_ABX(a); F_WRITE(a, A); break;
            case 0x99: F_ABY(a); F_WRITE(a, A); break;
            case 0x81: F_IZX(a); F_WRITE(a, A); break;
            case 0x91: F_IZY(a); F_WRITE(a, A); break;

            case 0x86: if (__builtin_expect(saw_en, 0)) return LIFT_ERR_EARLY_NMI_ENABLE; ram[F_ZP()] = X; break;
            case 0x96: if (__builtin_expect(saw_en, 0)) return LIFT_ERR_EARLY_NMI_ENABLE; ram[F_ZPY()] = X; break;
            case 0x8E: F_FETCH16(a); F_WRITE(a, X); break;

            case 0x84: if (__builtin_expect(saw_en, 0)) return LIFT_ERR_EARLY_NMI_ENABLE; ram[F_ZP()] = Y; break;
            case 0x94: if (__builtin_expect(saw_en, 0)) return LIFT_ERR_EARLY_NMI_ENABLE; ram[F_ZPX()] = Y; break;
            case 0x8C: F_FETCH16(a); F_WRITE(a, Y); break;

            /* RMW */
            case 0x0A: P = (uint8_t)((P & ~(LIFT_FLAG_C|LIFT_FLAG_N|LIFT_FLAG_Z)) | (A >> 7) | NZ_TBL[(uint8_t)(A << 1)]); A = (uint8_t)(A << 1); break;
            case 0x06: a = F_ZP(); v = ram[a]; P = (uint8_t)((P & ~(LIFT_FLAG_C|LIFT_FLAG_N|LIFT_FLAG_Z)) | (v >> 7) | NZ_TBL[(uint8_t)(v << 1)]); F_WRITE(a, (uint8_t)(v << 1)); break;
            case 0x16: a = F_ZPX(); v = ram[a]; P = (uint8_t)((P & ~(LIFT_FLAG_C|LIFT_FLAG_N|LIFT_FLAG_Z)) | (v >> 7) | NZ_TBL[(uint8_t)(v << 1)]); F_WRITE(a, (uint8_t)(v << 1)); break;
            case 0x0E: F_FETCH16(a); F_READ(a, v); P = (uint8_t)((P & ~(LIFT_FLAG_C|LIFT_FLAG_N|LIFT_FLAG_Z)) | (v >> 7) | NZ_TBL[(uint8_t)(v << 1)]); F_WRITE(a, (uint8_t)(v << 1)); break;
            case 0x1E: F_ABX(a); F_READ(a, v); P = (uint8_t)((P & ~(LIFT_FLAG_C|LIFT_FLAG_N|LIFT_FLAG_Z)) | (v >> 7) | NZ_TBL[(uint8_t)(v << 1)]); F_WRITE(a, (uint8_t)(v << 1)); break;

            case 0x4A: P = (uint8_t)((P & ~(LIFT_FLAG_C|LIFT_FLAG_N|LIFT_FLAG_Z)) | (A & 1u) | NZ_TBL[A >> 1]); A >>= 1; break;
            case 0x46: a = F_ZP(); v = ram[a]; P = (uint8_t)((P & ~(LIFT_FLAG_C|LIFT_FLAG_N|LIFT_FLAG_Z)) | (v & 1u) | NZ_TBL[v >> 1]); F_WRITE(a, (uint8_t)(v >> 1)); break;
            case 0x56: a = F_ZPX(); v = ram[a]; P = (uint8_t)((P & ~(LIFT_FLAG_C|LIFT_FLAG_N|LIFT_FLAG_Z)) | (v & 1u) | NZ_TBL[v >> 1]); F_WRITE(a, (uint8_t)(v >> 1)); break;
            case 0x4E: F_FETCH16(a); F_READ(a, v); P = (uint8_t)((P & ~(LIFT_FLAG_C|LIFT_FLAG_N|LIFT_FLAG_Z)) | (v & 1u) | NZ_TBL[v >> 1]); F_WRITE(a, (uint8_t)(v >> 1)); break;
            case 0x5E: F_ABX(a); F_READ(a, v); P = (uint8_t)((P & ~(LIFT_FLAG_C|LIFT_FLAG_N|LIFT_FLAG_Z)) | (v & 1u) | NZ_TBL[v >> 1]); F_WRITE(a, (uint8_t)(v >> 1)); break;

            case 0x2A: { uint8_t r = (uint8_t)((A << 1) | (P & 1u)); P = (uint8_t)((P & ~(LIFT_FLAG_C|LIFT_FLAG_N|LIFT_FLAG_Z)) | (A >> 7) | NZ_TBL[r]); A = r; break; }
            case 0x26: { a = F_ZP(); v = ram[a]; uint8_t r = (uint8_t)((v << 1) | (P & 1u)); P = (uint8_t)((P & ~(LIFT_FLAG_C|LIFT_FLAG_N|LIFT_FLAG_Z)) | (v >> 7) | NZ_TBL[r]); F_WRITE(a, r); break; }
            case 0x36: { a = F_ZPX(); v = ram[a]; uint8_t r = (uint8_t)((v << 1) | (P & 1u)); P = (uint8_t)((P & ~(LIFT_FLAG_C|LIFT_FLAG_N|LIFT_FLAG_Z)) | (v >> 7) | NZ_TBL[r]); F_WRITE(a, r); break; }
            case 0x2E: { F_FETCH16(a); F_READ(a, v); uint8_t r = (uint8_t)((v << 1) | (P & 1u)); P = (uint8_t)((P & ~(LIFT_FLAG_C|LIFT_FLAG_N|LIFT_FLAG_Z)) | (v >> 7) | NZ_TBL[r]); F_WRITE(a, r); break; }
            case 0x3E: { F_ABX(a); F_READ(a, v); uint8_t r = (uint8_t)((v << 1) | (P & 1u)); P = (uint8_t)((P & ~(LIFT_FLAG_C|LIFT_FLAG_N|LIFT_FLAG_Z)) | (v >> 7) | NZ_TBL[r]); F_WRITE(a, r); break; }

            case 0x6A: { uint8_t r = (uint8_t)((A >> 1) | ((P & 1u) << 7)); P = (uint8_t)((P & ~(LIFT_FLAG_C|LIFT_FLAG_N|LIFT_FLAG_Z)) | (A & 1u) | NZ_TBL[r]); A = r; break; }
            case 0x66: { a = F_ZP(); v = ram[a]; uint8_t r = (uint8_t)((v >> 1) | ((P & 1u) << 7)); P = (uint8_t)((P & ~(LIFT_FLAG_C|LIFT_FLAG_N|LIFT_FLAG_Z)) | (v & 1u) | NZ_TBL[r]); F_WRITE(a, r); break; }
            case 0x76: { a = F_ZPX(); v = ram[a]; uint8_t r = (uint8_t)((v >> 1) | ((P & 1u) << 7)); P = (uint8_t)((P & ~(LIFT_FLAG_C|LIFT_FLAG_N|LIFT_FLAG_Z)) | (v & 1u) | NZ_TBL[r]); F_WRITE(a, r); break; }
            case 0x6E: { F_FETCH16(a); F_READ(a, v); uint8_t r = (uint8_t)((v >> 1) | ((P & 1u) << 7)); P = (uint8_t)((P & ~(LIFT_FLAG_C|LIFT_FLAG_N|LIFT_FLAG_Z)) | (v & 1u) | NZ_TBL[r]); F_WRITE(a, r); break; }
            case 0x7E: { F_ABX(a); F_READ(a, v); uint8_t r = (uint8_t)((v >> 1) | ((P & 1u) << 7)); P = (uint8_t)((P & ~(LIFT_FLAG_C|LIFT_FLAG_N|LIFT_FLAG_Z)) | (v & 1u) | NZ_TBL[r]); F_WRITE(a, r); break; }

            case 0xE6: a = F_ZP(); v = (uint8_t)(ram[a] + 1u); F_NZ(v); F_WRITE(a, v); break;
            case 0xF6: a = F_ZPX(); v = (uint8_t)(ram[a] + 1u); F_NZ(v); F_WRITE(a, v); break;
            case 0xEE: F_FETCH16(a); F_READ(a, v); v++; F_NZ(v); F_WRITE(a, v); break;
            case 0xFE: F_ABX(a); F_READ(a, v); v++; F_NZ(v); F_WRITE(a, v); break;

            case 0xC6: a = F_ZP(); v = (uint8_t)(ram[a] - 1u); F_NZ(v); F_WRITE(a, v); break;
            case 0xD6: a = F_ZPX(); v = (uint8_t)(ram[a] - 1u); F_NZ(v); F_WRITE(a, v); break;
            case 0xCE: F_FETCH16(a); F_READ(a, v); v--; F_NZ(v); F_WRITE(a, v); break;
            case 0xDE: F_ABX(a); F_READ(a, v); v--; F_NZ(v); F_WRITE(a, v); break;

            /* Regs & flags */
            case 0xE8: X++; F_NZ(X); break;
            case 0xC8: Y++; F_NZ(Y); break;
            case 0xCA: X--; F_NZ(X); break;
            case 0x88: Y--; F_NZ(Y); break;
            case 0xAA: X = A; F_NZ(X); break;
            case 0xA8: Y = A; F_NZ(Y); break;
            case 0x8A: A = X; F_NZ(A); break;
            case 0x98: A = Y; F_NZ(A); break;
            case 0xBA: X = S; F_NZ(X); break;
            case 0x9A: S = X; break;

            case 0x18: P &= (uint8_t)~LIFT_FLAG_C; break;
            case 0x38: P |= LIFT_FLAG_C; break;
            case 0x58: P &= (uint8_t)~LIFT_FLAG_I; break;
            case 0x78: P |= LIFT_FLAG_I; break;
            case 0xB8: P &= (uint8_t)~LIFT_FLAG_V; break;
            case 0xD8: P &= (uint8_t)~LIFT_FLAG_D; break;
            case 0xF8: P |= LIFT_FLAG_D; break;

            /* Stack */
            case 0x48: if (__builtin_expect(S == 0, 0)) return LIFT_ERR_SP_WRAP; ram[0x0100u | S] = A; S--; break;
            case 0x08: if (__builtin_expect(S == 0, 0)) return LIFT_ERR_SP_WRAP; ram[0x0100u | S] = (uint8_t)(P | 0x30u); S--; break;
            case 0x68: if (__builtin_expect(S == 0xFFu, 0)) return LIFT_ERR_SP_WRAP; S++; A = ram[0x0100u | S]; F_NZ(A); break;
            case 0x28: if (__builtin_expect(S == 0xFFu, 0)) return LIFT_ERR_SP_WRAP; S++; P = (uint8_t)((ram[0x0100u | S] | LIFT_FLAG_U) & ~LIFT_FLAG_B); break;

            /* Branches */
            case 0x10: { int8_t r = (int8_t)F_FETCH8(); if (!(P & LIFT_FLAG_N)) pc = (uint16_t)(pc + (int16_t)r); break; }
            case 0x30: { int8_t r = (int8_t)F_FETCH8(); if ( (P & LIFT_FLAG_N)) pc = (uint16_t)(pc + (int16_t)r); break; }
            case 0x50: { int8_t r = (int8_t)F_FETCH8(); if (!(P & LIFT_FLAG_V)) pc = (uint16_t)(pc + (int16_t)r); break; }
            case 0x70: { int8_t r = (int8_t)F_FETCH8(); if ( (P & LIFT_FLAG_V)) pc = (uint16_t)(pc + (int16_t)r); break; }
            case 0x90: { int8_t r = (int8_t)F_FETCH8(); if (!(P & LIFT_FLAG_C)) pc = (uint16_t)(pc + (int16_t)r); break; }
            case 0xB0: { int8_t r = (int8_t)F_FETCH8(); if ( (P & LIFT_FLAG_C)) pc = (uint16_t)(pc + (int16_t)r); break; }
            case 0xD0: { int8_t r = (int8_t)F_FETCH8(); if (!(P & LIFT_FLAG_Z)) pc = (uint16_t)(pc + (int16_t)r); break; }
            case 0xF0: { int8_t r = (int8_t)F_FETCH8(); if ( (P & LIFT_FLAG_Z)) pc = (uint16_t)(pc + (int16_t)r); break; }

            /* Control flow */
            case 0x4C:
                F_FETCH16(pc);
                if (__builtin_expect(pc < 0x8000u, 0)) return (pc < 0x2000u) ? LIFT_ERR_JUMP_RAM : LIFT_ERR_PC_OUT_OF_ROM;
                break;
            case 0x6C: {
                uint16_t ptr; F_FETCH16(ptr);
                uint8_t lo, hi;
                F_READ(ptr, lo);
                F_READ((uint16_t)((ptr & 0xFF00u) | ((ptr + 1u) & 0x00FFu)), hi);
                pc = (uint16_t)(lo | ((uint16_t)hi << 8));
                if (__builtin_expect(pc < 0x8000u, 0)) return (pc < 0x2000u) ? LIFT_ERR_JUMP_RAM : LIFT_ERR_PC_OUT_OF_ROM;
                break;
            }
            case 0x20: {
                uint16_t targ; F_FETCH16(targ);
                uint16_t ret = (uint16_t)(pc - 1u);
                if (__builtin_expect(S < 2u, 0)) return LIFT_ERR_SP_WRAP;
                ram[0x0100u | S] = (uint8_t)(ret >> 8); S--;
                ram[0x0100u | S] = (uint8_t)(ret & 0xFFu); S--;
                pc = targ;
                if (__builtin_expect(pc < 0x8000u, 0)) return (pc < 0x2000u) ? LIFT_ERR_JUMP_RAM : LIFT_ERR_PC_OUT_OF_ROM;
                break;
            }
            case 0x60: {
                if (__builtin_expect(S >= 0xFEu, 0)) return LIFT_ERR_SP_WRAP;
                S++; uint8_t lo = ram[0x0100u | S];
                S++; uint8_t hi = ram[0x0100u | S];
                pc = (uint16_t)((uint16_t)(lo | ((uint16_t)hi << 8)) + 1u);
                if (__builtin_expect(pc < 0x8000u, 0)) return (pc < 0x2000u) ? LIFT_ERR_JUMP_RAM : LIFT_ERR_PC_OUT_OF_ROM;
                break;
            }
            case 0x40: {
                if (__builtin_expect(S >= 0xFDu, 0)) return LIFT_ERR_SP_WRAP;
                S++; P = (uint8_t)((ram[0x0100u | S] | LIFT_FLAG_U) & ~LIFT_FLAG_B);
                S++; uint8_t lo = ram[0x0100u | S];
                S++; uint8_t hi = ram[0x0100u | S];
                pc = (uint16_t)(lo | ((uint16_t)hi << 8));
                state->a = A; state->x = X; state->y = Y; state->s = S; state->p = P; state->pc = pc;
                if (pc < 0x8000u) return (pc < 0x2000u) ? LIFT_ERR_JUMP_RAM : LIFT_ERR_PC_OUT_OF_ROM;
                if (pc != expected_ret_pc || S != expected_ret_s) return LIFT_ERR_RTI_BAD_RETURN;
                if (!state->nmi_enabled) return LIFT_ERR_NMI_DISABLED_AT_RTI;
                if (!saw_dis || !saw_2002 || !saw_en) return LIFT_ERR_NO_2002_READ;
                return LIFT_OK;
            }
            case 0x00: {
                pc++;
                if (__builtin_expect(S < 3u, 0)) return LIFT_ERR_SP_WRAP;
                ram[0x0100u | S] = (uint8_t)(pc >> 8); S--;
                ram[0x0100u | S] = (uint8_t)(pc & 0xFFu); S--;
                ram[0x0100u | S] = (uint8_t)(P | 0x30u); S--;
                P |= LIFT_FLAG_I;
                pc = (uint16_t)(prg[0x7FFEu] | ((uint16_t)prg[0x7FFFu] << 8));
                if (pc < 0x8000u) return (pc < 0x2000u) ? LIFT_ERR_JUMP_RAM : LIFT_ERR_PC_OUT_OF_ROM;
                break;
            }
            case 0xEA: break;
            default:
                return LIFT_ERR_UNOFFICIAL_OPCODE;
        }
    }

    #undef F_NZ
    #undef F_FETCH8
    #undef F_FETCH16
    #undef F_READ
    #undef F_WRITE
    #undef F_ADC
    #undef F_CMP
    #undef F_ZP
    #undef F_ZPX
    #undef F_ZPY
    #undef F_ABX
    #undef F_ABY
    #undef F_IZX
    #undef F_IZY

    return LIFT_ERR_STEP_LIMIT;
}
