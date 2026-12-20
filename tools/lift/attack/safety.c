/*
 * safety.c — Exact Theorem R1 instruction-boundary safety checks on machine L.
 *
 * Mirrors the exact ALT1 + CHR-$2007 transition semantics of lift_step_fast in
 * tools/lift/exact/lift.c while checking the four parts of Theorem R1's safety check and two events L models
 * at every instruction boundary without modifying tools/lift/exact/.
 *
 * Hardware references:
 *   https://www.nesdev.org/6502_cpu.txt
 *   https://www.nesdev.org/wiki/CPU_interrupts
 *   https://www.nesdev.org/wiki/APU_DMC
 *   https://www.nesdev.org/wiki/Standard_controller
 *   https://www.nesdev.org/wiki/PPU_registers
 */

#include "safety.h"

#include <stdlib.h>
#include <string.h>

static const uint8_t S_NZ[256] = {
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

static inline void rec_viol(SafetyResult *res, uint32_t bit,
                            uint16_t pc, uint16_t addr, uint8_t op, uint8_t val) {
    if (res->violations == 0) {
        res->first_pc = pc;
        res->first_addr = addr;
        res->first_op = op;
        res->first_val = val;
    }
    res->violations |= bit;
}

static __attribute__((noinline)) uint8_t s_mmio_read(
    const LiftRom *rom, LiftState *st, uint16_t addr,
    uint8_t pad1, uint8_t pad2, uint32_t *poll_cnt,
    uint8_t is_init, uint8_t saw_dis, uint8_t *saw_2002)
{
    if (addr < 0x4000u) {
        uint8_t reg = (uint8_t)(addr & 7u);
        if (reg == 2u) {
            uint32_t n = (*poll_cnt)++;
            uint8_t vb;
            if (is_init) {
                vb = (n & 1u) ? 0x80u : 0x00u;
            } else {
                vb = st->vblank ? 0x80u : 0x00u;
            }
            uint8_t low = (n & 1u) ? 0x7Fu : 0x00u;
            st->vblank = 0u;
            st->ppu_w = 0u;
            if (saw_dis) *saw_2002 = 1u;
            return (uint8_t)(vb | low);
        }
        if (reg == 7u) {
            uint8_t ret = st->ppu_buf;
            uint16_t v = st->ppu_v & 0x3FFFu;
            if (v < LIFT_CHR_SIZE && rom->chr_banks >= 1) {
                st->ppu_buf = rom->chr[v];
            } else {
                st->ppu_buf = 0x00u;
            }
            st->ppu_v = (uint16_t)((st->ppu_v + (st->vram_inc32 ? 32u : 1u)) & 0x3FFFu);
            return ret;
        }
        return 0x00u;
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
    return 0x00u;
}

static __attribute__((noinline)) void s_mmio_write(
    LiftState *st, uint16_t addr, uint8_t val, uint16_t cur_pc, uint8_t op,
    uint8_t pad1, uint8_t pad2, uint8_t is_init,
    uint8_t *saw_dis, uint8_t *saw_2002, uint8_t *saw_en,
    SafetyResult *res)
{
    if (!is_init && *saw_en) {
        rec_viol(res, SAFETY_BIT_NMI_NEST, cur_pc, addr, op, val);
    }
    if (addr < 0x4000u) {
        uint8_t reg = (uint8_t)(addr & 7u);
        if (reg == 0u) {
            uint8_t en = (val & 0x80u) ? 1u : 0u;
            st->vram_inc32 = (val & 0x04u) ? 1u : 0u;
            if (!is_init) {
                if (!en) {
                    *saw_dis = 1u;
                    *saw_2002 = 0u;
                } else {
                    if (!*saw_dis || !*saw_2002) {
                        rec_viol(res, SAFETY_BIT_NMI_NO_2002, cur_pc, addr, op, val);
                    }
                    if (st->vblank || *saw_en) {
                        rec_viol(res, SAFETY_BIT_NMI_NEST, cur_pc, addr, op, val);
                    }
                    *saw_en = 1u;
                }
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
        return;
    }
    if (addr == 0x4015u) {
        if (val & 0x10u) {
            rec_viol(res, SAFETY_BIT_DMC_START, cur_pc, addr, op, val);
        }
        return;
    }
    if (addr == 0x4016u) {
        uint8_t s = val & 1u;
        if (s || st->strobe) {
            st->shift[0] = pad1;
            st->shift[1] = pad2;
        }
        st->strobe = s;
    }
}

LiftError safety_step(const LiftRom *rom, LiftState *state,
                      uint8_t pad1, uint8_t pad2,
                      uint8_t sp_min, uint8_t sp_max,
                      SafetyResult *res)
{
    memset(res, 0, sizeof(*res));
    res->min_sp = state->s;
    res->max_sp = state->s;

    if (!state->nmi_enabled) {
        rec_viol(res, SAFETY_BIT_NMI_NO_2002, state->pc, 0x2000u, 0, 0);
        return LIFT_ERR_NMI_NOT_ENABLED;
    }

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

    /* Check pre-NMI idle boundary: PC in $8000..$FFFD and I flag set. */
    if (__builtin_expect(pc < 0x8000u || pc > 0xFFFDu, 0)) {
        rec_viol(res, SAFETY_BIT_PC_RANGE, pc, pc, 0, 0);
        return (pc < 0x2000u) ? LIFT_ERR_JUMP_RAM : LIFT_ERR_PC_OUT_OF_ROM;
    }
    if (__builtin_expect(!(P & LIFT_FLAG_I), 0)) {
        rec_viol(res, SAFETY_BIT_I_CLEAR, pc, pc, 0, P);
    }

    state->vblank = 1u;
    if (__builtin_expect(S < 3u, 0)) {
        rec_viol(res, SAFETY_BIT_SP_RANGE, pc, (uint16_t)(0x0100u | S), 0, S);
        return LIFT_ERR_SP_WRAP;
    }
    ram[0x0100u | S] = (uint8_t)(pc >> 8); S--;
    ram[0x0100u | S] = (uint8_t)(pc & 0xFFu); S--;
    ram[0x0100u | S] = (uint8_t)((P & ~LIFT_FLAG_B) | LIFT_FLAG_U); S--;
    if (S < res->min_sp) res->min_sp = S;
    P |= LIFT_FLAG_I;
    pc = (uint16_t)(prg[0x7FFAu] | ((uint16_t)prg[0x7FFBu] << 8));
    if (__builtin_expect(pc < 0x8000u || pc > 0xFFFDu, 0)) {
        rec_viol(res, SAFETY_BIT_PC_RANGE, 0xFFFAu, pc, 0, 0);
        return (pc < 0x2000u) ? LIFT_ERR_JUMP_RAM : LIFT_ERR_PC_OUT_OF_ROM;
    }

    uint8_t min_s = S;
    uint8_t max_s = S;
    uint32_t poll_cnt = 0;
    uint8_t saw_dis = 0, saw_2002 = 0, saw_en = 0;
    uint32_t limit = 500000u;

    #define S_UPD_SP() do { \
        if (S < min_s) min_s = S; \
        if (S > max_s) max_s = S; \
    } while (0)
    #define S_NZ_SET(v) do { P = (uint8_t)((P & ~(LIFT_FLAG_N | LIFT_FLAG_Z)) | S_NZ[(uint8_t)(v)]); } while (0)
    #define S_FETCH8() (prg[(pc++) & 0x7FFFu])
    #define S_FETCH16(dst) do { uint8_t _lo = prg[(pc++) & 0x7FFFu]; uint8_t _hi = prg[(pc++) & 0x7FFFu]; dst = (uint16_t)(_lo | ((uint16_t)_hi << 8)); } while (0)
    #define S_READ(addr, dst) do { \
        uint16_t _a = (addr); \
        if (_a < 0x2000u) dst = ram[_a & 0x07FFu]; \
        else if (_a >= 0x8000u) dst = prg[_a & 0x7FFFu]; \
        else dst = s_mmio_read(rom, state, _a, pad1, pad2, &poll_cnt, 0u, saw_dis, &saw_2002); \
    } while (0)
    #define S_WRITE(addr, val) do { \
        uint16_t _a = (addr); uint8_t _v = (val); \
        if (__builtin_expect(_a < 0x2000u, 1)) { \
            ram[_a & 0x07FFu] = _v; \
        } else { \
            s_mmio_write(state, _a, _v, cur_pc, op, pad1, pad2, 0u, &saw_dis, &saw_2002, &saw_en, res); \
        } \
    } while (0)
    #define S_CHK_RMW4016(a) do { \
        if (__builtin_expect((a) == 0x4016u, 0)) { \
            rec_viol(res, SAFETY_BIT_RMW_4016, cur_pc, (a), op, 0); \
        } \
    } while (0)
    #define S_ADC(val) do { \
        uint8_t _v = (val); \
        uint16_t _sum = (uint16_t)A + (uint16_t)_v + (P & LIFT_FLAG_C); \
        uint8_t _r = (uint8_t)_sum; \
        uint8_t _ov = (~(A ^ _v) & (A ^ _r) & 0x80u) ? LIFT_FLAG_V : 0u; \
        A = _r; \
        P = (uint8_t)((P & ~(LIFT_FLAG_C | LIFT_FLAG_V | LIFT_FLAG_N | LIFT_FLAG_Z)) | (_sum >> 8) | _ov | S_NZ[_r]); \
    } while (0)
    #define S_CMP(reg, val) do { \
        uint8_t _v = (val); \
        uint8_t _r = (uint8_t)((reg) - _v); \
        P = (uint8_t)((P & ~(LIFT_FLAG_C | LIFT_FLAG_N | LIFT_FLAG_Z)) | ((reg) >= _v ? LIFT_FLAG_C : 0u) | S_NZ[_r]); \
    } while (0)
    #define S_ZP() (S_FETCH8())
    #define S_ZPX() ((uint8_t)(S_FETCH8() + X))
    #define S_ZPY() ((uint8_t)(S_FETCH8() + Y))
    #define S_ABX(dst) do { S_FETCH16(dst); dst = (uint16_t)(dst + X); } while (0)
    #define S_ABY(dst) do { S_FETCH16(dst); dst = (uint16_t)(dst + Y); } while (0)
    #define S_IZX(dst) do { uint8_t _p = (uint8_t)(S_FETCH8() + X); dst = (uint16_t)(ram[_p] | ((uint16_t)ram[(uint8_t)(_p + 1u)] << 8)); } while (0)
    #define S_IZY(dst) do { uint8_t _p = S_FETCH8(); dst = (uint16_t)((uint16_t)(ram[_p] | ((uint16_t)ram[(uint8_t)(_p + 1u)] << 8)) + Y); } while (0)

    while (limit--) {
        /* Theorem R1 checks 1 & 2: PC in $8000..$FFFD and I flag set at every instruction boundary */
        if (__builtin_expect((uint16_t)(pc - 0x8000u) > 0x7FFDu, 0)) {
            res->min_sp = min_s; res->max_sp = max_s;
            rec_viol(res, SAFETY_BIT_PC_RANGE, pc, pc, 0, 0);
            state->a = A; state->x = X; state->y = Y; state->s = S; state->p = P; state->pc = pc;
            return (pc < 0x2000u) ? LIFT_ERR_JUMP_RAM : LIFT_ERR_PC_OUT_OF_ROM;
        }
        if (__builtin_expect(!(P & LIFT_FLAG_I), 0)) {
            rec_viol(res, SAFETY_BIT_I_CLEAR, pc, pc, prg[pc & 0x7FFFu], P);
        }

        uint16_t cur_pc = pc;
        uint8_t op = prg[(pc++) & 0x7FFFu];

        /* Theorem R1 check 6a: non-RTI instruction while NMI already re-enabled */
        if (__builtin_expect(saw_en && op != 0x40u, 0)) {
            rec_viol(res, SAFETY_BIT_NMI_NEST, cur_pc, cur_pc, op, 0);
        }

        switch (op) {
            /* ORA */
            case 0x09: A |= S_FETCH8(); S_NZ_SET(A); break;
            case 0x05: A |= ram[S_ZP()]; S_NZ_SET(A); break;
            case 0x15: A |= ram[S_ZPX()]; S_NZ_SET(A); break;
            case 0x0D: { uint16_t a; uint8_t v; S_FETCH16(a); S_READ(a, v); A |= v; S_NZ_SET(A); break; }
            case 0x1D: { uint16_t a; uint8_t v; S_ABX(a); S_READ(a, v); A |= v; S_NZ_SET(A); break; }
            case 0x19: { uint16_t a; uint8_t v; S_ABY(a); S_READ(a, v); A |= v; S_NZ_SET(A); break; }
            case 0x01: { uint16_t a; uint8_t v; S_IZX(a); S_READ(a, v); A |= v; S_NZ_SET(A); break; }
            case 0x11: { uint16_t a; uint8_t v; S_IZY(a); S_READ(a, v); A |= v; S_NZ_SET(A); break; }

            /* AND */
            case 0x29: A &= S_FETCH8(); S_NZ_SET(A); break;
            case 0x25: A &= ram[S_ZP()]; S_NZ_SET(A); break;
            case 0x35: A &= ram[S_ZPX()]; S_NZ_SET(A); break;
            case 0x2D: { uint16_t a; uint8_t v; S_FETCH16(a); S_READ(a, v); A &= v; S_NZ_SET(A); break; }
            case 0x3D: { uint16_t a; uint8_t v; S_ABX(a); S_READ(a, v); A &= v; S_NZ_SET(A); break; }
            case 0x39: { uint16_t a; uint8_t v; S_ABY(a); S_READ(a, v); A &= v; S_NZ_SET(A); break; }
            case 0x21: { uint16_t a; uint8_t v; S_IZX(a); S_READ(a, v); A &= v; S_NZ_SET(A); break; }
            case 0x31: { uint16_t a; uint8_t v; S_IZY(a); S_READ(a, v); A &= v; S_NZ_SET(A); break; }

            /* EOR */
            case 0x49: A ^= S_FETCH8(); S_NZ_SET(A); break;
            case 0x45: A ^= ram[S_ZP()]; S_NZ_SET(A); break;
            case 0x55: A ^= ram[S_ZPX()]; S_NZ_SET(A); break;
            case 0x4D: { uint16_t a; uint8_t v; S_FETCH16(a); S_READ(a, v); A ^= v; S_NZ_SET(A); break; }
            case 0x5D: { uint16_t a; uint8_t v; S_ABX(a); S_READ(a, v); A ^= v; S_NZ_SET(A); break; }
            case 0x59: { uint16_t a; uint8_t v; S_ABY(a); S_READ(a, v); A ^= v; S_NZ_SET(A); break; }
            case 0x41: { uint16_t a; uint8_t v; S_IZX(a); S_READ(a, v); A ^= v; S_NZ_SET(A); break; }
            case 0x51: { uint16_t a; uint8_t v; S_IZY(a); S_READ(a, v); A ^= v; S_NZ_SET(A); break; }

            /* ADC */
            case 0x69: S_ADC(S_FETCH8()); break;
            case 0x65: S_ADC(ram[S_ZP()]); break;
            case 0x75: S_ADC(ram[S_ZPX()]); break;
            case 0x6D: { uint16_t a; uint8_t v; S_FETCH16(a); S_READ(a, v); S_ADC(v); break; }
            case 0x7D: { uint16_t a; uint8_t v; S_ABX(a); S_READ(a, v); S_ADC(v); break; }
            case 0x79: { uint16_t a; uint8_t v; S_ABY(a); S_READ(a, v); S_ADC(v); break; }
            case 0x61: { uint16_t a; uint8_t v; S_IZX(a); S_READ(a, v); S_ADC(v); break; }
            case 0x71: { uint16_t a; uint8_t v; S_IZY(a); S_READ(a, v); S_ADC(v); break; }

            /* SBC */
            case 0xE9: S_ADC((uint8_t)(S_FETCH8() ^ 0xFFu)); break;
            case 0xE5: S_ADC((uint8_t)(ram[S_ZP()] ^ 0xFFu)); break;
            case 0xF5: S_ADC((uint8_t)(ram[S_ZPX()] ^ 0xFFu)); break;
            case 0xED: { uint16_t a; uint8_t v; S_FETCH16(a); S_READ(a, v); S_ADC((uint8_t)(v ^ 0xFFu)); break; }
            case 0xFD: { uint16_t a; uint8_t v; S_ABX(a); S_READ(a, v); S_ADC((uint8_t)(v ^ 0xFFu)); break; }
            case 0xF9: { uint16_t a; uint8_t v; S_ABY(a); S_READ(a, v); S_ADC((uint8_t)(v ^ 0xFFu)); break; }
            case 0xE1: { uint16_t a; uint8_t v; S_IZX(a); S_READ(a, v); S_ADC((uint8_t)(v ^ 0xFFu)); break; }
            case 0xF1: { uint16_t a; uint8_t v; S_IZY(a); S_READ(a, v); S_ADC((uint8_t)(v ^ 0xFFu)); break; }

            /* CMP / CPX / CPY */
            case 0xC9: S_CMP(A, S_FETCH8()); break;
            case 0xC5: S_CMP(A, ram[S_ZP()]); break;
            case 0xD5: S_CMP(A, ram[S_ZPX()]); break;
            case 0xCD: { uint16_t a; uint8_t v; S_FETCH16(a); S_READ(a, v); S_CMP(A, v); break; }
            case 0xDD: { uint16_t a; uint8_t v; S_ABX(a); S_READ(a, v); S_CMP(A, v); break; }
            case 0xD9: { uint16_t a; uint8_t v; S_ABY(a); S_READ(a, v); S_CMP(A, v); break; }
            case 0xC1: { uint16_t a; uint8_t v; S_IZX(a); S_READ(a, v); S_CMP(A, v); break; }
            case 0xD1: { uint16_t a; uint8_t v; S_IZY(a); S_READ(a, v); S_CMP(A, v); break; }
            case 0xE0: S_CMP(X, S_FETCH8()); break;
            case 0xE4: S_CMP(X, ram[S_ZP()]); break;
            case 0xEC: { uint16_t a; uint8_t v; S_FETCH16(a); S_READ(a, v); S_CMP(X, v); break; }
            case 0xC0: S_CMP(Y, S_FETCH8()); break;
            case 0xC4: S_CMP(Y, ram[S_ZP()]); break;
            case 0xCC: { uint16_t a; uint8_t v; S_FETCH16(a); S_READ(a, v); S_CMP(Y, v); break; }

            /* BIT */
            case 0x24: { uint8_t v = ram[S_ZP()]; P = (uint8_t)((P & ~(LIFT_FLAG_N | LIFT_FLAG_V | LIFT_FLAG_Z)) | (v & 0xC0u) | ((A & v) == 0 ? LIFT_FLAG_Z : 0u)); break; }
            case 0x2C: { uint16_t a; uint8_t v; S_FETCH16(a); S_READ(a, v); P = (uint8_t)((P & ~(LIFT_FLAG_N | LIFT_FLAG_V | LIFT_FLAG_Z)) | (v & 0xC0u) | ((A & v) == 0 ? LIFT_FLAG_Z : 0u)); break; }

            /* LDA / LDX / LDY */
            case 0xA9: A = S_FETCH8(); S_NZ_SET(A); break;
            case 0xA5: A = ram[S_ZP()]; S_NZ_SET(A); break;
            case 0xB5: A = ram[S_ZPX()]; S_NZ_SET(A); break;
            case 0xAD: { uint16_t a; S_FETCH16(a); S_READ(a, A); S_NZ_SET(A); break; }
            case 0xBD: { uint16_t a; S_ABX(a); S_READ(a, A); S_NZ_SET(A); break; }
            case 0xB9: { uint16_t a; S_ABY(a); S_READ(a, A); S_NZ_SET(A); break; }
            case 0xA1: { uint16_t a; S_IZX(a); S_READ(a, A); S_NZ_SET(A); break; }
            case 0xB1: { uint16_t a; S_IZY(a); S_READ(a, A); S_NZ_SET(A); break; }
            case 0xA2: X = S_FETCH8(); S_NZ_SET(X); break;
            case 0xA6: X = ram[S_ZP()]; S_NZ_SET(X); break;
            case 0xB6: X = ram[S_ZPY()]; S_NZ_SET(X); break;
            case 0xAE: { uint16_t a; S_FETCH16(a); S_READ(a, X); S_NZ_SET(X); break; }
            case 0xBE: { uint16_t a; S_ABY(a); S_READ(a, X); S_NZ_SET(X); break; }
            case 0xA0: Y = S_FETCH8(); S_NZ_SET(Y); break;
            case 0xA4: Y = ram[S_ZP()]; S_NZ_SET(Y); break;
            case 0xB4: Y = ram[S_ZPX()]; S_NZ_SET(Y); break;
            case 0xAC: { uint16_t a; S_FETCH16(a); S_READ(a, Y); S_NZ_SET(Y); break; }
            case 0xBC: { uint16_t a; S_ABX(a); S_READ(a, Y); S_NZ_SET(Y); break; }

            /* STA / STX / STY */
            case 0x85: { uint8_t a = S_ZP(); S_WRITE(a, A); break; }
            case 0x95: { uint8_t a = S_ZPX(); S_WRITE(a, A); break; }
            case 0x8D: { uint16_t a; S_FETCH16(a); S_WRITE(a, A); break; }
            case 0x9D: { uint16_t a; S_ABX(a); S_WRITE(a, A); break; }
            case 0x99: { uint16_t a; S_ABY(a); S_WRITE(a, A); break; }
            case 0x81: { uint16_t a; S_IZX(a); S_WRITE(a, A); break; }
            case 0x91: { uint16_t a; S_IZY(a); S_WRITE(a, A); break; }
            case 0x86: { uint8_t a = S_ZP(); S_WRITE(a, X); break; }
            case 0x96: { uint8_t a = S_ZPY(); S_WRITE(a, X); break; }
            case 0x8E: { uint16_t a; S_FETCH16(a); S_WRITE(a, X); break; }
            case 0x84: { uint8_t a = S_ZP(); S_WRITE(a, Y); break; }
            case 0x94: { uint8_t a = S_ZPX(); S_WRITE(a, Y); break; }
            case 0x8C: { uint16_t a; S_FETCH16(a); S_WRITE(a, Y); break; }

            /* RMW: ASL / LSR / ROL / ROR / INC / DEC (abs & abs,X check $4016) */
            case 0x0A: { uint8_t c = (A >> 7); A = (uint8_t)(A << 1); P = (uint8_t)((P & ~0x83u) | c | S_NZ[A]); break; }
            case 0x06: { uint8_t a = S_ZP(), v = ram[a]; uint8_t c = (v >> 7); v = (uint8_t)(v << 1); P = (uint8_t)((P & ~0x83u) | c | S_NZ[v]); S_WRITE(a, v); break; }
            case 0x16: { uint8_t a = S_ZPX(), v = ram[a]; uint8_t c = (v >> 7); v = (uint8_t)(v << 1); P = (uint8_t)((P & ~0x83u) | c | S_NZ[v]); S_WRITE(a, v); break; }
            case 0x0E: { uint16_t a; uint8_t v; S_FETCH16(a); S_CHK_RMW4016(a); S_READ(a, v); uint8_t c = (v >> 7); v = (uint8_t)(v << 1); P = (uint8_t)((P & ~0x83u) | c | S_NZ[v]); S_WRITE(a, v); break; }
            case 0x1E: { uint16_t a; uint8_t v; S_ABX(a); S_CHK_RMW4016(a); S_READ(a, v); uint8_t c = (v >> 7); v = (uint8_t)(v << 1); P = (uint8_t)((P & ~0x83u) | c | S_NZ[v]); S_WRITE(a, v); break; }

            case 0x4A: { uint8_t c = (A & 1u); A = (uint8_t)(A >> 1); P = (uint8_t)((P & ~0x83u) | c | S_NZ[A]); break; }
            case 0x46: { uint8_t a = S_ZP(), v = ram[a]; uint8_t c = (v & 1u); v = (uint8_t)(v >> 1); P = (uint8_t)((P & ~0x83u) | c | S_NZ[v]); S_WRITE(a, v); break; }
            case 0x56: { uint8_t a = S_ZPX(), v = ram[a]; uint8_t c = (v & 1u); v = (uint8_t)(v >> 1); P = (uint8_t)((P & ~0x83u) | c | S_NZ[v]); S_WRITE(a, v); break; }
            case 0x4E: { uint16_t a; uint8_t v; S_FETCH16(a); S_CHK_RMW4016(a); S_READ(a, v); uint8_t c = (v & 1u); v = (uint8_t)(v >> 1); P = (uint8_t)((P & ~0x83u) | c | S_NZ[v]); S_WRITE(a, v); break; }
            case 0x5E: { uint16_t a; uint8_t v; S_ABX(a); S_CHK_RMW4016(a); S_READ(a, v); uint8_t c = (v & 1u); v = (uint8_t)(v >> 1); P = (uint8_t)((P & ~0x83u) | c | S_NZ[v]); S_WRITE(a, v); break; }

            case 0x2A: { uint8_t oc = (P & 1u), nc = (A >> 7); A = (uint8_t)((A << 1) | oc); P = (uint8_t)((P & ~0x83u) | nc | S_NZ[A]); break; }
            case 0x26: { uint8_t a = S_ZP(), v = ram[a], oc = (P & 1u), nc = (v >> 7); v = (uint8_t)((v << 1) | oc); P = (uint8_t)((P & ~0x83u) | nc | S_NZ[v]); S_WRITE(a, v); break; }
            case 0x36: { uint8_t a = S_ZPX(), v = ram[a], oc = (P & 1u), nc = (v >> 7); v = (uint8_t)((v << 1) | oc); P = (uint8_t)((P & ~0x83u) | nc | S_NZ[v]); S_WRITE(a, v); break; }
            case 0x2E: { uint16_t a; uint8_t v; S_FETCH16(a); S_CHK_RMW4016(a); S_READ(a, v); uint8_t oc = (P & 1u), nc = (v >> 7); v = (uint8_t)((v << 1) | oc); P = (uint8_t)((P & ~0x83u) | nc | S_NZ[v]); S_WRITE(a, v); break; }
            case 0x3E: { uint16_t a; uint8_t v; S_ABX(a); S_CHK_RMW4016(a); S_READ(a, v); uint8_t oc = (P & 1u), nc = (v >> 7); v = (uint8_t)((v << 1) | oc); P = (uint8_t)((P & ~0x83u) | nc | S_NZ[v]); S_WRITE(a, v); break; }

            case 0x6A: { uint8_t oc = (P & 1u) ? 0x80u : 0u, nc = (A & 1u); A = (uint8_t)((A >> 1) | oc); P = (uint8_t)((P & ~0x83u) | nc | S_NZ[A]); break; }
            case 0x66: { uint8_t a = S_ZP(), v = ram[a], oc = (P & 1u) ? 0x80u : 0u, nc = (v & 1u); v = (uint8_t)((v >> 1) | oc); P = (uint8_t)((P & ~0x83u) | nc | S_NZ[v]); S_WRITE(a, v); break; }
            case 0x76: { uint8_t a = S_ZPX(), v = ram[a], oc = (P & 1u) ? 0x80u : 0u, nc = (v & 1u); v = (uint8_t)((v >> 1) | oc); P = (uint8_t)((P & ~0x83u) | nc | S_NZ[v]); S_WRITE(a, v); break; }
            case 0x6E: { uint16_t a; uint8_t v; S_FETCH16(a); S_CHK_RMW4016(a); S_READ(a, v); uint8_t oc = (P & 1u) ? 0x80u : 0u, nc = (v & 1u); v = (uint8_t)((v >> 1) | oc); P = (uint8_t)((P & ~0x83u) | nc | S_NZ[v]); S_WRITE(a, v); break; }
            case 0x7E: { uint16_t a; uint8_t v; S_ABX(a); S_CHK_RMW4016(a); S_READ(a, v); uint8_t oc = (P & 1u) ? 0x80u : 0u, nc = (v & 1u); v = (uint8_t)((v >> 1) | oc); P = (uint8_t)((P & ~0x83u) | nc | S_NZ[v]); S_WRITE(a, v); break; }

            case 0xE6: { uint8_t a = S_ZP(); uint8_t v = (uint8_t)(ram[a] + 1u); S_NZ_SET(v); S_WRITE(a, v); break; }
            case 0xF6: { uint8_t a = S_ZPX(); uint8_t v = (uint8_t)(ram[a] + 1u); S_NZ_SET(v); S_WRITE(a, v); break; }
            case 0xEE: { uint16_t a; uint8_t v; S_FETCH16(a); S_CHK_RMW4016(a); S_READ(a, v); v = (uint8_t)(v + 1u); S_NZ_SET(v); S_WRITE(a, v); break; }
            case 0xFE: { uint16_t a; uint8_t v; S_ABX(a); S_CHK_RMW4016(a); S_READ(a, v); v = (uint8_t)(v + 1u); S_NZ_SET(v); S_WRITE(a, v); break; }

            case 0xC6: { uint8_t a = S_ZP(); uint8_t v = (uint8_t)(ram[a] - 1u); S_NZ_SET(v); S_WRITE(a, v); break; }
            case 0xD6: { uint8_t a = S_ZPX(); uint8_t v = (uint8_t)(ram[a] - 1u); S_NZ_SET(v); S_WRITE(a, v); break; }
            case 0xCE: { uint16_t a; uint8_t v; S_FETCH16(a); S_CHK_RMW4016(a); S_READ(a, v); v = (uint8_t)(v - 1u); S_NZ_SET(v); S_WRITE(a, v); break; }
            case 0xDE: { uint16_t a; uint8_t v; S_ABX(a); S_CHK_RMW4016(a); S_READ(a, v); v = (uint8_t)(v - 1u); S_NZ_SET(v); S_WRITE(a, v); break; }

            /* Regs / transfers */
            case 0xE8: X = (uint8_t)(X + 1u); S_NZ_SET(X); break;
            case 0xC8: Y = (uint8_t)(Y + 1u); S_NZ_SET(Y); break;
            case 0xCA: X = (uint8_t)(X - 1u); S_NZ_SET(X); break;
            case 0x88: Y = (uint8_t)(Y - 1u); S_NZ_SET(Y); break;
            case 0xAA: X = A; S_NZ_SET(X); break;
            case 0xA8: Y = A; S_NZ_SET(Y); break;
            case 0x8A: A = X; S_NZ_SET(A); break;
            case 0x98: A = Y; S_NZ_SET(A); break;
            case 0xBA: X = S; S_NZ_SET(X); break;
            case 0x9A: S = X; S_UPD_SP(); break;

            /* Flags */
            case 0x18: P &= (uint8_t)~LIFT_FLAG_C; break;
            case 0x38: P |= LIFT_FLAG_C; break;
            case 0x58: P &= (uint8_t)~LIFT_FLAG_I; break;
            case 0x78: P |= LIFT_FLAG_I; break;
            case 0xB8: P &= (uint8_t)~LIFT_FLAG_V; break;
            case 0xD8: P &= (uint8_t)~LIFT_FLAG_D; break;
            case 0xF8: P |= LIFT_FLAG_D; break;

            /* Stack */
            case 0x48:
                if (__builtin_expect(S == 0, 0)) { rec_viol(res, SAFETY_BIT_SP_RANGE, cur_pc, 0x0100u, op, 0); return LIFT_ERR_SP_WRAP; }
                ram[0x0100u | S] = A; S--; S_UPD_SP(); break;
            case 0x08:
                if (__builtin_expect(S == 0, 0)) { rec_viol(res, SAFETY_BIT_SP_RANGE, cur_pc, 0x0100u, op, 0); return LIFT_ERR_SP_WRAP; }
                ram[0x0100u | S] = (uint8_t)(P | 0x30u); S--; S_UPD_SP(); break;
            case 0x68:
                if (__builtin_expect(S == 0xFFu, 0)) { rec_viol(res, SAFETY_BIT_SP_RANGE, cur_pc, 0x01FFu, op, 0xFFu); return LIFT_ERR_SP_WRAP; }
                S++; S_UPD_SP(); A = ram[0x0100u | S]; S_NZ_SET(A); break;
            case 0x28:
                if (__builtin_expect(S == 0xFFu, 0)) { rec_viol(res, SAFETY_BIT_SP_RANGE, cur_pc, 0x01FFu, op, 0xFFu); return LIFT_ERR_SP_WRAP; }
                S++; S_UPD_SP(); P = (uint8_t)((ram[0x0100u | S] | LIFT_FLAG_U) & ~LIFT_FLAG_B); break;

            /* Branches */
            case 0x10: { int8_t r = (int8_t)S_FETCH8(); if (!(P & LIFT_FLAG_N)) pc = (uint16_t)(pc + (int16_t)r); break; }
            case 0x30: { int8_t r = (int8_t)S_FETCH8(); if ( (P & LIFT_FLAG_N)) pc = (uint16_t)(pc + (int16_t)r); break; }
            case 0x50: { int8_t r = (int8_t)S_FETCH8(); if (!(P & LIFT_FLAG_V)) pc = (uint16_t)(pc + (int16_t)r); break; }
            case 0x70: { int8_t r = (int8_t)S_FETCH8(); if ( (P & LIFT_FLAG_V)) pc = (uint16_t)(pc + (int16_t)r); break; }
            case 0x90: { int8_t r = (int8_t)S_FETCH8(); if (!(P & LIFT_FLAG_C)) pc = (uint16_t)(pc + (int16_t)r); break; }
            case 0xB0: { int8_t r = (int8_t)S_FETCH8(); if ( (P & LIFT_FLAG_C)) pc = (uint16_t)(pc + (int16_t)r); break; }
            case 0xD0: { int8_t r = (int8_t)S_FETCH8(); if (!(P & LIFT_FLAG_Z)) pc = (uint16_t)(pc + (int16_t)r); break; }
            case 0xF0: { int8_t r = (int8_t)S_FETCH8(); if ( (P & LIFT_FLAG_Z)) pc = (uint16_t)(pc + (int16_t)r); break; }

            /* Control flow */
            case 0x4C:
                S_FETCH16(pc);
                if (__builtin_expect(pc < 0x8000u || pc > 0xFFFDu, 0)) {
                    rec_viol(res, SAFETY_BIT_PC_RANGE, cur_pc, pc, op, 0);
                    state->a = A; state->x = X; state->y = Y; state->s = S; state->p = P; state->pc = pc;
                    return (pc < 0x2000u) ? LIFT_ERR_JUMP_RAM : LIFT_ERR_PC_OUT_OF_ROM;
                }
                break;
            case 0x6C: {
                uint16_t ptr; S_FETCH16(ptr);
                uint8_t lo, hi;
                S_READ(ptr, lo);
                S_READ((uint16_t)((ptr & 0xFF00u) | ((ptr + 1u) & 0x00FFu)), hi);
                pc = (uint16_t)(lo | ((uint16_t)hi << 8));
                if (__builtin_expect(pc < 0x8000u || pc > 0xFFFDu, 0)) {
                    rec_viol(res, SAFETY_BIT_PC_RANGE, cur_pc, pc, op, 0);
                    state->a = A; state->x = X; state->y = Y; state->s = S; state->p = P; state->pc = pc;
                    return (pc < 0x2000u) ? LIFT_ERR_JUMP_RAM : LIFT_ERR_PC_OUT_OF_ROM;
                }
                break;
            }
            case 0x20: {
                uint16_t targ; S_FETCH16(targ);
                uint16_t ret = (uint16_t)(pc - 1u);
                if (__builtin_expect(S < 2u, 0)) { rec_viol(res, SAFETY_BIT_SP_RANGE, cur_pc, (uint16_t)(0x0100u | S), op, S); return LIFT_ERR_SP_WRAP; }
                ram[0x0100u | S] = (uint8_t)(ret >> 8); S--;
                ram[0x0100u | S] = (uint8_t)(ret & 0xFFu); S--;
                S_UPD_SP();
                pc = targ;
                if (__builtin_expect(pc < 0x8000u || pc > 0xFFFDu, 0)) {
                    rec_viol(res, SAFETY_BIT_PC_RANGE, cur_pc, pc, op, 0);
                    state->a = A; state->x = X; state->y = Y; state->s = S; state->p = P; state->pc = pc;
                    return (pc < 0x2000u) ? LIFT_ERR_JUMP_RAM : LIFT_ERR_PC_OUT_OF_ROM;
                }
                break;
            }
            case 0x60: {
                if (__builtin_expect(S >= 0xFEu, 0)) { rec_viol(res, SAFETY_BIT_SP_RANGE, cur_pc, (uint16_t)(0x0100u | S), op, S); return LIFT_ERR_SP_WRAP; }
                S++; uint8_t lo = ram[0x0100u | S];
                S++; uint8_t hi = ram[0x0100u | S];
                S_UPD_SP();
                pc = (uint16_t)((uint16_t)(lo | ((uint16_t)hi << 8)) + 1u);
                if (__builtin_expect(pc < 0x8000u || pc > 0xFFFDu, 0)) {
                    rec_viol(res, SAFETY_BIT_PC_RANGE, cur_pc, pc, op, 0);
                    state->a = A; state->x = X; state->y = Y; state->s = S; state->p = P; state->pc = pc;
                    return (pc < 0x2000u) ? LIFT_ERR_JUMP_RAM : LIFT_ERR_PC_OUT_OF_ROM;
                }
                break;
            }
            case 0x40: {
                if (__builtin_expect(S >= 0xFDu, 0)) { rec_viol(res, SAFETY_BIT_SP_RANGE, cur_pc, (uint16_t)(0x0100u | S), op, S); return LIFT_ERR_SP_WRAP; }
                S++; P = (uint8_t)((ram[0x0100u | S] | LIFT_FLAG_U) & ~LIFT_FLAG_B);
                S++; uint8_t lo = ram[0x0100u | S];
                S++; uint8_t hi = ram[0x0100u | S];
                S_UPD_SP();
                pc = (uint16_t)(lo | ((uint16_t)hi << 8));
                state->a = A; state->x = X; state->y = Y; state->s = S; state->p = P; state->pc = pc;
                res->min_sp = min_s; res->max_sp = max_s;
                if (__builtin_expect(min_s < sp_min || max_s > sp_max, 0)) {
                    rec_viol(res, SAFETY_BIT_SP_RANGE, cur_pc, (uint16_t)(0x0100u | min_s), op, min_s);
                }
                /* Check post-RTI instruction boundary: PC in $8000..$FFFD and I flag set */
                if (__builtin_expect(pc < 0x8000u || pc > 0xFFFDu, 0)) {
                    rec_viol(res, SAFETY_BIT_PC_RANGE, cur_pc, pc, op, 0);
                    return (pc < 0x2000u) ? LIFT_ERR_JUMP_RAM : LIFT_ERR_PC_OUT_OF_ROM;
                }
                if (__builtin_expect(!(P & LIFT_FLAG_I), 0)) {
                    rec_viol(res, SAFETY_BIT_I_CLEAR, cur_pc, pc, op, P);
                }
                if (__builtin_expect(pc != expected_ret_pc || S != expected_ret_s, 0)) {
                    rec_viol(res, SAFETY_BIT_NMI_NEST, cur_pc, pc, op, S);
                    return LIFT_ERR_RTI_BAD_RETURN;
                }
                if (__builtin_expect(!state->nmi_enabled || !saw_dis || !saw_2002 || !saw_en, 0)) {
                    rec_viol(res, SAFETY_BIT_NMI_NO_2002, cur_pc, pc, op, state->nmi_enabled);
                    return !state->nmi_enabled ? LIFT_ERR_NMI_DISABLED_AT_RTI : LIFT_ERR_NO_2002_READ;
                }
                return LIFT_OK;
            }
            case 0x00: {
                /* Theorem R1 check 3: BRK executed */
                rec_viol(res, SAFETY_BIT_BRK, cur_pc, cur_pc, op, 0);
                pc++;
                if (__builtin_expect(S < 3u, 0)) { rec_viol(res, SAFETY_BIT_SP_RANGE, cur_pc, (uint16_t)(0x0100u | S), op, S); return LIFT_ERR_SP_WRAP; }
                ram[0x0100u | S] = (uint8_t)(pc >> 8); S--;
                ram[0x0100u | S] = (uint8_t)(pc & 0xFFu); S--;
                ram[0x0100u | S] = (uint8_t)(P | 0x30u); S--;
                S_UPD_SP();
                P |= LIFT_FLAG_I;
                pc = (uint16_t)(prg[0x7FFEu] | ((uint16_t)prg[0x7FFFu] << 8));
                if (__builtin_expect(pc < 0x8000u || pc > 0xFFFDu, 0)) {
                    rec_viol(res, SAFETY_BIT_PC_RANGE, cur_pc, pc, op, 0);
                    state->a = A; state->x = X; state->y = Y; state->s = S; state->p = P; state->pc = pc;
                    return (pc < 0x2000u) ? LIFT_ERR_JUMP_RAM : LIFT_ERR_PC_OUT_OF_ROM;
                }
                break;
            }
            case 0xEA: break;
            default:
                rec_viol(res, SAFETY_BIT_UNOFFICIAL, cur_pc, cur_pc, op, 0);
                state->a = A; state->x = X; state->y = Y; state->s = S; state->p = P; state->pc = pc;
                return LIFT_ERR_UNOFFICIAL_OPCODE;
        }
    }

    #undef S_UPD_SP
    #undef S_NZ_SET
    #undef S_FETCH8
    #undef S_FETCH16
    #undef S_READ
    #undef S_WRITE
    #undef S_CHK_RMW4016
    #undef S_ADC
    #undef S_CMP
    #undef S_ZP
    #undef S_ZPX
    #undef S_ZPY
    #undef S_ABX
    #undef S_ABY
    #undef S_IZX
    #undef S_IZY

    rec_viol(res, SAFETY_BIT_STEP_LIMIT, pc, pc, 0, 0);
    state->a = A; state->x = X; state->y = Y; state->s = S; state->p = P; state->pc = pc;
    return LIFT_ERR_STEP_LIMIT;
}

LiftError safety_init(const LiftRom *rom, const LiftConfig *cfg,
                      LiftState *state, SafetyResult *res)
{
    memset(res, 0, sizeof(*res));
    LiftStepInfo info;
    LiftError err = lift_init(rom, cfg, state, &info);
    res->min_sp = info.min_sp;
    res->max_sp = info.max_sp;
    if (err != LIFT_OK) {
        if (err == LIFT_ERR_UNOFFICIAL_OPCODE) {
            rec_viol(res, SAFETY_BIT_UNOFFICIAL, info.err_pc, info.err_addr, info.err_opcode, 0);
        } else if (err == LIFT_ERR_PC_OUT_OF_ROM || err == LIFT_ERR_JUMP_RAM) {
            rec_viol(res, SAFETY_BIT_PC_RANGE, info.err_pc, info.err_addr, info.err_opcode, 0);
        } else if (err == LIFT_ERR_SP_OUT_OF_RANGE || err == LIFT_ERR_SP_WRAP) {
            rec_viol(res, SAFETY_BIT_SP_RANGE, info.err_pc, info.err_addr, info.err_opcode, 0);
        }
        return err;
    }
    if (state->pc < 0x8000u || state->pc > 0xFFFDu) {
        rec_viol(res, SAFETY_BIT_PC_RANGE, state->pc, state->pc, 0, 0);
    }
    if (!(state->p & LIFT_FLAG_I)) {
        rec_viol(res, SAFETY_BIT_I_CLEAR, state->pc, state->pc, 0, state->p);
    }
    return LIFT_OK;
}
