"""Blocks vs single-cycle equivalence (`--coverage`) for boards added to the fast path
(`pages::covers`, `look::covers`, `cart::apart`).

Each synthetic ROM fills every 8 KiB PRG bank and every CHR bank with distinct noise, places
a small shared runner at the end of every 8 KiB bank so execution survives arbitrary PRG bank
switches, walks across the 8 KiB borders ($9FFE->$A000, $BFFE->$C000, $DFFE->$E000) into
bank-unique code, and writes bank/mirroring registers both in VBlank and in the middle of
visible frames.

References:
- https://www.nesdev.org/wiki/Category:Multicart_mappers
- https://www.nesdev.org/wiki/INES_Mapper_015
- https://www.nesdev.org/wiki/INES_Mapper_041
- https://www.nesdev.org/wiki/INES_Mapper_046
- https://www.nesdev.org/wiki/INES_Mapper_057
- https://www.nesdev.org/wiki/INES_Mapper_058
- https://www.nesdev.org/wiki/INES_Mapper_059
- https://www.nesdev.org/wiki/INES_Mapper_060
- https://www.nesdev.org/wiki/INES_Mapper_061
- https://www.nesdev.org/wiki/INES_Mapper_062
- https://www.nesdev.org/wiki/INES_Mapper_143
- https://www.nesdev.org/wiki/INES_Mapper_177
- https://www.nesdev.org/wiki/INES_Mapper_178
- https://www.nesdev.org/wiki/INES_Mapper_188
- https://www.nesdev.org/wiki/INES_Mapper_200
- https://www.nesdev.org/wiki/INES_Mapper_201
- https://www.nesdev.org/wiki/INES_Mapper_202
- https://www.nesdev.org/wiki/INES_Mapper_203
- https://www.nesdev.org/wiki/INES_Mapper_212
- https://www.nesdev.org/wiki/INES_Mapper_221
- https://www.nesdev.org/wiki/INES_Mapper_225
- https://www.nesdev.org/wiki/INES_Mapper_226
- https://www.nesdev.org/wiki/INES_Mapper_227
- https://www.nesdev.org/wiki/INES_Mapper_228
- https://www.nesdev.org/wiki/INES_Mapper_229
- https://www.nesdev.org/wiki/INES_Mapper_230
- https://www.nesdev.org/wiki/INES_Mapper_231
- https://www.nesdev.org/wiki/INES_Mapper_234
- https://www.nesdev.org/wiki/INES_Mapper_242
- https://www.nesdev.org/wiki/NES_2.0_Mapper_290
- https://www.nesdev.org/wiki/RAMBO-1
- https://www.nesdev.org/wiki/INES_Mapper_158
- https://www.nesdev.org/wiki/MMC3
- https://www.nesdev.org/wiki/INES_Mapper_044
- https://www.nesdev.org/wiki/INES_Mapper_045
- https://www.nesdev.org/wiki/INES_Mapper_049
- https://www.nesdev.org/wiki/INES_Mapper_052
- https://www.nesdev.org/wiki/INES_Mapper_074
- https://www.nesdev.org/wiki/INES_Mapper_114
- https://www.nesdev.org/wiki/INES_Mapper_115
- https://www.nesdev.org/wiki/INES_Mapper_123
- https://www.nesdev.org/wiki/INES_Mapper_187
- https://www.nesdev.org/wiki/INES_Mapper_189
- https://www.nesdev.org/wiki/INES_Mapper_191
- https://www.nesdev.org/wiki/INES_Mapper_192
- https://www.nesdev.org/wiki/INES_Mapper_194
- https://www.nesdev.org/wiki/INES_Mapper_196
- https://www.nesdev.org/wiki/INES_Mapper_197
- https://www.nesdev.org/wiki/INES_Mapper_205
- https://www.nesdev.org/wiki/INES_Mapper_245
- https://www.nesdev.org/wiki/INES_Mapper_250
- https://www.nesdev.org/wiki/INES_Mapper_254
- https://www.nesdev.org/wiki/NES_2.0_Mapper_262
- https://www.nesdev.org/wiki/UNROM_512
- https://www.nesdev.org/wiki/NES_2.0_Mapper_595
- https://www.nesdev.org/wiki/GTROM
- https://www.nesdev.org/wiki/INES_Mapper_246
- https://www.nesdev.org/wiki/INES_Mapper_099
- https://www.nesdev.org/wiki/INES_Mapper_216
- https://www.nesdev.org/wiki/INES_Mapper_244
- https://www.nesdev.org/wiki/NES-EVENT
"""
import os
import random
import struct
import tempfile
import unittest

from cart_helpers import nes2
from harness import ines, ratnes

# Runner sits at $FD00..$FEF0 (offset 0x1D00..0x1EF0) in every 8 KiB PRG bank.
# 0x1FFE..0x1FFF holds NOP; NOP ($EA, $EA) so JSR $9FFE / $BFFE / $DFFE walks
# straight across the 8 KiB boundary into offset 0x0000 of the next 8 KiB bank.
RUNNER_OFF = 0x1D00
RUNNER_ADDR = 0xE000 + RUNNER_OFF  # $FD00
TABLE_OFF = 0x1F00
TABLE_ADDR = 0xE000 + TABLE_OFF    # $FF00 (up to 48 bytes = 16 writes of (lo, hi, val))
NO_CONFLICT_OFF = 0x1CFF           # 0xFF byte for bus-conflict-free writes if needed

RAM_TRAMP = 0x0500                 # 16-byte trampoline in console RAM for NONE-state probes


def _build_bank_stub(bank_index):
    """Placed at offset 0x0000 of each 8 KiB bank: mixes bank identity into $10 and returns."""
    tag = ((bank_index * 73) ^ 0x5A) & 0xFF
    return bytes([
        0x49, tag,        # EOR #tag
        0x45, 0x10,       # EOR $10
        0x85, 0x10,       # STA $10
        0x60,             # RTS
    ])


def _assemble_multi_runner(writes, probe_low=None, probe_ram_none=None, chr_write_test=False):
    """Assemble the shared 8 KiB-bank runner at $FD00.

    `writes`: list of `(addr, val)` register writes (up to 16 entries, 3 bytes each at $FF00).
    `probe_low`: optional address below $8000 to read (and if in $5800-$5FFF or $6000-$7FFF, write+read).
    `probe_ram_none`: optional `(enter_addr, enter_val, read_addr, exit_addr, exit_val)` executed
                      from RAM at $0500 so `$8000-$FFFF` can safely become `NONE` (open bus / jumpers / pads).
    `chr_write_test`: if True, attempts a $2007 write to $0010 in VBlank to exercise CHR RAM protection.
    """
    assert 1 <= len(writes) <= 16
    code = bytearray()

    def pc():
        return RUNNER_ADDR + len(code)

    def emit(*bs):
        code.extend(bs)

    def emit_sta(addr, val):
        emit(0xA9, val & 0xFF, 0x8D, addr & 0xFF, (addr >> 8) & 0xFF)

    def emit_branch_back(opcode, target):
        rel = target - (pc() + 2)
        assert -128 <= rel < 0, rel
        emit(opcode, rel & 0xFF)

    # ---- RESET ($FD00) ----
    emit(0x78, 0xD8, 0xA2, 0xFF, 0x9A)          # SEI; CLD; LDX #$FF; TXS
    emit_sta(0x2000, 0x00)
    emit_sta(0x2001, 0x00)
    emit_sta(0x4017, 0x40)                      # disable APU frame IRQ
    emit_sta(0x4015, 0x0F)                      # enable APU channels for WAV comparison
    emit_sta(0x4000, 0xBF); emit_sta(0x4002, 0x42); emit_sta(0x4003, 0x08)

    # Seed zero page state.
    emit(0xA9, 0x37, 0x85, 0x10)                # $10 = checksum
    emit(0xA9, 0x00, 0x85, 0x11, 0x85, 0x12)    # $11 = table index (0,3,6,...), $12 = nmi_flag

    # Wait 2 VBLs for PPU warmup.
    emit(0x2C, 0x02, 0x20)                      # BIT $2002
    v1 = pc()
    emit(0x2C, 0x02, 0x20); emit_branch_back(0x10, v1)
    v2 = pc()
    emit(0x2C, 0x02, 0x20); emit_branch_back(0x10, v2)

    # Fill 2 KiB of pattern RAM ($0000-$07FF, ignored if CHR ROM) + nametables ($2000-$2FFF)
    # with non-trivial bytes from $8100,Y.
    emit_sta(0x2006, 0x00); emit_sta(0x2006, 0x00)
    emit(0xA2, 0x08, 0xA0, 0x00)                # LDX #8; LDY #0
    chr_loop = pc()
    emit(0xB9, 0x00, 0x81, 0x8D, 0x07, 0x20, 0xC8)  # LDA $8100,Y; STA $2007; INY
    emit_branch_back(0xD0, chr_loop)
    emit(0xCA)
    emit_branch_back(0xD0, chr_loop)

    emit_sta(0x2006, 0x20); emit_sta(0x2006, 0x00)
    emit(0xA2, 0x10, 0xA0, 0x00)                # 4 KiB nametables ($2000-$2FFF)
    nt_loop = pc()
    emit(0xB9, 0x00, 0x82, 0x8D, 0x07, 0x20, 0xC8)  # LDA $8200,Y; STA $2007; INY
    emit_branch_back(0xD0, nt_loop)
    emit(0xCA)
    emit_branch_back(0xD0, nt_loop)

    # Load palettes ($3F00-$3F1F).
    emit_sta(0x2006, 0x3F); emit_sta(0x2006, 0x00)
    emit(0xA2, 0x20)
    pal_loop = pc()
    emit(0xBD, 0x40, 0x81, 0x29, 0x3F, 0x8D, 0x07, 0x20, 0xCA)
    emit_branch_back(0xD0, pal_loop)

    # Fill OAM ($0200) and DMA.
    emit(0xA2, 0x00)
    oam_loop = pc()
    emit(0xBD, 0x00, 0x83, 0x9D, 0x00, 0x02, 0xE8)
    emit_branch_back(0xD0, oam_loop)
    emit_sta(0x4014, 0x02)

    # Copy RAM trampoline if requested.
    if probe_ram_none is not None:
        e_addr, e_val, r_addr, x_addr, x_val = probe_ram_none
        tramp = bytes([
            0xA9, e_val & 0xFF, 0x8D, e_addr & 0xFF, (e_addr >> 8) & 0xFF,  # STA enter
            0xAD, r_addr & 0xFF, (r_addr >> 8) & 0xFF,                      # LDA probe
            0x45, 0x10, 0x85, 0x10,                                         # EOR $10; STA $10
            0xA9, x_val & 0xFF, 0x8D, x_addr & 0xFF, (x_addr >> 8) & 0xFF,  # STA exit
            0x60,                                                           # RTS
        ])
        for i, b in enumerate(tramp):
            emit_sta(RAM_TRAMP + i, b)

    # Turn on NMI and rendering (BG + sprites).
    emit_sta(0x2005, 0x00); emit_sta(0x2005, 0x00)
    emit_sta(0x2000, 0x80)
    emit_sta(0x2001, 0x1E)

    # ---- Main per-frame loop ----
    main_loop = pc()
    # Wait for NMI ($12 becomes non-zero).
    wait_nmi = pc()
    emit(0xA5, 0x12)
    emit_branch_back(0xF0, wait_nmi)
    emit(0xA9, 0x00, 0x85, 0x12)

    # In VBlank: optionally attempt a CHR RAM write to $0010, then restore scroll.
    if chr_write_test:
        emit_sta(0x2006, 0x00); emit_sta(0x2006, 0x10)
        emit(0xA5, 0x10, 0x8D, 0x07, 0x20)
        emit_sta(0x2006, 0x00); emit_sta(0x2006, 0x00)

    # Apply one table write in VBlank.
    jsr_step_pos = []
    jsr_step_pos.append(pc())
    emit(0x20, 0x00, 0x00)                      # JSR apply_write (patched below)

    # Scroll depends on $10 so any state mismatch changes pixels too.
    emit(0xA5, 0x10, 0x8D, 0x05, 0x20, 0xA9, 0x00, 0x8D, 0x05, 0x20)

    # Delay ~4,500 cycles so we are well into the visible picture (~scanline 40..60).
    emit(0xA2, 0x09)                            # LDX #9
    d_outer = pc()
    emit(0xA0, 0x60)                            # LDY #$60 (~480 cyc)
    d_inner = pc()
    emit(0x88)
    emit_branch_back(0xD0, d_inner)
    emit(0xCA)
    emit_branch_back(0xD0, d_outer)

    # Mid-picture bank/mirroring write!
    jsr_step_pos.append(pc())
    emit(0x20, 0x00, 0x00)                      # JSR apply_write (patched below)

    # Cross all three 8 KiB borders ($9FFE->$A000, $BFFE->$C000, $DFFE->$E000).
    emit(0x20, 0xFE, 0x9F)                      # JSR $9FFE -> NOP; NOP; $A000 stub
    emit(0x20, 0xFE, 0xBF)                      # JSR $BFFE -> NOP; NOP; $C000 stub
    emit(0x20, 0xFE, 0xDF)                      # JSR $DFFE -> NOP; NOP; $E000 stub

    # Sample bytes from all four 8 KiB PRG windows.
    emit(0xAD, 0x23, 0x81, 0x45, 0x10)
    emit(0x4D, 0x23, 0xA1)
    emit(0x4D, 0x23, 0xC1)
    emit(0x4D, 0x23, 0xE1, 0x85, 0x10)

    # Optional below-$8000 port/RAM probe (tests hollow == false & $6000-$7FFF cycle-by-cycle).
    if probe_low is not None:
        lo_addr, do_write = probe_low
        if do_write:
            emit(0xA5, 0x10, 0x8D, lo_addr & 0xFF, (lo_addr >> 8) & 0xFF)
        emit(0xAD, lo_addr & 0xFF, (lo_addr >> 8) & 0xFF, 0x45, 0x10, 0x85, 0x10)

    # Optional RAM trampoline probe (tests NONE PRG pages for open bus / jumpers / pads).
    if probe_ram_none is not None:
        emit(0x20, RAM_TRAMP & 0xFF, (RAM_TRAMP >> 8) & 0xFF)

    # Mid-picture scroll tweak so the bottom half reflects the new banks/checksum.
    emit(0xA5, 0x10, 0x8D, 0x05, 0x20)
    emit(0x4C, main_loop & 0xFF, (main_loop >> 8) & 0xFF)

    # ---- Subroutine: apply_write ----
    apply_addr = pc()
    for pos in jsr_step_pos:
        code[pos - RUNNER_ADDR + 1] = apply_addr & 0xFF
        code[pos - RUNNER_ADDR + 2] = (apply_addr >> 8) & 0xFF

    emit(0xA6, 0x11)                            # LDX $11
    emit(0xBD, TABLE_ADDR & 0xFF, (TABLE_ADDR >> 8) & 0xFF, 0x85, 0x00)  # lo -> $00
    emit(0xE8)
    emit(0xBD, TABLE_ADDR & 0xFF, (TABLE_ADDR >> 8) & 0xFF, 0x85, 0x01)  # hi -> $01
    emit(0xE8)
    emit(0xBD, TABLE_ADDR & 0xFF, (TABLE_ADDR >> 8) & 0xFF)              # val -> A
    emit(0xA0, 0x00, 0x91, 0x00)                # LDY #0; STA ($00),Y
    emit(0xE8, 0xE0, len(writes) * 3)           # INX; CPX #(len*3)
    emit(0xD0, 0x02, 0xA2, 0x00)                # BNE +2; LDX #0
    emit(0x86, 0x11, 0x60)                      # STX $11; RTS

    # ---- NMI handler ----
    nmi_addr = pc()
    emit(0xE6, 0x12, 0x40)                      # INC $12; RTI

    assert len(code) <= TABLE_OFF - RUNNER_OFF, f"runner too large: {len(code)}"

    table = bytearray()
    for addr, val in writes:
        table.extend((addr & 0xFF, (addr >> 8) & 0xFF, val & 0xFF))
    assert len(table) <= 0xFA - (TABLE_OFF & 0xFF)

    return bytes(code), bytes(table), nmi_addr


def build_multi_rom(
    mapper,
    writes,
    *,
    submapper=0,
    battery=False,
    prg_kib=128,
    chr_kib=64,
    prg_ram_shift=0,
    chr_ram_shift=0,
    use_ines1=False,
    probe_low=None,
    probe_ram_none=None,
    chr_write_test=False,
    seed=1,
):
    """Build a synthetic multicart ROM with distinct 8 KiB PRG banks and 8 KiB CHR banks."""
    rng = random.Random(seed ^ (mapper * 1009) ^ (submapper * 97))
    code, table, nmi_addr = _assemble_multi_runner(
        writes,
        probe_low=probe_low,
        probe_ram_none=probe_ram_none,
        chr_write_test=chr_write_test,
    )
    n_prg8 = prg_kib // 8
    prg = bytearray()
    for b in range(n_prg8):
        bank = bytearray(rng.getrandbits(8) for _ in range(8192))
        stub = _build_bank_stub(b)
        bank[0:len(stub)] = stub
        bank[NO_CONFLICT_OFF] = 0xFF
        bank[RUNNER_OFF:RUNNER_OFF + len(code)] = code
        bank[TABLE_OFF:TABLE_OFF + len(table)] = table
        # Vectors: NMI=$nmi_addr, RESET=$FD00, IRQ=$EAEA (NOP; NOP for 8 KiB border crossing).
        bank[0x1FFA] = nmi_addr & 0xFF
        bank[0x1FFB] = (nmi_addr >> 8) & 0xFF
        bank[0x1FFC] = RUNNER_ADDR & 0xFF
        bank[0x1FFD] = (RUNNER_ADDR >> 8) & 0xFF
        bank[0x1FFE] = 0xEA
        bank[0x1FFF] = 0xEA
        prg.extend(bank)

    chr_data = bytes(rng.getrandbits(8) for _ in range(chr_kib * 1024)) if chr_kib else b""
    if use_ines1:
        flags6 = 0x02 if battery else 0x00
        return ines(bytes(prg), chr_data, mapper=mapper, flags6=flags6)
    return nes2(
        bytes(prg),
        chr_data,
        mapper=mapper,
        submapper=submapper,
        battery=battery,
        prg_ram_shift=prg_ram_shift,
        chr_ram_shift=chr_ram_shift if chr_kib == 0 else 0,
    )


# Register sequences for every admitted Board::Multi kind (Group A).
# Each entry: (name, kwargs for build_multi_rom).
MULTI_CASES = [
    # Mapper 15: all 4 PRG modes (0=Wide, 1=Last, 2=Page 8K, 3=Twice), mirroring (bit 6), CHR protect.
    ("M15", dict(
        mapper=15, battery=False, chr_kib=0, chr_ram_shift=7, chr_write_test=True,
        writes=[(0x8000, 0x02), (0x8001, 0x41), (0x8002, 0x83), (0x8003, 0x05),
                (0x8001, 0x00), (0x8002, 0xC4)],
    )),
    ("M15Open", dict(
        mapper=15, battery=True, chr_kib=0, chr_ram_shift=7, chr_write_test=True,
        writes=[(0x8000, 0x04), (0x8001, 0x42), (0x8002, 0x81), (0x8003, 0x03)],
    )),
    # Mapper 41: $6000-$67FF outer latch (PRG + CHR high + mirroring + enable) and $8000-$FFFF inner CHR.
    ("M41", dict(
        mapper=41, chr_kib=64,
        writes=[(0x6005, 0x00), (0xFCFF, 0x01), (0x6026, 0x00), (0xFCFF, 0x02),
                (0x6003, 0x00), (0xFCFF, 0x03), (0x6024, 0x00), (0xFCFF, 0x00)],
    )),
    # Mapper 46: $6000-$7FFF outer PRG/CHR and $8000-$FFFF inner PRG/CHR.
    ("M46", dict(
        mapper=46, chr_kib=64,
        writes=[(0x6000, 0x11), (0x8000, 0x21), (0x6000, 0x32), (0x8000, 0x50)],
    )),
    # Mapper 57: $8000 (A11=0) and $8800 (A11=1) PRG/CHR/mirroring/layout.
    ("M57", dict(
        mapper=57, chr_kib=64,
        writes=[(0x8000, 0x01), (0x8800, 0x28), (0x8000, 0x82), (0x8800, 0x55),
                (0x8000, 0x43), (0x8800, 0x60)],
    )),
    # Mapper 58: address lines select PRG, CHR, Wide/Twice (A6), mirroring (A7).
    ("M58", dict(
        mapper=58, chr_kib=64,
        writes=[(0x8001, 0x00), (0x804A, 0x00), (0x808D, 0x00), (0x80D3, 0x00)],
    )),
    # Mapper 59: address lines + A8 jumper mode (NONE fallback via RAM trampoline).
    ("M59", dict(
        mapper=59, chr_kib=64,
        writes=[(0x8011, 0x00), (0x80A2, 0x00), (0x803B, 0x00), (0x80C4, 0x00)],
        probe_ram_none=(0x8100, 0x00, 0x8123, 0x8021, 0x00),
    )),
    # Mapper 60: fixed 16 KiB Twice + 8 KiB CHR (reset-based multicart).
    ("M60", dict(
        mapper=60, prg_kib=64, chr_kib=32,
        writes=[(0x8000, 0x00), (0xC000, 0x00)],
    )),
    # Mapper 61 (submappers 0 and 1): address-latched PRG/CHR/Wide-Twice/mirroring.
    ("M61", dict(
        mapper=61, submapper=0, chr_kib=64,
        writes=[(0x8102, 0x00), (0x8391, 0x00), (0x8523, 0x00), (0x87B4, 0x00)],
    )),
    ("M61Wide", dict(
        mapper=61, submapper=1, chr_kib=64,
        writes=[(0x8102, 0x00), (0x83D1, 0x00), (0x8563, 0x00), (0x87F4, 0x00)],
    )),
    # Mapper 62: PRG from A8-A13 + A6, CHR from A0-A4 + D0-D1, Wide/Twice (A5), mirroring (A7).
    ("M62", dict(
        mapper=62, chr_kib=64,
        writes=[(0x8101, 0x02), (0x82A3, 0x01), (0x8345, 0x03), (0x84E7, 0x00)],
    )),
    # Mapper 143: fixed 32 KiB + protection read port at $4100-$5FFF (hollow == false).
    ("M143", dict(
        mapper=143, prg_kib=32, chr_kib=8,
        writes=[(0x8000, 0x00)],
        probe_low=(0x4105, False),
    )),
    # Mapper 177: 32 KiB PRG, mirroring (bit 5), banked 32 KiB PRG RAM (bits 6-7).
    ("M177", dict(
        mapper=177, chr_kib=0, prg_ram_shift=9, chr_ram_shift=7,
        writes=[(0x8000, 0x01), (0x8000, 0x62), (0x8000, 0xA3), (0x8000, 0xC0)],
        probe_low=(0x6123, True),
    )),
    # Mapper 178: $4800-$4803 registers (mode/mirroring, PRG low, PRG high, RAM bank).
    ("M178", dict(
        mapper=178, chr_kib=0, prg_ram_shift=9, chr_ram_shift=7,
        writes=[(0x4801, 0x02), (0x4800, 0x01), (0x4803, 0x01), (0x4800, 0x02),
                (0x4801, 0x03), (0x4800, 0x05), (0x4803, 0x02), (0x4800, 0x06)],
        probe_low=(0x6234, True),
    )),
    # Mapper 188: internal ROM (bit 4 set) vs absent expansion ROM (bit 4 clear, NONE fallback) + $6000 read.
    ("M188", dict(
        mapper=188, chr_kib=0, chr_ram_shift=7,
        writes=[(0xFCFF, 0x11), (0xFCFF, 0x33), (0xFCFF, 0x02), (0xFCFF, 0x15)],
        probe_low=(0x6000, False),
    )),
    # Mapper 200 (submappers 0 and 1): 16 KiB Twice + 8 KiB CHR + mirroring.
    ("M200", dict(
        mapper=200, submapper=0, chr_kib=64,
        writes=[(0x8001, 0x00), (0x800A, 0x00), (0x8005, 0x00), (0x800F, 0x00)],
    )),
    ("M200Small", dict(
        mapper=200, submapper=1, chr_kib=64,
        writes=[(0x8001, 0x00), (0x8006, 0x00), (0x8003, 0x00), (0x8004, 0x00)],
    )),
    # Mapper 201: 32 KiB PRG + 8 KiB CHR on address lines.
    ("M201", dict(
        mapper=201, chr_kib=64,
        writes=[(0x8001, 0x00), (0x8002, 0x00), (0x8003, 0x00), (0x8000, 0x00)],
    )),
    # Mapper 202: PRG/CHR/Wide-Twice (A0&A3)/mirroring (A0).
    ("M202", dict(
        mapper=202, chr_kib=64,
        writes=[(0x8002, 0x00), (0x8009, 0x00), (0x8005, 0x00), (0x800B, 0x00)],
    )),
    # Mapper 203: 16 KiB Twice (D2-D7) + 8 KiB CHR (D0-D1).
    ("M203", dict(
        mapper=203, chr_kib=32,
        writes=[(0x8000, 0x05), (0x8000, 0x0E), (0x8000, 0x13), (0x8000, 0x1C)],
    )),
    # Mapper 212: $8000-$BFFF Twice vs $C000-$FFFF Wide + $6000-$7FFF dip switches.
    ("M212", dict(
        mapper=212, chr_kib=64,
        writes=[(0x8001, 0x00), (0xC00A, 0x00), (0x800D, 0x00), (0xC004, 0x00)],
        probe_low=(0x6010, False),
    )),
    # Mapper 221: $8000-$BFFF outer + $C000-$FFFF inner + CHR RAM protection (bit 3).
    ("M221", dict(
        mapper=221, chr_kib=0, chr_ram_shift=7, chr_write_test=True,
        writes=[(0x8004, 0x00), (0xC001, 0x00), (0x8007, 0x00), (0xC00A, 0x00),
                (0x8107, 0x00), (0xC003, 0x00)],
    )),
    # Mapper 225: PRG/CHR/mirroring/layout + 4-nibble RAM at $5800-$5803 (hollow == false).
    ("M225", dict(
        mapper=225, chr_kib=64,
        writes=[(0x8041, 0x00), (0xB082, 0x00), (0xA143, 0x00), (0x90C4, 0x00)],
        probe_low=(0x5802, True),
    )),
    # Mapper 226: even/odd address registers, Wide/Twice, mirroring.
    ("M226", dict(
        mapper=226, chr_kib=0, chr_ram_shift=7,
        writes=[(0x8000, 0x02), (0x8001, 0x00), (0x8000, 0x63), (0x8000, 0x25)],
    )),
    # Mapper 227: iNES 1.0 (CHR protect), NES 2.0 sub 0 (open), sub 1 (solder pads NONE), sub 2 (low).
    ("M227", dict(
        mapper=227, use_ines1=True, chr_kib=0, chr_write_test=True,
        writes=[(0x8004, 0x00), (0x8087, 0x00), (0x8209, 0x00), (0x808E, 0x00)],
    )),
    ("M227Open", dict(
        mapper=227, submapper=0, chr_kib=0, chr_ram_shift=7, chr_write_test=True,
        writes=[(0x8004, 0x00), (0x8087, 0x00), (0x8209, 0x00), (0x808E, 0x00)],
    )),
    ("M227Pads", dict(
        mapper=227, submapper=1, chr_kib=0, chr_ram_shift=7, chr_write_test=True,
        writes=[(0x8004, 0x00), (0x8087, 0x00), (0x8209, 0x00)],
        probe_ram_none=(0x8404, 0x00, 0x8123, 0x8004, 0x00),
    )),
    ("M227Low", dict(
        mapper=227, submapper=2, chr_kib=0, chr_ram_shift=7, chr_write_test=True,
        writes=[(0x8004, 0x00), (0x8087, 0x00), (0x8105, 0x00), (0x8209, 0x00)],
    )),
    # Mapper 228: chips 0, 1, 2 (absent -> NONE via RAM trampoline), 3 + CHR + mirroring.
    ("M228", dict(
        mapper=228, chr_kib=64,
        writes=[(0x8041, 0x01), (0x8862, 0x02), (0xB883, 0x03), (0xA024, 0x00)],
        probe_ram_none=(0x9000, 0x00, 0x8123, 0x8041, 0x01),
    )),
    # Mapper 229: bank 0 Wide vs non-zero Twice + CHR + mirroring (A5).
    ("M229", dict(
        mapper=229, chr_kib=64,
        writes=[(0x8000, 0x00), (0x8023, 0x00), (0x8005, 0x00), (0x8027, 0x00)],
    )),
    # Mapper 230: chip 0 Last layout + mirroring.
    ("M230", dict(
        mapper=230, chr_kib=0, chr_ram_shift=7,
        writes=[(0x8000, 0x01), (0x8000, 0x42), (0x8000, 0x03), (0x8000, 0x64)],
    )),
    # Mapper 231: Pair layout + mirroring (A7).
    ("M231", dict(
        mapper=231, chr_kib=0, chr_ram_shift=7,
        writes=[(0x8002, 0x00), (0x80A3, 0x00), (0x8024, 0x00), (0x8086, 0x00)],
    )),
    # Mapper 242: non-battery (pads + CHR protect), battery (open), >512 KiB (M242Two + pads).
    ("M242", dict(
        mapper=242, battery=False, chr_kib=0, chr_ram_shift=7, chr_write_test=True,
        writes=[(0x8004, 0x00), (0x8087, 0x00), (0x8209, 0x00)],
        probe_ram_none=(0x8104, 0x00, 0x8123, 0x8004, 0x00),
    )),
    ("M242Open", dict(
        mapper=242, battery=True, chr_kib=0, chr_ram_shift=7, chr_write_test=True,
        writes=[(0x8004, 0x00), (0x8087, 0x00), (0x8209, 0x00), (0x808E, 0x00)],
    )),
    ("M242Two", dict(
        mapper=242, prg_kib=640, chr_kib=0, chr_ram_shift=7, chr_write_test=True,
        writes=[(0x8004, 0x00), (0x8487, 0x00), (0x8609, 0x00)],
        probe_ram_none=(0x8104, 0x00, 0x8123, 0x8404, 0x00),
    )),
    # Mapper 290: PRG + CHR + Wide/Twice (A7) + mirroring (A10).
    ("M290", dict(
        mapper=290, chr_kib=64,
        writes=[(0x8041, 0x00), (0x84A2, 0x00), (0x88C3, 0x00), (0x8C24, 0x00)],
    )),
]


def build_rambo_rom(mapper):
    """Build a synthetic RAMBO-1 (mapper 64 or 158) ROM with 128 KiB PRG and 128 KiB CHR.

    Exercises:
    - distinct bytes in all 16 PRG banks (8 KiB each) and all 128 CHR banks (1 KiB each);
    - PRG layout bit P ($8000 bit 6), 1 KiB CHR mode K (bit 5), CHR invert C (bit 7);
    - 8 KiB border crossings ($9FFE->$A000, $BFFE->$C000, $DFFE->$E000) and indexed page-cross reads;
    - mid-picture PRG, CHR, and mirroring (M64 $A000; M158 CHR bit 7 -> CIRAM A10) writes;
    - IRQ counter in BOTH CPU-cycle mode ($C001=1) and PPU-A12 mode ($C001=0), with IRQ ON and OFF.
    """
    prg_banks = 16
    chr_banks_1k = 128
    prg = bytearray(prg_banks * 0x2000)

    # Fill banks 0..14 with distinct bank-tagged code/data + border-crossing stubs.
    for b in range(prg_banks - 1):
        base = b * 0x2000
        for off in range(0x2000):
            prg[base + off] = (b * 29 + (off >> 5) * 7 + (off & 0x1F) * 3 + 0x11) & 0xFF
        # Offset 0x0000: bank-unique stub (entered by falling across an 8 KiB border).
        stub = bytes([
            0xA9, (b * 13 + 5) & 0xFF,  # LDA #tag
            0x45, 0x10,                  # EOR $10
            0x85, 0x10,                  # STA $10
            0x60,                        # RTS
        ])
        prg[base:base + len(stub)] = stub
        # Offset 0x1FFE..0x1FFF: NOP; NOP so JSR $9FFE/$BFFE/$DFFE crosses into the next 8 KiB bank.
        prg[base + 0x1FFE] = 0xEA
        prg[base + 0x1FFF] = 0xEA

    # Bank 15 ($E000-$FFFF, fixed last bank since RAMBO-1 fixes slot 3 to $1F -> 15 mod 16).
    last_base = (prg_banks - 1) * 0x2000
    for off in range(0x2000):
        prg[last_base + off] = (0xA5 ^ (off & 0xFF)) & 0xFF

    # $E000: target when JSR $DFFE falls across the $DFFF->$E000 border.
    e000_stub = bytes([0xA9, 0x5A, 0x45, 0x10, 0x85, 0x10, 0x60])
    prg[last_base:last_base + len(e000_stub)] = e000_stub

    reset_addr = 0xE100
    nmi_addr = 0xE600
    irq_addr = 0xE700

    def make_emitter(origin):
        buf = bytearray()

        def pc():
            return origin + len(buf)

        def emit(*bs):
            buf.extend(bs)

        def sta_abs(addr, val):
            emit(0xA9, val & 0xFF, 0x8D, addr & 0xFF, (addr >> 8) & 0xFF)

        def reg(sel, val):
            sta_abs(0x8000, sel)
            sta_abs(0x8001, val)

        def branch_back(op, target):
            rel = target - (pc() + 2)
            assert -128 <= rel < 0, rel
            emit(op, rel & 0xFF)

        return buf, pc, emit, sta_abs, reg, branch_back

    # ---- RESET ($E100) ----
    code, pc, emit, sta_abs, reg, branch_back = make_emitter(reset_addr)
    emit(0x78, 0xD8, 0xA2, 0xFF, 0x9A)          # SEI; CLD; LDX #$FF; TXS
    sta_abs(0x2000, 0x00)
    sta_abs(0x2001, 0x00)
    sta_abs(0x4017, 0x40)                       # disable APU frame IRQ
    sta_abs(0xE000, 0x00)                       # ack power-on RAMBO-1 IRQ (irq_pending=true at power-on)
    # $10=checksum, $11=frame, $12=irq_count, $13=nmi_flag
    emit(0xA9, 0x00, 0x85, 0x10, 0x85, 0x11, 0x85, 0x12, 0x85, 0x13)

    # Enable APU pulse 1 so checksum/IRQ count drives audible output.
    sta_abs(0x4015, 0x01)
    sta_abs(0x4000, 0xBF)
    sta_abs(0x4001, 0x08)
    sta_abs(0x4002, 0x40)
    sta_abs(0x4003, 0x08)

    # Wait 2 vblanks.
    emit(0x2C, 0x02, 0x20)
    for _ in range(2):
        lbl = pc()
        emit(0x2C, 0x02, 0x20)
        branch_back(0x10, lbl)

    # Initialize PRG banks (R6=1, R7=2, R15=3) and CHR banks.
    reg(6, 1)
    reg(7, 2)
    reg(15, 3)
    reg(0, 0x04)
    reg(1, 0x86 if mapper == 158 else 0x06)
    reg(2, 0x08)
    reg(3, 0x89 if mapper == 158 else 0x09)
    reg(4, 0x0A)
    reg(5, 0x0B)
    reg(8, 0x05)
    reg(9, 0x07)

    # Write palette ($3F00..$3F1F).
    emit(0x2C, 0x02, 0x20)
    sta_abs(0x2006, 0x3F)
    sta_abs(0x2006, 0x00)
    pal = [
        0x0F, 0x16, 0x2A, 0x30,  0x0F, 0x11, 0x21, 0x31,
        0x0F, 0x07, 0x17, 0x27,  0x0F, 0x09, 0x19, 0x29,
        0x0F, 0x15, 0x25, 0x35,  0x0F, 0x12, 0x22, 0x32,
        0x0F, 0x18, 0x28, 0x38,  0x0F, 0x1C, 0x2C, 0x3C,
    ]
    for c in pal:
        sta_abs(0x2007, c)

    # Fill nametables ($2000, $2400, $2800) with distinct patterns so mirroring flips show.
    for hi, seed in ((0x20, 0x01), (0x24, 0x21), (0x28, 0x41)):
        sta_abs(0x2006, hi)
        sta_abs(0x2006, 0x00)
        emit(0xA0, 0x04, 0xA2, 0x00)            # LDY #4; LDX #0
        nt_loop = pc()
        emit(0x8A, 0x49, seed, 0x29, 0x3F, 0x8D, 0x07, 0x20, 0xE8)  # TXA; EOR#seed; AND#$3F; STA$2007; INX
        branch_back(0xD0, nt_loop)
        emit(0x88)                              # DEY
        branch_back(0xD0, nt_loop)

    # Populate OAM via $2003/$2004: 8 visible sprites spread across scanlines so A12 rises each line.
    sta_abs(0x2003, 0x00)
    for i in range(8):
        for v in (16 + i * 24, (i * 5 + 3) & 0x3F, i & 0x03, 24 + i * 28):
            sta_abs(0x2004, v)
    emit(0xA2, 224, 0xA9, 0xFE)                 # LDX #224; LDA #$FE (hide remaining 56 sprites)
    oam_hide = pc()
    emit(0x8D, 0x04, 0x20, 0xCA)                # STA $2004; DEX
    branch_back(0xD0, oam_hide)

    # Enable NMI, BG at $0000, 8x8 sprites at $1000 ($2000 = 0x88) so PPU A12 rises on sprite fetches.
    sta_abs(0x2005, 0x00)
    sta_abs(0x2005, 0x00)
    sta_abs(0x2000, 0x88)
    sta_abs(0x2001, 0x1E)
    emit(0x58)                                  # CLI

    # Main loop: wait for NMI, delay into visible picture, cross 8 KiB borders, bankswitch mid-frame.
    main_loop = pc()
    wait_nmi = pc()
    emit(0xA5, 0x13)                            # LDA $13
    branch_back(0xF0, wait_nmi)                 # BEQ wait_nmi
    emit(0xA9, 0x00, 0x85, 0x13)                # STA $13

    # Delay ~2600 cycles (~23 scanlines) into visible rendering.
    emit(0xA0, 0x04)                            # LDY #4
    d_outer = pc()
    emit(0xA2, 0x78)                            # LDX #120
    d_inner = pc()
    emit(0xCA)                                  # DEX
    branch_back(0xD0, d_inner)
    emit(0x88)                                  # DEY
    branch_back(0xD0, d_outer)

    # Cross all three 8 KiB borders: $9FFE->$A000, $BFFE->$C000, $DFFE->$E000.
    emit(0x20, 0xFE, 0x9F)                      # JSR $9FFE
    emit(0x20, 0xFE, 0xBF)                      # JSR $BFFE
    emit(0x20, 0xFE, 0xDF)                      # JSR $DFFE

    # Page-crossing indexed reads across PRG ROM banks (tests cart::apart::read too).
    emit(0xA2, 0x05)                            # LDX #5
    emit(0xBD, 0xFE, 0x80, 0x45, 0x10)          # LDA $80FE,X; EOR $10
    emit(0x5D, 0xFE, 0xA0)                      # EOR $A0FE,X
    emit(0x5D, 0xFE, 0xC0)                      # EOR $C0FE,X
    emit(0x85, 0x10)                            # STA $10

    # Mid-picture PRG layout P (bit 6), K (bit 5), and R6 bank switch.
    emit(0xA5, 0x11, 0x29, 0x03)                # LDA $11; AND #3
    emit(0x0A, 0x0A, 0x0A, 0x0A, 0x0A)          # 5x ASL A -> bits 5..6
    emit(0x09, 0x06, 0x8D, 0x00, 0x80)          # ORA #6; STA $8000 (select R6 + P/K)
    emit(0xA5, 0x11, 0x18, 0x69, 0x03, 0x29, 0x0E, 0x8D, 0x01, 0x80)  # R6 = (frame+3)&0x0E

    # Mid-picture mirroring ($A000) and CHR bank R0 (and bit 7 -> CIRAM A10 on M158).
    emit(0xA5, 0x11, 0x29, 0x01, 0x8D, 0x00, 0xA0)  # STA $A000
    emit(0xA5, 0x11, 0x29, 0x04)                # LDA $11; AND #4 -> bit 2
    emit(0x0A, 0x0A, 0x0A, 0x0A, 0x0A)          # ASL x5 -> bit 7 (CHR invert C)
    emit(0x8D, 0x00, 0x80)                      # STA $8000 (select R0 + C)
    emit(0xA5, 0x11, 0x0A, 0x0A, 0x0A, 0x0A)    # (frame << 4)
    emit(0x49, 0x80 if mapper == 158 else 0x10) # EOR #$80 / #$10
    emit(0x8D, 0x01, 0x80)                      # STA $8001

    # Cross borders again under the updated PRG layout and bank.
    emit(0x20, 0xFE, 0x9F)                      # JSR $9FFE
    emit(0x20, 0xFE, 0xBF)                      # JSR $BFFE

    # Feed checksum + IRQ count into APU pulse 1 timer low byte.
    emit(0xA5, 0x10, 0x45, 0x12, 0x09, 0x20, 0x8D, 0x02, 0x40)
    emit(0x4C, main_loop & 0xFF, (main_loop >> 8) & 0xFF)

    assert len(code) <= 0x500, f"RAMBO reset code too big: {len(code)}"
    prg[last_base + (reset_addr - 0xE000):last_base + (reset_addr - 0xE000) + len(code)] = code

    # ---- NMI ($E600): configure counter mode & IRQ enable per (frame & 3) ----
    # 4 modes:
    #   0: CPU-cycle mode ($C001=1), IRQ ON  ($E001), latch=200 (fires mid-picture)
    #   1: CPU-cycle mode ($C001=1), IRQ OFF ($E000), latch=20  (expires with IRQ off)
    #   2: PPU-A12 mode   ($C001=0), IRQ ON  ($E001), latch=36  (fires mid-picture on A12)
    #   3: PPU-A12 mode   ($C001=0), IRQ OFF ($E000), latch=8   (expires in A12 mode with IRQ off)
    tbl_latch = 0xE6E0
    tbl_mode = 0xE6E4
    tbl_en = 0xE6E8
    ncode, npc, nemit, nsta_abs, nreg, _ = make_emitter(nmi_addr)
    nemit(0x48, 0x8A, 0x48)                     # PHA; TXA; PHA
    nemit(0xE6, 0x11)                           # INC $11 (frame)
    nemit(0xA9, 0x01, 0x85, 0x13)               # $13 = 1
    nemit(0x8D, 0x00, 0xE0)                     # STA $E000 (disable & ack IRQ)

    # Update scroll from frame, irq_count, and checksum so frame hashes vary visibly.
    nemit(0x2C, 0x02, 0x20)                     # BIT $2002
    nemit(0xA5, 0x11, 0x0A, 0x0A, 0x45, 0x12, 0x8D, 0x05, 0x20)
    nemit(0xA5, 0x10, 0x29, 0x3F, 0x8D, 0x05, 0x20)

    # Rotate PRG banks R6, R7, R15 within 0..14.
    nsta_abs(0x8000, 0x06)
    nemit(0xA5, 0x11, 0x29, 0x07, 0x8D, 0x01, 0x80)
    nsta_abs(0x8000, 0x07)
    nemit(0xA5, 0x11, 0x18, 0x69, 0x05, 0x29, 0x07, 0x09, 0x08, 0x29, 0x0E, 0x8D, 0x01, 0x80)
    nsta_abs(0x8000, 0x0F)
    nemit(0xA5, 0x11, 0x18, 0x69, 0x09, 0x29, 0x0E, 0x8D, 0x01, 0x80)

    # Program latch, clock mode, and IRQ enable from 4-entry tables.
    nemit(0xA5, 0x11, 0x29, 0x03, 0xAA)         # LDA $11; AND #3; TAX
    nemit(0xBD, tbl_latch & 0xFF, tbl_latch >> 8, 0x8D, 0x00, 0xC0)  # LDA tbl_latch,X; STA $C000
    nemit(0xBD, tbl_mode & 0xFF, tbl_mode >> 8, 0x8D, 0x01, 0xC0)    # LDA tbl_mode,X; STA $C001
    nemit(0xBD, tbl_en & 0xFF, tbl_en >> 8)     # LDA tbl_en,X
    nemit(0xF0, 0x03)                           # BEQ +3 (skip STA $E001)
    nemit(0x8D, 0x01, 0xE0)                     # STA $E001 (enable IRQ)
    nemit(0x68, 0xAA, 0x68, 0x40)               # PLA; TAX; PLA; RTI

    assert nmi_addr + len(ncode) <= tbl_latch, f"NMI overlapped tables: {len(ncode)}"
    prg[last_base + (nmi_addr - 0xE000):last_base + (nmi_addr - 0xE000) + len(ncode)] = ncode
    prg[last_base + (tbl_latch - 0xE000):last_base + (tbl_latch - 0xE000) + 4] = bytes([200, 20, 36, 8])
    prg[last_base + (tbl_mode - 0xE000):last_base + (tbl_mode - 0xE000) + 4] = bytes([1, 1, 0, 0])
    prg[last_base + (tbl_en - 0xE000):last_base + (tbl_en - 0xE000) + 4] = bytes([1, 0, 1, 0])

    # ---- IRQ ($E700): ack, switch CHR & mirroring mid-picture, bump $12, re-arm once ----
    qcode, _, qemit, qsta_abs, _, _ = make_emitter(irq_addr)
    qemit(0x48)                                 # PHA
    qemit(0x8D, 0x00, 0xE0)                     # STA $E000 (ack & disable)
    qemit(0xE6, 0x12)                           # INC $12
    qsta_abs(0x8000, 0x02)                      # select R2
    qemit(0xA5, 0x12, 0x0A, 0x0A)               # LDA $12; ASL; ASL
    qemit(0x49, 0x85 if mapper == 158 else 0x15)
    qemit(0x8D, 0x01, 0x80)                     # STA $8001 (CHR & M158 nametable split)
    qemit(0xA5, 0x12, 0x29, 0x01, 0x8D, 0x00, 0xA0)  # STA $A000 (M64 mirroring split)
    # On odd IRQ count, re-arm once in A12 mode with latch=24 for a second split.
    qemit(0xA5, 0x12, 0x29, 0x01)
    qemit(0xF0, 0x0D)                           # BEQ +13 (skip 13 bytes below)
    qsta_abs(0xC000, 24)                        # 5 bytes
    qsta_abs(0xC001, 0x00)                      # 5 bytes
    qemit(0x8D, 0x01, 0xE0)                     # 3 bytes (total 13)
    qemit(0x68, 0x40)                           # PLA; RTI
    prg[last_base + (irq_addr - 0xE000):last_base + (irq_addr - 0xE000) + len(qcode)] = qcode

    # Vectors ($FFFA-$FFFF).
    prg[last_base + 0x1FFA:last_base + 0x2000] = struct.pack("<HHH", nmi_addr, reset_addr, irq_addr)

    # Distinct 1 KiB CHR ROM banks (128 KiB).
    chr_rom = bytearray(chr_banks_1k * 0x400)
    for b in range(chr_banks_1k):
        base = b * 0x400
        for t in range(64):
            for row in range(8):
                chr_rom[base + t * 16 + row] = ((b * 7 + t * 3 + row * 17 + 0x55) & 0xFF)
                chr_rom[base + t * 16 + 8 + row] = ((b * 13 + t * 5 + row * 11 + 0xAA) & 0xFF)

    return nes2(bytes(prg), bytes(chr_rom), mapper=mapper)


MMC3X_IRQ_OFF = 0x1C80
MMC3X_IRQ_ADDR = 0xE000 + MMC3X_IRQ_OFF  # $FC80


def build_mmc3x_rom(
    mapper,
    writes,
    *,
    submapper=0,
    prg_kib=128,
    chr_kib=128,
    prg_ram_shift=7,
    chr_ram_shift=0,
    irq_ack=0xE000,
    probe_low=None,
    chr_write_test=False,
    seed=11,
):
    """Build a synthetic Mmc3x ROM with distinct 8 KiB PRG banks and 1 KiB CHR banks.

    Every 8 KiB bank holds the shared runner at $FD00, the IRQ handler at $FC80, and
    `BIT $FC80` ($2C $80 $FC) at $1FFD..$1FFF so both $FFFE-$FFFF is a valid IRQ vector
    and `JSR $9FFD`/`$BFFD`/`$DFFD` walks directly across each 8 KiB border into the next
    bank's stub at offset $0000.

    `writes` is a list of `(addr, val)` register writes (up to 64 entries). Every frame applies
    2 entries in VBlank and 2 entries mid-picture.
    """
    assert 2 <= len(writes) <= 64
    rng = random.Random(seed ^ (mapper * 1009) ^ (submapper * 97))
    code = bytearray()

    def pc():
        return RUNNER_ADDR + len(code)

    def emit(*bs):
        code.extend(bs)

    def emit_sta(addr, val):
        emit(0xA9, val & 0xFF, 0x8D, addr & 0xFF, (addr >> 8) & 0xFF)

    def emit_branch_back(opcode, target):
        rel = target - (pc() + 2)
        assert -128 <= rel < 0, rel
        emit(opcode, rel & 0xFF)

    # ---- RESET ($FD00) ----
    emit(0x78, 0xD8, 0xA2, 0xFF, 0x9A)          # SEI; CLD; LDX #$FF; TXS
    emit_sta(0x2000, 0x00)
    emit_sta(0x2001, 0x00)
    emit_sta(0x4017, 0x40)                      # disable APU frame IRQ
    emit_sta(0x4015, 0x0F)                      # enable APU channels for WAV comparison
    emit_sta(0x4000, 0xBF); emit_sta(0x4002, 0x42); emit_sta(0x4003, 0x08)

    # Seed zero page state: $10 = checksum, $11 = table index, $12 = nmi_flag, $13 = irq_count.
    emit(0xA9, 0x5A, 0x85, 0x10)
    emit(0xA9, 0x00, 0x85, 0x11, 0x85, 0x12, 0x85, 0x13)

    # Wait 2 VBLs for PPU warmup.
    emit(0x2C, 0x02, 0x20)
    v1 = pc()
    emit(0x2C, 0x02, 0x20); emit_branch_back(0x10, v1)
    v2 = pc()
    emit(0x2C, 0x02, 0x20); emit_branch_back(0x10, v2)

    # Fill 1 KiB of CHR RAM at $0000 and 1 KiB at $1000 (ignored on ROM slots) + 2 KiB nametables.
    emit_sta(0x2006, 0x00); emit_sta(0x2006, 0x00)
    emit(0xA2, 0x04, 0xA0, 0x00)                # 4 * 256 = 1 KiB CHR RAM ($0000-$03FF)
    chr_loop0 = pc()
    emit(0xB9, 0x00, 0x81, 0x8D, 0x07, 0x20, 0xC8)
    emit_branch_back(0xD0, chr_loop0)
    emit(0xCA)
    emit_branch_back(0xD0, chr_loop0)

    emit_sta(0x2006, 0x10); emit_sta(0x2006, 0x00)
    emit(0xA2, 0x04, 0xA0, 0x00)                # 4 * 256 = 1 KiB CHR RAM ($1000-$13FF)
    chr_loop1 = pc()
    emit(0xB9, 0x00, 0x81, 0x8D, 0x07, 0x20, 0xC8)
    emit_branch_back(0xD0, chr_loop1)
    emit(0xCA)
    emit_branch_back(0xD0, chr_loop1)

    emit_sta(0x2006, 0x20); emit_sta(0x2006, 0x00)
    emit(0xA2, 0x08, 0xA0, 0x00)                # 2 KiB nametables ($2000-$27FF)
    nt_loop = pc()
    emit(0xB9, 0x00, 0x82, 0x8D, 0x07, 0x20, 0xC8)
    emit_branch_back(0xD0, nt_loop)
    emit(0xCA)
    emit_branch_back(0xD0, nt_loop)

    # Palettes ($3F00-$3F1F).
    emit_sta(0x2006, 0x3F); emit_sta(0x2006, 0x00)
    emit(0xA2, 0x20)
    pal_loop = pc()
    emit(0xBD, 0x40, 0x81, 0x29, 0x3F, 0x8D, 0x07, 0x20, 0xCA)
    emit_branch_back(0xD0, pal_loop)

    # OAM ($0200) + DMA.
    emit(0xA2, 0x00)
    oam_loop = pc()
    emit(0xBD, 0x00, 0x83, 0x9D, 0x00, 0x02, 0xE8)
    emit_branch_back(0xD0, oam_loop)
    emit_sta(0x4014, 0x02)

    # Turn on NMI, sprites on $1000 / BG on $0000 (regular A12 rises for MMC3 IRQ), and CLI.
    emit_sta(0x2005, 0x00); emit_sta(0x2005, 0x00)
    emit_sta(0x2000, 0x88)
    emit_sta(0x2001, 0x1E)
    emit(0x58)                                  # CLI

    # ---- Main per-frame loop ----
    main_loop = pc()
    wait_nmi = pc()
    emit(0xA5, 0x12)
    emit_branch_back(0xF0, wait_nmi)
    emit(0xA9, 0x00, 0x85, 0x12)

    # Apply 2 table writes in VBlank (e.g. bank select + bank data, or outer + inner).
    jsr_step_pos = []
    for _ in range(2):
        jsr_step_pos.append(pc())
        emit(0x20, 0x00, 0x00)                  # JSR apply_write

    # Optionally write both CHR halves ($0010 and $1010) in VBlank to exercise CHR RAM slots.
    if chr_write_test:
        emit_sta(0x2006, 0x00); emit_sta(0x2006, 0x10)
        emit(0xA5, 0x10, 0x8D, 0x07, 0x20)
        emit_sta(0x2006, 0x10); emit_sta(0x2006, 0x10)
        emit(0xA5, 0x10, 0x49, 0xA5, 0x8D, 0x07, 0x20)
        emit_sta(0x2006, 0x00); emit_sta(0x2006, 0x00)

    # Scroll depends on $10 and IRQ count $13.
    emit(0xA5, 0x10, 0x45, 0x13, 0x8D, 0x05, 0x20, 0xA9, 0x00, 0x8D, 0x05, 0x20)

    # Delay ~4,500 cycles into the visible picture (~scanline 40..60).
    emit(0xA2, 0x09)
    d_outer = pc()
    emit(0xA0, 0x60)
    d_inner = pc()
    emit(0x88)
    emit_branch_back(0xD0, d_inner)
    emit(0xCA)
    emit_branch_back(0xD0, d_outer)

    # Apply 2 table writes mid-picture!
    for _ in range(2):
        jsr_step_pos.append(pc())
        emit(0x20, 0x00, 0x00)                  # JSR apply_write

    # Cross all three 8 KiB borders ($9FFD->$A000, $BFFD->$C000, $DFFD->$E000 via
    # $FD $80 $FC = `SBC $FC80,X` sharing the RESET high byte $FD and IRQ vector $FC80!).
    emit(0xA2, 0x00)                            # LDX #0
    emit(0x20, 0xFD, 0x9F)
    emit(0x20, 0xFD, 0xBF)
    emit(0x20, 0xFD, 0xDF)

    # Sample bytes from all four 8 KiB PRG windows.
    emit(0xAD, 0x23, 0x81, 0x45, 0x10)
    emit(0x4D, 0x23, 0xA1)
    emit(0x4D, 0x23, 0xC1)
    emit(0x4D, 0x23, 0xE1, 0x85, 0x10)

    if probe_low is not None:
        lo_addr, do_write = probe_low
        if do_write:
            emit(0xA5, 0x10, 0x8D, lo_addr & 0xFF, (lo_addr >> 8) & 0xFF)
        emit(0xAD, lo_addr & 0xFF, (lo_addr >> 8) & 0xFF, 0x45, 0x10, 0x85, 0x10)

    # Feed checksum into scroll and APU pulse 1 timer low byte.
    emit(0xA5, 0x10, 0x8D, 0x05, 0x20, 0x09, 0x20, 0x8D, 0x02, 0x40)
    emit(0x4C, main_loop & 0xFF, (main_loop >> 8) & 0xFF)

    # ---- Subroutine: apply_write ----
    apply_addr = pc()
    for pos in jsr_step_pos:
        code[pos - RUNNER_ADDR + 1] = apply_addr & 0xFF
        code[pos - RUNNER_ADDR + 2] = (apply_addr >> 8) & 0xFF

    emit(0xA6, 0x11)
    emit(0xBD, TABLE_ADDR & 0xFF, (TABLE_ADDR >> 8) & 0xFF, 0x85, 0x00)
    emit(0xE8)
    emit(0xBD, TABLE_ADDR & 0xFF, (TABLE_ADDR >> 8) & 0xFF, 0x85, 0x01)
    emit(0xE8)
    emit(0xBD, TABLE_ADDR & 0xFF, (TABLE_ADDR >> 8) & 0xFF)
    emit(0xA0, 0x00, 0x91, 0x00)
    emit(0xE8, 0xE0, len(writes) * 3)
    emit(0xD0, 0x02, 0xA2, 0x00)
    emit(0x86, 0x11, 0x60)

    # ---- NMI handler ----
    nmi_addr = pc()
    emit(0xE6, 0x12, 0x40)                      # INC $12; RTI

    assert len(code) <= TABLE_OFF - RUNNER_OFF, f"mmc3x runner too large: {len(code)}"

    # ---- IRQ handler at $FC80 ----
    irq_code = bytes([
        0x48,                                   # PHA
        0x8D, irq_ack & 0xFF, irq_ack >> 8,     # STA irq_ack (ack & disable)
        0xE6, 0x13,                             # INC $13
        0xE6, 0x10,                             # INC $10
        0x68, 0x40,                             # PLA; RTI
    ])

    table = bytearray()
    for addr, val in writes:
        table.extend((addr & 0xFF, (addr >> 8) & 0xFF, val & 0xFF))
    assert len(table) <= 0xFA - (TABLE_OFF & 0xFF), f"mmc3x table too large: {len(table)}"

    n_prg8 = prg_kib // 8
    prg = bytearray()
    for b in range(n_prg8):
        bank = bytearray(rng.getrandbits(8) for _ in range(8192))
        stub = _build_bank_stub(b)
        bank[0:len(stub)] = stub
        bank[MMC3X_IRQ_OFF:MMC3X_IRQ_OFF + len(irq_code)] = irq_code
        bank[RUNNER_OFF:RUNNER_OFF + len(code)] = code
        bank[TABLE_OFF:TABLE_OFF + len(table)] = table
        bank[0x1FFA] = nmi_addr & 0xFF
        bank[0x1FFB] = (nmi_addr >> 8) & 0xFF
        bank[0x1FFC] = RUNNER_ADDR & 0xFF
        bank[0x1FFD] = (RUNNER_ADDR >> 8) & 0xFF        # $FD = `SBC abs,X`
        bank[0x1FFE] = MMC3X_IRQ_ADDR & 0xFF            # $80
        bank[0x1FFF] = (MMC3X_IRQ_ADDR >> 8) & 0xFF     # $FC
        prg.extend(bank)

    chr_data = bytes(rng.getrandbits(8) for _ in range(chr_kib * 1024)) if chr_kib else b""
    return nes2(
        bytes(prg),
        chr_data,
        mapper=mapper,
        submapper=submapper,
        prg_ram_shift=prg_ram_shift,
        chr_ram_shift=chr_ram_shift,
    )


# Standard MMC3 CHR/PRG/mirroring + scanline IRQ write block (12 writes = 3 frames).
_STD_MMC3_WRITES = [
    (0x8000, 0x00), (0x8001, 0x04),   # R0 = 4 (2 KiB CHR)
    (0x8000, 0x02), (0x8001, 0x09),   # R2 = 9 (1 KiB CHR)
    (0x8000, 0x86), (0x8001, 0x03),   # CHR invert + R6 = 3 (PRG)
    (0xA000, 0x01), (0xC000, 0x24),   # horizontal mirroring + IRQ latch 36
    (0xC001, 0x00), (0xE001, 0x00),   # IRQ reload + enable
    (0x8000, 0x05), (0x8001, 0x17),   # normal CHR + R5 = 23
]

# Every newly-tabled Mmc3xKind variant (Group C).
MMC3X_CASES = [
    # Explicitly named in Group C: 115, 189, 250.
    ("M115", dict(
        mapper=115, prg_kib=256, chr_kib=256, probe_low=(0x6002, False),
        writes=[
            (0x6001, 0x01), (0x8000, 0x00), (0x8001, 0x06), (0x6000, 0x82),
            (0xA000, 0x01), (0xC000, 0x24), (0xC001, 0x00), (0xE001, 0x00),
            (0x6001, 0x00), (0x6000, 0x00), (0x8000, 0x82), (0x8001, 0x15),
        ],
    )),
    ("M189", dict(
        mapper=189, prg_kib=128, chr_kib=128,
        writes=[
            (0x4120, 0x11), (0x8000, 0x00), (0x8001, 0x0A), (0x8000, 0x02),
            (0x8001, 0x13), (0xC000, 0x24), (0xC001, 0x00), (0xE001, 0x00),
            (0x6000, 0x22), (0xA000, 0x01), (0x8000, 0x85), (0x8001, 0x21),
        ],
    )),
    ("M250", dict(
        mapper=250, prg_kib=128, chr_kib=128, irq_ack=0xE000,
        writes=[
            (0x8000, 0x00), (0x8406, 0x00), (0x8002, 0x00), (0x8411, 0x00),
            (0xA001, 0x00), (0xC024, 0x00), (0xC400, 0x00), (0xE400, 0x00),
            (0x8086, 0x00), (0x8403, 0x00), (0x8005, 0x00), (0x841D, 0x00),
        ],
    )),
    # Outer bank & register-remapped MMC3x kinds.
    ("M44", dict(
        mapper=44, prg_kib=256, chr_kib=256,
        writes=[(0xA001, 0x01), (0x8000, 0x00), (0x8001, 0x06), (0xA001, 0x06)] + _STD_MMC3_WRITES[:8],
    )),
    ("M45", dict(
        mapper=45, prg_kib=256, chr_kib=256,
        writes=[
            (0x6000, 0x10), (0x6000, 0x04), (0x6000, 0x0F), (0x6000, 0x00),
            (0x8000, 0x00), (0x8001, 0x08), (0xC000, 0x24), (0xC001, 0x00),
            (0xE001, 0x00), (0x6001, 0x00), (0x8000, 0x82), (0x8001, 0x13),
        ],
    )),
    ("M49", dict(
        mapper=49, prg_kib=256, chr_kib=256,
        writes=[
            (0xA001, 0x80), (0x6000, 0x41), (0x8000, 0x00), (0x8001, 0x08),
            (0xC000, 0x24), (0xC001, 0x00), (0xE001, 0x00), (0x6000, 0x80),
            (0x8000, 0x82), (0x8001, 0x15), (0x6000, 0xC1), (0xA000, 0x01),
        ],
    )),
    ("M52", dict(
        mapper=52, submapper=0, prg_kib=256, chr_kib=256,
        writes=[(0xA001, 0x80), (0x6000, 0x22), (0x8000, 0x00), (0x8001, 0x0A),
                (0x6000, 0x4A), (0x8000, 0x82), (0x8001, 0x13), (0xA000, 0x01)] + _STD_MMC3_WRITES[6:10],
    )),
    # Switchable plain 8 KiB CHR RAM kinds: M52Ram, M52Wide, M245, M262, M410.
    ("M52Ram", dict(
        mapper=52, submapper=13, prg_kib=256, chr_kib=128, chr_ram_shift=7, chr_write_test=True,
        writes=[
            (0xA001, 0x80), (0x6000, 0x03), (0x8000, 0x00), (0x8001, 0x04),
            (0x6000, 0x01), (0x8000, 0x82), (0x8001, 0x09), (0xA000, 0x01),
            (0x6000, 0x07), (0xC000, 0x24), (0xC001, 0x00), (0xE001, 0x00),
        ],
    )),
    ("M52Wide", dict(
        mapper=52, submapper=14, prg_kib=256, chr_kib=128, chr_ram_shift=7, chr_write_test=True,
        writes=[
            (0xA001, 0x80), (0x6000, 0x20), (0x8000, 0x00), (0x8001, 0x04),
            (0x6000, 0x02), (0x8000, 0x82), (0x8001, 0x0D), (0xA000, 0x01),
            (0x6000, 0x24), (0xC000, 0x24), (0xC001, 0x00), (0xE001, 0x00),
        ],
    )),
    ("M245", dict(
        mapper=245, prg_kib=256, chr_kib=0, chr_ram_shift=7, chr_write_test=True,
        writes=[
            (0x8000, 0x00), (0x8001, 0x02), (0x8000, 0x06), (0x8001, 0x05),
            (0xA000, 0x01), (0xC000, 0x24), (0xC001, 0x00), (0xE001, 0x00),
            (0x8000, 0x82), (0x8001, 0x00), (0x8000, 0x07), (0x8001, 0x03),
        ],
    )),
    ("M245WithRom", dict(
        mapper=245, prg_kib=128, chr_kib=16, chr_ram_shift=7, chr_write_test=True,
        writes=_STD_MMC3_WRITES,
    )),
    ("M262", dict(
        mapper=262, prg_kib=128, chr_kib=256, chr_ram_shift=7, chr_write_test=True,
        probe_low=(0x4100, False),
        writes=[
            (0x4100, 0x40), (0x8000, 0x00), (0x8001, 0x04), (0x4100, 0x0F),
            (0x8000, 0x02), (0x8001, 0x11), (0xC000, 0x24), (0xC001, 0x00),
            (0xE001, 0x00), (0x4100, 0x05), (0x8000, 0x85), (0x8001, 0x23),
        ],
    )),
    ("M410", dict(
        mapper=410, prg_kib=256, chr_kib=128, chr_ram_shift=7, chr_write_test=True,
        writes=[
            (0x6000, 0x00), (0x6000, 0x04), (0x6000, 0x4F), (0x6000, 0x00),
            (0x8000, 0x00), (0x8001, 0x06), (0x6001, 0x00), (0x8000, 0x82),
            (0x8001, 0x15), (0xC000, 0x24), (0xC001, 0x00), (0xE001, 0x00),
        ],
    )),
    # Mixed banked CHR ROM + CHR RAM kinds: M74, M191, M191Outer, M192, M194.
    ("M74", dict(
        mapper=74, prg_kib=128, chr_kib=128, chr_ram_shift=5, chr_write_test=True,
        writes=[
            (0x8000, 0x00), (0x8001, 0x08), (0x8000, 0x02), (0x8001, 0x09),
            (0x8000, 0x03), (0x8001, 0x12), (0xC000, 0x24), (0xC001, 0x00),
            (0xE001, 0x00), (0x8000, 0x80), (0x8001, 0x04), (0xA000, 0x01),
        ],
    )),
    ("M191", dict(
        mapper=191, submapper=0, prg_kib=128, chr_kib=128, chr_ram_shift=5, chr_write_test=True,
        writes=[
            (0x8000, 0x00), (0x8001, 0x80), (0x8000, 0x02), (0x8001, 0x81),
            (0x8000, 0x03), (0x8001, 0x14), (0xC000, 0x24), (0xC001, 0x00),
            (0xE001, 0x00), (0x8000, 0x82), (0x8001, 0x05), (0xA000, 0x01),
        ],
    )),
    ("M191Outer", dict(
        mapper=191, submapper=1, prg_kib=128, chr_kib=256, chr_ram_shift=5, chr_write_test=True,
        writes=[
            (0x90AA, 0x03), (0x8000, 0x00), (0x8001, 0x80), (0x8000, 0x02),
            (0x8001, 0x81), (0x90AA, 0x01), (0x8000, 0x83), (0x8001, 0x85),
            (0xC000, 0x24), (0xC001, 0x00), (0xE001, 0x00), (0xA000, 0x01),
        ],
    )),
    ("M192", dict(
        mapper=192, prg_kib=128, chr_kib=128, chr_ram_shift=6, chr_write_test=True,
        writes=[
            (0x8000, 0x00), (0x8001, 0x08), (0x8000, 0x02), (0x8001, 0x0A),
            (0x8000, 0x03), (0x8001, 0x0B), (0x8000, 0x04), (0x8001, 0x18),
            (0xC000, 0x24), (0xC001, 0x00), (0xE001, 0x00), (0xA000, 0x01),
        ],
    )),
    ("M194", dict(
        mapper=194, prg_kib=128, chr_kib=128, chr_ram_shift=5, chr_write_test=True,
        writes=[
            (0x8000, 0x00), (0x8001, 0x00), (0x8000, 0x02), (0x8001, 0x01),
            (0x8000, 0x03), (0x8001, 0x16), (0xC000, 0x24), (0xC001, 0x00),
            (0xE001, 0x00), (0x8000, 0x80), (0x8001, 0x0A), (0xA000, 0x01),
        ],
    )),
    # Remapped MMC3 registers & PRG/CHR overrides: M114, M114Other, M123, M187, M196*, M197*, M205, M254, M367, M472, M473.
    ("M114", dict(
        mapper=114, submapper=0, prg_kib=128, chr_kib=128, irq_ack=0xE000,
        writes=[
            (0xA000, 0x00), (0xC000, 0x06), (0xA000, 0x06), (0xC000, 0x13),
            (0x6000, 0x82), (0x8001, 0x01), (0xA001, 0x24), (0xC001, 0x00),
            (0xE001, 0x00), (0x6000, 0x00), (0xA000, 0x84), (0xC000, 0x03),
        ],
    )),
    ("M114Other", dict(
        mapper=114, submapper=1, prg_kib=128, chr_kib=128, irq_ack=0xE000,
        writes=[
            (0xA000, 0x00), (0x8001, 0x06), (0xA000, 0x05), (0x8001, 0x13),
            (0x6000, 0x82), (0xC000, 0x01), (0xC001, 0x24), (0xA001, 0x00),
            (0xE001, 0x00), (0x6000, 0x00), (0xA000, 0x84), (0x8001, 0x03),
        ],
    )),
    ("M123", dict(
        mapper=123, prg_kib=128, chr_kib=128,
        writes=[
            (0x5800, 0x42), (0x8000, 0x00), (0x8001, 0x08), (0x8000, 0x06),
            (0x8001, 0x15), (0x5800, 0x00), (0xA000, 0x01), (0xC000, 0x24),
            (0xC001, 0x00), (0xE001, 0x00), (0x8000, 0x82), (0x8001, 0x0D),
        ],
    )),
    ("M187", dict(
        mapper=187, prg_kib=128, chr_kib=256, probe_low=(0x5000, False),
        writes=[
            (0x5000, 0x82), (0x8000, 0x00), (0x8001, 0x06), (0x8000, 0x82),
            (0x8001, 0x15), (0x5000, 0x00), (0xA000, 0x01), (0xC000, 0x24),
            (0xC001, 0x00), (0xE001, 0x00), (0x8000, 0x05), (0x8001, 0x21),
        ],
    )),
    ("M196", dict(
        mapper=196, submapper=0, prg_kib=128, chr_kib=128,
        writes=[
            (0x8000, 0x00), (0x8002, 0x06), (0x8000, 0x82), (0x8002, 0x13),
            (0xA000, 0x01), (0xC000, 0x24), (0xC002, 0x00), (0xE002, 0x00),
            (0x6000, 0x11), (0x8000, 0x05), (0x8002, 0x1D), (0x6000, 0x22),
        ],
    )),
    ("M196A1", dict(
        mapper=196, submapper=1, prg_kib=128, chr_kib=128,
        writes=[
            (0x8000, 0x00), (0x8002, 0x08), (0x8000, 0x82), (0x8002, 0x17),
            (0xA000, 0x01), (0xC000, 0x24), (0xC002, 0x00), (0xE002, 0x00),
        ],
    )),
    ("M196A2", dict(
        mapper=196, submapper=2, prg_kib=128, chr_kib=128,
        writes=[
            (0x8000, 0x00), (0x8004, 0x08), (0x8000, 0x82), (0x8004, 0x17),
            (0xA000, 0x01), (0xC000, 0x24), (0xC004, 0x00), (0xE004, 0x00),
        ],
    )),
    ("M196Bank", dict(
        mapper=196, submapper=3, prg_kib=128, chr_kib=128,
        writes=[
            (0x6000, 0x11), (0x8000, 0x00), (0x8002, 0x06), (0x8000, 0x82),
            (0x8002, 0x13), (0x6000, 0x22), (0xC000, 0x24), (0xC002, 0x00),
            (0xE002, 0x00), (0xA000, 0x01), (0x8000, 0x05), (0x8002, 0x1D),
        ],
    )),
    ("M197", dict(mapper=197, submapper=0, prg_kib=128, chr_kib=256, writes=_STD_MMC3_WRITES)),
    ("M197High", dict(mapper=197, submapper=1, prg_kib=128, chr_kib=256, writes=_STD_MMC3_WRITES)),
    ("M197Split", dict(mapper=197, submapper=2, prg_kib=128, chr_kib=256, writes=_STD_MMC3_WRITES)),
    ("M197Outer", dict(
        mapper=197, submapper=3, prg_kib=256, chr_kib=256,
        writes=[(0xA001, 0x80), (0x6000, 0x09)] + _STD_MMC3_WRITES[:10],
    )),
    ("M205", dict(
        mapper=205, prg_kib=256, chr_kib=256,
        writes=[(0x6000, 0x01), (0x8000, 0x00), (0x8001, 0x06), (0x6000, 0x03)] + _STD_MMC3_WRITES[:8],
    )),
    ("M254", dict(
        mapper=254, prg_kib=128, chr_kib=128, probe_low=(0x6123, True),
        writes=[(0xA001, 0xA5), (0x8000, 0x00), (0x8001, 0x08), (0xA001, 0x80)] + _STD_MMC3_WRITES[4:],
    )),
    ("M367", dict(
        mapper=367, prg_kib=256, chr_kib=256,
        writes=[(0x6001, 0x00), (0x8000, 0x00), (0x8001, 0x06), (0x6003, 0x00)] + _STD_MMC3_WRITES[:8],
    )),
    ("M472", dict(
        mapper=472, prg_kib=256, chr_kib=256,
        writes=[(0x6001, 0x20), (0x8000, 0x00), (0x8001, 0x08), (0x6001, 0x36)] + _STD_MMC3_WRITES[:8],
    )),
    ("M473", dict(
        mapper=473, prg_kib=256, chr_kib=256,
        writes=[
            (0x4803, 0x03), (0x4801, 0x02), (0x4800, 0x20), (0x4803, 0x07),
            (0x4800, 0xA3), (0x8000, 0x00), (0x8001, 0x0A), (0x8000, 0x82),
            (0x8001, 0x15), (0xC000, 0x24), (0xC001, 0x00), (0xE001, 0x00),
        ],
    )),
]


# ---- Group D: UNROM 512 (30, 595) and GTROM (111) ----

FLASH_RAM = 0x0300  # Flash command / busy-poll routine copied to console RAM
NTBANK_NC_OFF = 0x15FF
NTBANK_NC_ADDR = 0xE000 + NTBANK_NC_OFF     # $F5FF
NTBANK_FLASH_OFF = 0x1600
NTBANK_FLASH_ADDR = 0xE000 + NTBANK_FLASH_OFF  # $F600
NTBANK_RUNNER_OFF = 0x1800
NTBANK_RUNNER_ADDR = 0xE000 + NTBANK_RUNNER_OFF  # $F800


def _assemble_ntbank_flash_ram(kind):
    """Assemble a small console-RAM routine at $0300 to run flash commands safely while ROM is busy/ID.

    Expects selector in A:
      0 = Software ID enter, read $8000/$8001, exit ID
      1 = Byte program $50 at bank 3 $8123, poll 10x through busy->idle, sample $8123 & $A123
      2 = 4 KiB sector erase at bank 3 $8000, poll DQ6 until idle, sample $8123 & $A123
    Mixes all reads into $10 and returns with bank 0 selected.
    """
    code = bytearray()
    base = FLASH_RAM

    def pc():
        return base + len(code)

    def emit(*bs):
        code.extend(bs)

    def emit_branch_back(op, target):
        rel = target - (pc() + 2)
        assert -128 <= rel <= 127
        emit(op, rel & 0xFF)

    # Helpers for selecting PRG bank in A:
    # - unrom512: STA $C000
    # - m595:     JSR shift5 (5 serial writes to $C000, LSB first)
    # - gtrom:    STA $5000
    shift_fixups = []

    def emit_bank(bank):
        emit(0xA9, bank)
        if kind == "unrom512":
            emit(0x8D, 0x00, 0xC0)
        elif kind == "gtrom":
            emit(0x8D, 0x00, 0x50)
        else:  # m595
            shift_fixups.append(pc() + 1)
            emit(0x20, 0x00, 0x00)

    def emit_unlock():
        if kind == "gtrom":
            emit_bank(0)
            emit(0xA9, 0xAA, 0x8D, 0x55, 0xD5)  # $D555 = $AA (chip $5555)
            emit(0xA9, 0x55, 0x8D, 0xAA, 0xAA)  # $AAAA = $55 (chip $2AAA)
        else:
            emit_bank(1)
            emit(0xA9, 0xAA, 0x8D, 0x55, 0x95)  # bank 1 $9555 = $AA (chip $5555)
            emit_bank(0)
            emit(0xA9, 0x55, 0x8D, 0xAA, 0xAA)  # bank 0 $AAAA = $55 (chip $2AAA)
            emit_bank(1)

    cmd_addr = 0xD555 if kind == "gtrom" else 0x9555

    # Dispatch on A (0, 1, 2):
    emit(0xC9, 0x00)
    b_not0 = pc()
    emit(0xD0, 0x00)
    # ---- Case 0: Software ID ----
    emit_unlock()
    emit(0xA9, 0x90, 0x8D, cmd_addr & 0xFF, cmd_addr >> 8)
    emit(0xAD, 0x00, 0x80, 0x45, 0x10)          # LDA $8000 (maker $BF); EOR $10
    emit(0x4D, 0x01, 0x80, 0x85, 0x10)          # EOR $8001 (device); STA $10
    emit(0xA9, 0xF0, 0x8D, 0x00, 0x80)          # exit Software ID
    emit_bank(0)
    emit(0x60)                                  # RTS

    # ---- Case 1: Byte program + short busy poll ----
    case1 = pc()
    code[b_not0 + 1 - base] = (case1 - (b_not0 + 2)) & 0xFF
    emit(0xC9, 0x01)
    b_not1 = pc()
    emit(0xD0, 0x00)
    emit_unlock()
    emit(0xA9, 0xA0, 0x8D, cmd_addr & 0xFF, cmd_addr >> 8)
    emit_bank(3)
    emit(0xA9, 0x50, 0x8D, 0x23, 0x81)          # program $8123 &= $50 (busy 25 cycles)
    emit(0xA2, 0x0A)                            # LDX #10
    p1_loop = pc()
    emit(0xAD, 0x23, 0x81, 0x45, 0x10, 0x85, 0x10)
    emit(0xCA)
    emit_branch_back(0xD0, p1_loop)
    emit(0xAD, 0x23, 0x81, 0x45, 0x10)          # read modified 8 KiB bank
    emit(0x4D, 0x23, 0xA1, 0x85, 0x10)          # read unmodified neighbouring 8 KiB bank
    emit_bank(0)
    emit(0x60)

    # ---- Case 2: Sector erase + full DQ6 busy poll (~32,216 cycles) ----
    case2 = pc()
    code[b_not1 + 1 - base] = (case2 - (b_not1 + 2)) & 0xFF
    emit_unlock()
    emit(0xA9, 0x80, 0x8D, cmd_addr & 0xFF, cmd_addr >> 8)
    emit_unlock()
    emit_bank(3)
    emit(0xA9, 0x30, 0x8D, 0x00, 0x80)          # erase 4 KiB sector at $8000 (busy 32,216 cycles)
    p2_loop = pc()
    emit(0xAD, 0x23, 0x81, 0x85, 0x14)          # read 1 -> $14
    emit(0xAD, 0x23, 0x81)                      # read 2 -> A (DQ6 toggles while busy)
    emit(0xC5, 0x14)                            # CMP $14
    emit_branch_back(0xD0, p2_loop)             # BNE p2_loop
    emit(0x45, 0x10, 0x4D, 0x23, 0xA1, 0x85, 0x10)
    emit_bank(0)
    emit(0x60)

    if kind == "m595":
        shift5 = pc()
        for fix in shift_fixups:
            code[fix - base] = shift5 & 0xFF
            code[fix + 1 - base] = shift5 >> 8
        emit(0xA2, 0x05)                        # LDX #5
        s_loop = pc()
        emit(0x8D, 0x00, 0xC0, 0x4A, 0xCA)      # STA $C000; LSR A; DEX
        emit_branch_back(0xD0, s_loop)
        emit(0x60)

    assert len(code) <= 0x100, f"flash ram routine too large: {len(code)}"
    return bytes(code)


def _assemble_ntbank_runner(kind, writes, *, n_chr_banks=4, n_nt_banks=1,
                            flash_ram=b"", probe_ram=False, probe_gtrom_read=False,
                            probe_3000=False, probe_bank3=False):
    """Assemble the shared runner at $FD00 for UNROM 512 (30, 595) and GTROM (111).

    Initializes distinct tiles in every CHR RAM bank and every nametable bank, then runs a frame
    loop that performs VBlank & mid-picture bank/mirroring writes, crosses all three 8 KiB borders,
    and optionally invokes the RAM flash routine on frames 2, 3, and 4.
    """
    code = bytearray()

    def pc():
        return NTBANK_RUNNER_ADDR + len(code)

    def emit(*bs):
        code.extend(bs)

    def emit_sta(addr, val):
        emit(0xA9, val & 0xFF, 0x8D, addr & 0xFF, (addr >> 8) & 0xFF)

    def emit_branch_back(op, target):
        rel = target - (pc() + 2)
        assert -128 <= rel <= 127
        emit(op, rel & 0xFF)

    # Reset sequence.
    emit(0x78, 0xD8, 0xA2, 0xFF, 0x9A)          # SEI; CLD; LDX #$FF; TXS
    emit_sta(0x2000, 0x00)
    emit_sta(0x2001, 0x00)
    for _ in range(2):
        w = pc()
        emit(0x2C, 0x02, 0x20)
        emit_branch_back(0x10, w)

    # Clear zero page $00-$1F.
    emit(0xA9, 0x00, 0xA2, 0x1F)
    z = pc()
    emit(0x95, 0x00, 0xCA)
    emit_branch_back(0x10, z)

    # Copy RAM flash routine from $F600 to $0300 if requested.
    if flash_ram:
        emit(0xA2, 0x00)
        cp = pc()
        emit(0xBD, NTBANK_FLASH_ADDR & 0xFF, NTBANK_FLASH_ADDR >> 8,
             0x9D, FLASH_RAM & 0xFF, FLASH_RAM >> 8)
        emit(0xE8, 0xE0, len(flash_ram) & 0xFF)
        emit_branch_back(0xD0, cp)

    # Fill 256 bytes at $0000 and 256 bytes at $1000 in each 8 KiB CHR RAM bank with bank-unique patterns.
    for cb in range(n_chr_banks):
        if kind == "gtrom":
            emit_sta(0x5000, (cb & 1) << 4)
        elif kind == "unrom512":
            emit_sta(NTBANK_NC_ADDR, (cb & 3) << 5)
        for hi, salt in ((0x00, 0x21 + cb * 19), (0x10, 0x57 + cb * 29)):
            emit_sta(0x2006, hi)
            emit_sta(0x2006, 0x00)
            emit(0xA2, 0x00)
            fl = pc()
            emit(0x8A, 0x49, salt & 0xFF, 0x8D, 0x07, 0x20, 0xE8)
            emit_branch_back(0xD0, fl)

    # Fill 4 nametables ($2000/$2400/$2800/$2C00, 256 bytes + attributes each) in each NT bank.
    for nb in range(n_nt_banks):
        if kind == "gtrom":
            emit_sta(0x5000, (nb & 1) << 5)
        for nt_i, nt_hi in enumerate((0x20, 0x24, 0x28, 0x2C)):
            emit_sta(0x2006, nt_hi)
            emit_sta(0x2006, 0x00)
            emit(0xA2, 0x00)
            nl = pc()
            emit(0x8A, 0x29, 0x0F, 0x18, 0x69, (nt_i * 4 + nb * 2) & 0x0F)
            emit(0x8D, 0x07, 0x20, 0xE8)
            emit_branch_back(0xD0, nl)
            # Attributes at $23C0/$27C0/$2BC0/$2FC0 (64 bytes).
            emit_sta(0x2006, nt_hi + 3)
            emit_sta(0x2006, 0xC0)
            emit(0xA9, ((nt_i * 0x55) ^ (nb * 0x33) ^ 0x1B) & 0xFF, 0xA2, 0x40)
            al = pc()
            emit(0x8D, 0x07, 0x20, 0xCA)
            emit_branch_back(0xD0, al)

    if kind == "gtrom":
        emit_sta(0x5000, 0x00)
    elif kind == "unrom512":
        emit_sta(NTBANK_NC_ADDR, 0x00)

    # Write $3020 in $3000-$3EFF nametable range if probing 4-screen / GTROM distinct $3000 slots.
    if probe_3000:
        emit_sta(0x2006, 0x30)
        emit_sta(0x2006, 0x20)
        emit_sta(0x2007, 0xA7)

    # Palettes at $3F00-$3F1F.
    emit_sta(0x2006, 0x3F)
    emit_sta(0x2006, 0x00)
    emit(0xA2, 0x00)
    pl = pc()
    emit(0x8A, 0x0A, 0x18, 0x69, 0x01, 0x29, 0x3F, 0x8D, 0x07, 0x20, 0xE8, 0xE0, 0x20)
    emit_branch_back(0xD0, pl)

    # OAM: 8 sprites via $2003/$2004.
    emit_sta(0x2003, 0x00)
    for i in range(8):
        for b in (24 + i * 20, i & 0x0F, i & 0x03, 16 + i * 24):
            emit_sta(0x2004, b)

    emit(0x2C, 0x02, 0x20)
    emit_sta(0x2005, 0x00)
    emit_sta(0x2005, 0x00)
    emit_sta(0x2000, 0x80)                      # NMI on
    emit_sta(0x2001, 0x1E)                      # BG + sprites on

    # ---- Main frame loop ----
    main_loop = pc()
    emit(0xA5, 0x12)
    wait_nmi = pc()
    emit(0xC5, 0x12)
    emit_branch_back(0xF0, wait_nmi)
    emit(0xE6, 0x13)                            # INC frame counter $13

    # Optional flash tests on frames 2 (ID), 3 (byte program), 4 (sector erase).
    if flash_ram:
        emit(0xA5, 0x13)
        emit(0xC9, 0x02)
        b_s1 = pc()
        emit(0x90, 0x00)                        # BCC skip_flash (frame < 2)
        emit(0xC9, 0x05)
        b_s2 = pc()
        emit(0xB0, 0x00)                        # BCS skip_flash (frame >= 5)
        emit(0x38, 0xE9, 0x02)                  # SEC; SBC #2 -> 0, 1, or 2
        emit(0x48)                              # PHA
        emit_sta(0x2000, 0x00)                  # disable NMI while flash chip is busy/ID
        emit(0x68)                              # PLA
        emit(0x20, FLASH_RAM & 0xFF, FLASH_RAM >> 8)
        emit(0x2C, 0x02, 0x20)
        emit_sta(0x2000, 0x80)                  # re-enable NMI
        skip_flash = pc()
        code[b_s1 + 1 - NTBANK_RUNNER_ADDR] = (skip_flash - (b_s1 + 2)) & 0xFF
        code[b_s2 + 1 - NTBANK_RUNNER_ADDR] = (skip_flash - (b_s2 + 2)) & 0xFF

    # VBlank: apply one table write.
    jsr_apply = []
    jsr_apply.append(pc())
    emit(0x20, 0x00, 0x00)

    # Probe $3020 via PPUDATA read if requested.
    if probe_3000:
        emit_sta(0x2006, 0x30)
        emit_sta(0x2006, 0x20)
        emit(0xAD, 0x07, 0x20)                  # dummy buffered read
        emit(0xAD, 0x07, 0x20, 0x45, 0x10, 0x85, 0x10)
        emit_sta(0x2006, 0x00)
        emit_sta(0x2006, 0x00)

    emit(0xA5, 0x10, 0x8D, 0x05, 0x20, 0xA9, 0x00, 0x8D, 0x05, 0x20)

    # Delay ~4,500 cycles into visible picture.
    emit(0xA2, 0x09)
    d_out = pc()
    emit(0xA0, 0x60)
    d_in = pc()
    emit(0x88)
    emit_branch_back(0xD0, d_in)
    emit(0xCA)
    emit_branch_back(0xD0, d_out)

    # Mid-picture bank / CHR / mirroring write!
    jsr_apply.append(pc())
    emit(0x20, 0x00, 0x00)

    # Cross all three 8 KiB borders ($9FFE->$A000, $BFFE->$C000, $DFFE->$E000).
    emit(0x20, 0xFE, 0x9F)
    emit(0x20, 0xFE, 0xBF)
    emit(0x20, 0xFE, 0xDF)

    # Sample bytes from all four 8 KiB windows.
    emit(0xAD, 0x23, 0x81, 0x45, 0x10)
    emit(0x4D, 0x23, 0xA1)
    emit(0x4D, 0x23, 0xC1)
    emit(0x4D, 0x23, 0xE1, 0x85, 0x10)

    # On flash tests, also sample bank 3 ($8123 = modified/erased NONE slot, $A123 = unmodified fast slot)
    # directly from ROM execution.
    if probe_bank3:
        if kind == "gtrom":
            emit_sta(0x5000, 0x03)
            emit(0xAD, 0x23, 0x81, 0x45, 0x10)
            emit(0x4D, 0x23, 0xA1, 0x85, 0x10)
            emit_sta(0x5000, 0x00)
        elif kind == "unrom512":
            emit_sta(0xC000, 0x03)
            emit(0xAD, 0x23, 0x81, 0x45, 0x10)
            emit(0x4D, 0x23, 0xA1, 0x85, 0x10)
            emit_sta(0xC000, 0x00)

    # Mapper 595 PRG RAM write + read at $6123 and $7123.
    if probe_ram:
        emit(0xA5, 0x10, 0x8D, 0x23, 0x61, 0x49, 0x5A, 0x8D, 0x23, 0x71)
        emit(0xAD, 0x23, 0x61, 0x4D, 0x23, 0x71, 0x45, 0x10, 0x85, 0x10)

    # GTROM open-bus latch read at $5000 and $7000 (latches $50 and $70 -> PRG bank 0 + CHR/NT bits).
    if probe_gtrom_read:
        emit(0xAD, 0x00, 0x50, 0x45, 0x10)
        emit(0x4D, 0x00, 0x70, 0x85, 0x10)

    emit(0xA5, 0x10, 0x8D, 0x05, 0x20)
    emit(0x4C, main_loop & 0xFF, main_loop >> 8)

    # ---- Subroutine: apply_write ----
    apply_addr = pc()
    for pos in jsr_apply:
        code[pos - NTBANK_RUNNER_ADDR + 1] = apply_addr & 0xFF
        code[pos - NTBANK_RUNNER_ADDR + 2] = apply_addr >> 8

    emit(0xA6, 0x11)
    emit(0xBD, TABLE_ADDR & 0xFF, TABLE_ADDR >> 8, 0x85, 0x00)
    emit(0xE8)
    emit(0xBD, TABLE_ADDR & 0xFF, TABLE_ADDR >> 8, 0x85, 0x01)
    emit(0xE8)
    emit(0xBD, TABLE_ADDR & 0xFF, TABLE_ADDR >> 8)
    emit(0xA0, 0x00, 0x91, 0x00)
    emit(0xE8, 0xE0, len(writes) * 3)
    emit(0xD0, 0x02, 0xA2, 0x00)
    emit(0x86, 0x11, 0x60)

    # ---- NMI handler ----
    nmi_addr = pc()
    emit(0xE6, 0x12, 0x40)

    assert len(code) <= TABLE_OFF - NTBANK_RUNNER_OFF, f"ntbank runner too large: {len(code)}"

    table = bytearray()
    for addr, val in writes:
        table.extend((addr & 0xFF, (addr >> 8) & 0xFF, val & 0xFF))
    assert len(table) <= 0xFA - (TABLE_OFF & 0xFF)
    return bytes(code), bytes(table), nmi_addr


def build_ntbank_rom(
    *,
    kind,
    mapper,
    writes,
    submapper=0,
    mirroring=0,
    four_screen=False,
    battery=False,
    prg_kib=128,
    prg_ram_shift=0,
    chr_ram_shift=9,
    n_chr_banks=4,
    n_nt_banks=1,
    flash_test=False,
    probe_ram=False,
    probe_gtrom_read=False,
    probe_3000=False,
    probe_bank3=False,
    seed=1,
):
    """Build a synthetic UNROM 512 (30/595) or GTROM (111) ROM image."""
    rng = random.Random(seed ^ (mapper * 1009) ^ (submapper * 97) ^ (mirroring * 31) ^ (int(four_screen) * 7))
    flash_ram = _assemble_ntbank_flash_ram(kind) if flash_test else b""
    code, table, nmi_addr = _assemble_ntbank_runner(
        kind,
        writes,
        n_chr_banks=n_chr_banks,
        n_nt_banks=n_nt_banks,
        flash_ram=flash_ram,
        probe_ram=probe_ram,
        probe_gtrom_read=probe_gtrom_read,
        probe_3000=probe_3000,
        probe_bank3=probe_bank3,
    )
    n_prg8 = prg_kib // 8
    prg = bytearray()
    for b in range(n_prg8):
        bank = bytearray(rng.getrandbits(8) for _ in range(8192))
        stub = _build_bank_stub(b)
        bank[0:len(stub)] = stub
        bank[NTBANK_NC_OFF] = 0xFF
        if flash_ram:
            bank[NTBANK_FLASH_OFF:NTBANK_FLASH_OFF + len(flash_ram)] = flash_ram
        bank[NTBANK_RUNNER_OFF:NTBANK_RUNNER_OFF + len(code)] = code
        bank[TABLE_OFF:TABLE_OFF + len(table)] = table
        bank[0x1FFA] = nmi_addr & 0xFF
        bank[0x1FFB] = (nmi_addr >> 8) & 0xFF
        bank[0x1FFC] = NTBANK_RUNNER_ADDR & 0xFF
        bank[0x1FFD] = (NTBANK_RUNNER_ADDR >> 8) & 0xFF
        bank[0x1FFE] = 0xEA
        bank[0x1FFF] = 0xEA
        prg.extend(bank)
    return nes2(
        bytes(prg),
        b"",
        mapper=mapper,
        submapper=submapper,
        mirroring=mirroring,
        four_screen=four_screen,
        battery=battery,
        prg_ram_shift=prg_ram_shift,
        chr_ram_shift=chr_ram_shift,
    )


_U512_NC = NTBANK_NC_ADDR
NTBANK_CASES = [
    # UNROM 512 non-rewritable submapper 0 (bus conflicts): vertical, horizontal, 1-screen, 4-screen CHR RAM.
    ("U512_Vert", dict(
        kind="unrom512", mapper=30, submapper=0, mirroring=1, four_screen=False, battery=False,
        writes=[(_U512_NC, 0x01), (_U512_NC, 0x22), (_U512_NC, 0x44), (_U512_NC, 0x65),
                (_U512_NC, 0x00), (_U512_NC, 0x26)],
    )),
    ("U512_Horiz", dict(
        kind="unrom512", mapper=30, submapper=0, mirroring=0, four_screen=False, battery=False,
        writes=[(_U512_NC, 0x21), (_U512_NC, 0x42), (_U512_NC, 0x64), (_U512_NC, 0x05)],
    )),
    ("U512_1Screen", dict(
        kind="unrom512", mapper=30, submapper=0, mirroring=0, four_screen=True, battery=False,
        writes=[(_U512_NC, 0x01), (_U512_NC, 0xA2), (_U512_NC, 0x44), (_U512_NC, 0xE5),
                (_U512_NC, 0x80), (_U512_NC, 0x26)],
    )),
    ("U512_4Screen", dict(
        kind="unrom512", mapper=30, submapper=1, mirroring=1, four_screen=True, battery=False,
        n_chr_banks=3, probe_3000=True,
        writes=[(0xC000, 0x01), (0xC000, 0x22), (0xC000, 0x44), (0xC000, 0x05)],
    )),
    # UNROM 512 submapper 2 (bus conflicts, 1-screen) and submapper 3 (dynamic H/V mirroring via bit 7).
    ("U512_Sub2", dict(
        kind="unrom512", mapper=30, submapper=2, mirroring=0, four_screen=True, battery=False,
        writes=[(_U512_NC, 0x81), (_U512_NC, 0x22), (_U512_NC, 0xC4), (_U512_NC, 0x45)],
    )),
    ("U512_Sub3", dict(
        kind="unrom512", mapper=30, submapper=3, mirroring=0, four_screen=False, battery=False,
        writes=[(0xC000, 0x01), (0xC000, 0xA2), (0xC000, 0x44), (0xC000, 0xE5)],
    )),
    # UNROM 512 rewritable (battery=True): normal banking + Software ID + byte program + sector erase + busy poll.
    ("U512_Flash", dict(
        kind="unrom512", mapper=30, submapper=0, mirroring=0, four_screen=True, battery=True,
        flash_test=True, probe_bank3=True,
        writes=[(0xC000, 0x01), (0xC000, 0xA2), (0xC000, 0x44), (0xC000, 0xE5),
                (0xC000, 0x20), (0xC000, 0xC6)],
    )),
    # Mapper 595: UNROM 512 with serial shift latch, 4-screen CHR RAM, PRG RAM, and rewritable flash.
    ("M595_SerialFlash", dict(
        kind="m595", mapper=595, submapper=0, mirroring=1, four_screen=True, battery=True,
        prg_ram_shift=7, chr_ram_shift=8, n_chr_banks=1,
        flash_test=True, probe_ram=True, probe_3000=True,
        writes=[(0xC000, 0x01), (0xC000, 0x00), (0xC000, 0x01), (0xC000, 0x00), (0xC000, 0x00)],
    )),
    # GTROM (111): 32 KiB PRG + 2x8 KiB CHR + 2x8 KiB NT + $5000/$7000 latch writes & open-bus reads + flash.
    ("GTROM_Flash", dict(
        kind="gtrom", mapper=111, submapper=0, mirroring=0, four_screen=False, battery=True,
        chr_ram_shift=9, n_chr_banks=2, n_nt_banks=2,
        flash_test=True, probe_gtrom_read=True, probe_3000=True, probe_bank3=True,
        writes=[(0x5000, 0x01), (0x7000, 0x12), (0x5000, 0x20), (0x7000, 0x31),
                (0x5000, 0x10), (0x7000, 0x22)],
    )),
]


# ============================================================================
# Group E: Mapper 246 (G0151-1), Lone 99 / 216 / 244, and Event (105)
# ============================================================================

MISC_RUNNER_OFF = 0x1B80
MISC_RUNNER_ADDR = 0xE000 + MISC_RUNNER_OFF  # $FB80 (gives 896 bytes before $FF00 table)


def build_m246_rom(seed=246):
    """Build a synthetic mapper 246 (G0151-1) ROM: 256 KiB PRG (32x8 KiB), 32 KiB CHR, 2 KiB RAM.

    Exercises:
    - PRG bank writes ($6000-$6003) including low (<16) and high (>=16) slot-3 banks;
    - CHR 2 KiB bank writes ($6004-$6007) in VBlank and mid-picture;
    - executing right across the `rom_top = $FFE4` boundary (`JSR $FFE0` where $FFE3 opcode is in
      bank `b` and $FFE4 immediate + $FFE5 RTS are in bank `b | 0x10`);
    - reading $FFE2, $FFE4, $FFE8, $FFEC, $FFF0, $FFF4 to pin the `(addr & 0xFFE4) == 0xFFE4` mask;
    - 2 KiB PRG RAM ($6800-$6FFF) writes/reads, $6123 open-bus read, and all three 8 KiB borders.
    """
    rng = random.Random(seed)
    writes = [
        (0x6000, 0x01), (0x6004, 0x02),
        (0x6001, 0x05), (0x6005, 0x07),
        (0x6002, 0x12), (0x6006, 0x0A),
        (0x6003, 0x02), (0x6007, 0x0D),  # slot 3 -> low bank 2 (so $FFE4+ redirects to bank 18!)
        (0x6000, 0x14), (0x6004, 0x09),
        (0x6003, 0x05), (0x6005, 0x03),  # slot 3 -> low bank 5 ($FFE4+ redirects to bank 21!)
        (0x6002, 0x0B), (0x6006, 0x0F),
        (0x6003, 0x19), (0x6007, 0x04),  # slot 3 -> high bank 25 (25 | 16 == 25)
    ]
    code = bytearray()

    def pc():
        return MISC_RUNNER_ADDR + len(code)

    def emit(*bs):
        code.extend(bs)

    def emit_sta(addr, val):
        emit(0xA9, val & 0xFF, 0x8D, addr & 0xFF, (addr >> 8) & 0xFF)

    def emit_branch_back(op, target):
        rel = target - (pc() + 2)
        assert -128 <= rel < 0, rel
        emit(op, rel & 0xFF)

    # Reset & PPU warmup.
    emit(0x78, 0xD8, 0xA2, 0xFF, 0x9A)
    emit_sta(0x2000, 0x00)
    emit_sta(0x2001, 0x00)
    emit_sta(0x4017, 0x40)
    emit_sta(0x4015, 0x0F)
    emit_sta(0x4000, 0xBF); emit_sta(0x4002, 0x44); emit_sta(0x4003, 0x08)
    emit(0xA9, 0x37, 0x85, 0x10, 0xA9, 0x00, 0x85, 0x11, 0x85, 0x12)
    emit(0x2C, 0x02, 0x20)
    for _ in range(2):
        w = pc()
        emit(0x2C, 0x02, 0x20)
        emit_branch_back(0x10, w)

    # Nametables + palettes + OAM.
    emit_sta(0x2006, 0x20); emit_sta(0x2006, 0x00)
    emit(0xA2, 0x10, 0xA0, 0x00)
    nl = pc()
    emit(0xB9, 0x00, 0x82, 0x8D, 0x07, 0x20, 0xC8)
    emit_branch_back(0xD0, nl)
    emit(0xCA)
    emit_branch_back(0xD0, nl)
    emit_sta(0x2006, 0x3F); emit_sta(0x2006, 0x00)
    emit(0xA2, 0x20)
    pl = pc()
    emit(0xBD, 0x40, 0x81, 0x29, 0x3F, 0x8D, 0x07, 0x20, 0xCA)
    emit_branch_back(0xD0, pl)
    emit(0xA2, 0x00)
    ol = pc()
    emit(0xBD, 0x00, 0x83, 0x9D, 0x00, 0x02, 0xE8)
    emit_branch_back(0xD0, ol)
    emit_sta(0x4014, 0x02)
    emit_sta(0x2005, 0x00); emit_sta(0x2005, 0x00)
    emit_sta(0x2000, 0x80); emit_sta(0x2001, 0x1E)

    # Main loop.
    main_loop = pc()
    wn = pc()
    emit(0xA5, 0x12)
    emit_branch_back(0xF0, wn)
    emit(0xA9, 0x00, 0x85, 0x12)

    jsr_apply = []
    jsr_apply.append(pc())
    emit(0x20, 0x00, 0x00)                      # VBlank write
    emit(0xA5, 0x10, 0x8D, 0x05, 0x20, 0xA9, 0x00, 0x8D, 0x05, 0x20)

    # Delay into visible picture.
    emit(0xA2, 0x09)
    d_out = pc()
    emit(0xA0, 0x60)
    d_in = pc()
    emit(0x88)
    emit_branch_back(0xD0, d_in)
    emit(0xCA)
    emit_branch_back(0xD0, d_out)

    # Mid-picture bank write!
    jsr_apply.append(pc())
    emit(0x20, 0x00, 0x00)

    # Cross all three 8 KiB borders + execute across the $FFE3->$FFE4 `rom_top` boundary!
    emit(0x20, 0xFE, 0x9F)
    emit(0x20, 0xFE, 0xBF)
    emit(0x20, 0xFE, 0xDF)
    emit(0x20, 0xE0, 0xFF)                      # JSR $FFE0 (crosses $FFE3->$FFE4!)
    emit(0x85, 0x10)

    # Sample bytes across all 4 windows and across the $FFE0-$FFF7 A17 override pattern.
    emit(0xAD, 0x23, 0x81, 0x45, 0x10)
    emit(0x4D, 0x23, 0xA1, 0x4D, 0x23, 0xC1, 0x4D, 0x23, 0xE1)
    emit(0x4D, 0xE2, 0xFF, 0x4D, 0xE4, 0xFF, 0x4D, 0xE8, 0xFF)
    emit(0x4D, 0xEC, 0xFF, 0x4D, 0xF0, 0xFF, 0x4D, 0xF4, 0xFF)
    emit(0x85, 0x10)

    # Exercise 2 KiB PRG RAM at $6800-$6FFF and open-bus read at $6123.
    emit(0x8D, 0x23, 0x68, 0x49, 0xA5, 0x8D, 0x23, 0x6F)
    emit(0xAD, 0x23, 0x68, 0x4D, 0x23, 0x6F, 0x4D, 0x23, 0x61, 0x45, 0x10, 0x85, 0x10)

    emit(0xA5, 0x10, 0x8D, 0x05, 0x20)
    emit(0x4C, main_loop & 0xFF, main_loop >> 8)

    apply_addr = pc()
    for pos in jsr_apply:
        code[pos - MISC_RUNNER_ADDR + 1] = apply_addr & 0xFF
        code[pos - MISC_RUNNER_ADDR + 2] = apply_addr >> 8
    emit(0xA6, 0x11)
    emit(0xBD, TABLE_ADDR & 0xFF, TABLE_ADDR >> 8, 0x85, 0x00, 0xE8)
    emit(0xBD, TABLE_ADDR & 0xFF, TABLE_ADDR >> 8, 0x85, 0x01, 0xE8)
    emit(0xBD, TABLE_ADDR & 0xFF, TABLE_ADDR >> 8)
    emit(0xA0, 0x00, 0x91, 0x00)
    emit(0xE8, 0xE0, len(writes) * 3, 0xD0, 0x02, 0xA2, 0x00, 0x86, 0x11, 0x60)

    nmi_addr = pc()
    emit(0xE6, 0x12, 0x40)
    assert len(code) <= TABLE_OFF - MISC_RUNNER_OFF, f"m246 runner too large: {len(code)}"

    table = bytearray()
    for addr, val in writes:
        table.extend((addr & 0xFF, addr >> 8, val & 0xFF))

    prg = bytearray()
    for b in range(32):
        bank = bytearray(rng.getrandbits(8) for _ in range(8192))
        stub = _build_bank_stub(b)
        bank[0:len(stub)] = stub
        bank[0x0123] = 0x7F if (b & 1) else 0x22
        bank[MISC_RUNNER_OFF:MISC_RUNNER_OFF + len(code)] = code
        bank[TABLE_OFF:TABLE_OFF + len(table)] = table
        # $FFE0..$FFE5: EOR $10; CLC; ADC #bank_tag; RTS.
        # Notice $FFE3 is the ADC opcode (bank `b`) and $FFE4 is the immediate operand (bank `b | 0x10`)!
        bank[0x1FE0:0x1FE6] = bytes([0x45, 0x10, 0x18, 0x69, (b * 17 + 9) & 0xFF, 0x60])
        for off in range(0x1FE6, 0x1FFA):
            bank[off] = ((b * 41) ^ (off * 7) ^ 0x33) & 0xFF
        bank[0x1FFA] = nmi_addr & 0xFF
        bank[0x1FFB] = nmi_addr >> 8
        bank[0x1FFC] = MISC_RUNNER_ADDR & 0xFF
        bank[0x1FFD] = MISC_RUNNER_ADDR >> 8
        bank[0x1FFE] = 0xEA
        bank[0x1FFF] = 0xEA
        prg.extend(bank)
    chr_data = bytes(rng.getrandbits(8) for _ in range(32 * 1024))
    return nes2(bytes(prg), chr_data, mapper=246, prg_ram_shift=5)


def build_m99_rom(variant, seed=99):
    """Build a synthetic mapper 99 (Vs. System) ROM.

    - `variant == "40k"`: 40 KiB PRG (5x8 KiB via NES 2.0 exp-mult), 16 KiB CHR, 2 KiB RAM, 4-screen.
      Writes $4016 bit 2 (OUT2) in VBlank and mid-picture to toggle bank 0/4 at $8000-$9FFF and
      CHR bank 0/1, crosses all three 8 KiB borders, and checks 2 KiB mirrored PRG RAM.
    - `variant == "24k"`: 24 KiB PRG (3x8 KiB: unpopulated $8000-$9FFF -> NONE), 8 KiB CHR (second
      socket missing -> `chr_missing = true` when OUT2 = 1), 2 KiB RAM, horizontal mirroring.
    """
    assert variant in ("40k", "24k")
    rng = random.Random(seed ^ (1 if variant == "40k" else 2))
    writes = [(0x4016, 0x04), (0x4016, 0x00), (0x4016, 0x05), (0x4016, 0x01)]
    code = bytearray()

    def pc():
        return MISC_RUNNER_ADDR + len(code)

    def emit(*bs):
        code.extend(bs)

    def emit_sta(addr, val):
        emit(0xA9, val & 0xFF, 0x8D, addr & 0xFF, (addr >> 8) & 0xFF)

    def emit_branch_back(op, target):
        rel = target - (pc() + 2)
        assert -128 <= rel < 0, rel
        emit(op, rel & 0xFF)

    emit(0x78, 0xD8, 0xA2, 0xFF, 0x9A)
    emit_sta(0x2000, 0x00)
    emit_sta(0x2001, 0x00)
    emit_sta(0x4017, 0x40)
    emit_sta(0x4015, 0x0F)
    emit_sta(0x4000, 0xBF); emit_sta(0x4002, 0x48); emit_sta(0x4003, 0x08)
    emit(0xA9, 0x2B, 0x85, 0x10, 0xA9, 0x00, 0x85, 0x11, 0x85, 0x12)
    emit(0x2C, 0x02, 0x20)
    for _ in range(2):
        w = pc()
        emit(0x2C, 0x02, 0x20)
        emit_branch_back(0x10, w)

    # Fill nametables ($2000-$2FFF) from $A200,Y (populated in both 24 KiB and 40 KiB layouts).
    emit_sta(0x2006, 0x20); emit_sta(0x2006, 0x00)
    emit(0xA2, 0x10, 0xA0, 0x00)
    nl = pc()
    emit(0xB9, 0x00, 0xA2, 0x8D, 0x07, 0x20, 0xC8)
    emit_branch_back(0xD0, nl)
    emit(0xCA)
    emit_branch_back(0xD0, nl)

    # Palettes + OAM from $A140 / $A300.
    emit_sta(0x2006, 0x3F); emit_sta(0x2006, 0x00)
    emit(0xA2, 0x20)
    pl = pc()
    emit(0xBD, 0x40, 0xA1, 0x29, 0x3F, 0x8D, 0x07, 0x20, 0xCA)
    emit_branch_back(0xD0, pl)
    emit(0xA2, 0x00)
    ol = pc()
    emit(0xBD, 0x00, 0xA3, 0x9D, 0x00, 0x02, 0xE8)
    emit_branch_back(0xD0, ol)
    emit_sta(0x4014, 0x02)
    emit_sta(0x2005, 0x00); emit_sta(0x2005, 0x00)
    emit_sta(0x2000, 0x80); emit_sta(0x2001, 0x1E)

    # Main loop.
    main_loop = pc()
    wn = pc()
    emit(0xA5, 0x12)
    emit_branch_back(0xF0, wn)
    emit(0xA9, 0x00, 0x85, 0x12)

    jsr_apply = []
    jsr_apply.append(pc())
    emit(0x20, 0x00, 0x00)                      # VBlank $4016 write
    emit(0xA5, 0x10, 0x8D, 0x05, 0x20, 0xA9, 0x00, 0x8D, 0x05, 0x20)

    emit(0xA2, 0x09)
    d_out = pc()
    emit(0xA0, 0x60)
    d_in = pc()
    emit(0x88)
    emit_branch_back(0xD0, d_in)
    emit(0xCA)
    emit_branch_back(0xD0, d_out)

    # Mid-picture $4016 OUT2 write!
    jsr_apply.append(pc())
    emit(0x20, 0x00, 0x00)

    if variant == "40k":
        emit(0x20, 0xFE, 0x9F)                  # $9FFE->$A000 (bank 0 or 4 into bank 1)
    emit(0x20, 0xFE, 0xBF)                      # $BFFE->$C000
    emit(0x20, 0xFE, 0xDF)                      # $DFFE->$E000

    # Sample $8123 (bank 0/4 on 40k, open bus NONE on 24k) + $A123/$C123/$E123 + $4016 read.
    emit(0xAD, 0x23, 0x81, 0x45, 0x10)
    emit(0x4D, 0x23, 0xA1, 0x4D, 0x23, 0xC1, 0x4D, 0x23, 0xE1, 0x4D, 0x16, 0x40)
    emit(0x85, 0x10)

    # 2 KiB mirrored PRG RAM ($6000-$7FFF masked by $07FF).
    emit(0x8D, 0x23, 0x61, 0xAD, 0x23, 0x69, 0x4D, 0x23, 0x71, 0x45, 0x10, 0x85, 0x10)

    emit(0xA5, 0x10, 0x8D, 0x05, 0x20)
    emit(0x4C, main_loop & 0xFF, main_loop >> 8)

    apply_addr = pc()
    for pos in jsr_apply:
        code[pos - MISC_RUNNER_ADDR + 1] = apply_addr & 0xFF
        code[pos - MISC_RUNNER_ADDR + 2] = apply_addr >> 8
    emit(0xA6, 0x11)
    emit(0xBD, TABLE_ADDR & 0xFF, TABLE_ADDR >> 8, 0x85, 0x00, 0xE8)
    emit(0xBD, TABLE_ADDR & 0xFF, TABLE_ADDR >> 8, 0x85, 0x01, 0xE8)
    emit(0xBD, TABLE_ADDR & 0xFF, TABLE_ADDR >> 8)
    emit(0xA0, 0x00, 0x91, 0x00)
    emit(0xE8, 0xE0, len(writes) * 3, 0xD0, 0x02, 0xA2, 0x00, 0x86, 0x11, 0x60)

    nmi_addr = pc()
    emit(0xE6, 0x12, 0x40)
    assert len(code) <= TABLE_OFF - MISC_RUNNER_OFF, f"m99 runner too large: {len(code)}"

    table = bytearray()
    for addr, val in writes:
        table.extend((addr & 0xFF, addr >> 8, val & 0xFF))

    n_prg8 = 5 if variant == "40k" else 3
    last_slot_bank = 3 if variant == "40k" else 2  # bank mapped at $E000-$FFFF
    prg = bytearray()
    for b in range(n_prg8):
        bank = bytearray(rng.getrandbits(8) for _ in range(8192))
        stub = _build_bank_stub(b)
        bank[0:len(stub)] = stub
        if b == last_slot_bank:
            bank[MISC_RUNNER_OFF:MISC_RUNNER_OFF + len(code)] = code
            bank[TABLE_OFF:TABLE_OFF + len(table)] = table
            bank[0x1FFA] = nmi_addr & 0xFF
            bank[0x1FFB] = nmi_addr >> 8
            bank[0x1FFC] = MISC_RUNNER_ADDR & 0xFF
            bank[0x1FFD] = MISC_RUNNER_ADDR >> 8
        bank[0x1FFE] = 0xEA
        bank[0x1FFF] = 0xEA
        prg.extend(bank)

    chr_kib = 16 if variant == "40k" else 8
    chr_data = bytes(rng.getrandbits(8) for _ in range(chr_kib * 1024))
    prg_exp = (13, 2) if variant == "40k" else (13, 1)  # 5*8 KiB = 40 KiB, 3*8 KiB = 24 KiB
    return nes2(
        bytes(prg),
        chr_data,
        mapper=99,
        four_screen=(variant == "40k"),
        mirroring=0,
        prg_ram_shift=5,
        prg_exp=prg_exp,
    )


def build_event_rom(seed=105):
    """Build a synthetic mapper 105 (NES-EVENT) ROM: 256 KiB PRG, 8 KiB CHR RAM, 8 KiB PRG RAM.

    Exercises:
    - locked power-on state vs unlock rise on CHR0 bit 4 (sets `unlocked = true` and holds timer);
    - ROM0 32 KiB banks (CHR0 bits 2..1) and ROM1 MMC1 16 KiB/32 KiB modes (CHR0 bit 3 = 1);
    - all four mirroring modes mid-picture;
    - PRG RAM enable and disable (`prg_bank` bit 4);
    - consecutive-cycle RMW write (`INC $E000`) exercising MMC1 `write_cooldown`;
    - 4 KiB CHR mode (`control` bit 4 = 1, exiting `event_whole`) with BG at $0000 and sprites at
      $1000 so PPU A12 toggles mid-frame, followed by returning to 8 KiB CHR mode;
    - crossing all three 8 KiB borders ($9FFE, $BFFE, $DFFE).
    """
    rng = random.Random(seed)
    code = bytearray()

    def pc():
        return MISC_RUNNER_ADDR + len(code)

    def emit(*bs):
        code.extend(bs)

    def emit_sta(addr, val):
        emit(0xA9, val & 0xFF, 0x8D, addr & 0xFF, (addr >> 8) & 0xFF)

    def emit_branch_back(op, target):
        rel = target - (pc() + 2)
        assert -128 <= rel < 0, rel
        emit(op, rel & 0xFF)

    # Reset & PPU warmup.
    emit(0x78, 0xD8, 0xA2, 0xFF, 0x9A)
    emit_sta(0x2000, 0x00)
    emit_sta(0x2001, 0x00)
    emit_sta(0x4017, 0x40)
    emit_sta(0x4015, 0x0F)
    emit_sta(0x4000, 0xBF); emit_sta(0x4002, 0x4C); emit_sta(0x4003, 0x08)
    emit(0xA9, 0x55, 0x85, 0x10, 0xA9, 0x00, 0x85, 0x11, 0x85, 0x12, 0x85, 0x13)
    emit(0x2C, 0x02, 0x20)
    for _ in range(2):
        w = pc()
        emit(0x2C, 0x02, 0x20)
        emit_branch_back(0x10, w)

    # Fill 2 KiB of CHR RAM at $0000 and $1000 + 4 KiB nametables + palettes + OAM.
    for hi, src_hi in ((0x00, 0x81), (0x10, 0x82)):
        emit_sta(0x2006, hi); emit_sta(0x2006, 0x00)
        emit(0xA2, 0x04, 0xA0, 0x00)
        cl = pc()
        emit(0xB9, 0x00, src_hi, 0x8D, 0x07, 0x20, 0xC8)
        emit_branch_back(0xD0, cl)
        emit(0xCA)
        emit_branch_back(0xD0, cl)
    emit_sta(0x2006, 0x20); emit_sta(0x2006, 0x00)
    emit(0xA2, 0x10, 0xA0, 0x00)
    nl = pc()
    emit(0xB9, 0x00, 0x83, 0x8D, 0x07, 0x20, 0xC8)
    emit_branch_back(0xD0, nl)
    emit(0xCA)
    emit_branch_back(0xD0, nl)
    emit_sta(0x2006, 0x3F); emit_sta(0x2006, 0x00)
    emit(0xA2, 0x20)
    pl = pc()
    emit(0xBD, 0x40, 0x81, 0x29, 0x3F, 0x8D, 0x07, 0x20, 0xCA)
    emit_branch_back(0xD0, pl)
    emit(0xA2, 0x00)
    ol = pc()
    emit(0xBD, 0x00, 0x84, 0x9D, 0x00, 0x02, 0xE8)
    emit_branch_back(0xD0, ol)
    emit_sta(0x4014, 0x02)

    # BG at $0000, sprites at $1000 ($2000 = 0x88) so PPU A12 toggles during rendering!
    emit_sta(0x2005, 0x00); emit_sta(0x2005, 0x00)
    emit_sta(0x2000, 0x88); emit_sta(0x2001, 0x1E)

    # Main loop: each frame executes a pair of MMC1 writes from TABLE_ADDR (reg_hi, val)
    # plus frame-specific RMW cooldown and PRG RAM enable/disable probes.
    # Table entries (2 bytes each, up to 24 entries): (reg_hi, val5).
    steps = [
        # Frame 1: locked write (ignored by ROM select), then unlock rise (CHR0=0x10).
        (0xA0, 0x0E), (0xA0, 0x10),
        # Frame 2: start timer + ROM0 bank 1 (CHR0=0x02), then ROM0 bank 2 + Horiz mirroring.
        (0xA0, 0x02), (0x80, 0x0F),
        # Frame 3: ROM0 bank 3 (CHR0=0x06), then switch to ROM1 (CHR0=0x08).
        (0xA0, 0x06), (0xA0, 0x08),
        # Frame 4: ROM1 PRG bank 3 + PRG RAM enabled, then PRG mode 2 (fix $8000) + SingleLower.
        (0xE0, 0x03), (0x80, 0x08),
        # Frame 5: ROM1 PRG bank 5 + PRG RAM disabled (bit 4=1), then PRG mode 0 (32K) + SingleUpper.
        (0xE0, 0x15), (0x80, 0x01),
        # Frame 6: re-enable PRG RAM (bank 2), then enter 4 KiB CHR mode (control bit 4 = 1 -> exits event_whole!).
        (0xE0, 0x02), (0x80, 0x1E),
        # Frame 7: in 4 KiB CHR mode set CHR1=0x04 (differs from CHR0=0x08!), then return to 8 KiB CHR mode!
        (0xC0, 0x04), (0x80, 0x0E),
        # Frame 8: hold timer briefly (CHR0=0x1A), then release timer on ROM1 (CHR0=0x08).
        (0xA0, 0x1A), (0xA0, 0x08),
    ]
    jsr_step = []
    main_loop = pc()
    wn = pc()
    emit(0xA5, 0x12)
    emit_branch_back(0xF0, wn)
    emit(0xA9, 0x00, 0x85, 0x12)
    emit(0xE6, 0x13)                            # INC frame counter $13

    # VBlank MMC1 step.
    jsr_step.append(pc())
    emit(0x20, 0x00, 0x00)
    emit(0xA5, 0x10, 0x8D, 0x05, 0x20, 0xA9, 0x00, 0x8D, 0x05, 0x20)

    # Delay into visible picture (~4500 cycles).
    emit(0xA2, 0x09)
    d_out = pc()
    emit(0xA0, 0x60)
    d_in = pc()
    emit(0x88)
    emit_branch_back(0xD0, d_in)
    emit(0xCA)
    emit_branch_back(0xD0, d_out)

    # Mid-picture MMC1 step!
    jsr_step.append(pc())
    emit(0x20, 0x00, 0x00)

    # Cross all three 8 KiB borders and sample all four 8 KiB windows under the new PRG mode/bank.
    emit(0x20, 0xFE, 0x9F)
    emit(0x20, 0xFE, 0xBF)
    emit(0x20, 0xFE, 0xDF)
    emit(0xAD, 0x23, 0x81, 0x45, 0x10)
    emit(0x4D, 0x23, 0xA1, 0x4D, 0x23, 0xC1, 0x4D, 0x23, 0xE1)
    emit(0x85, 0x10)

    # Exercise PRG RAM ($6123 & $7234) — both enabled and disabled frames!
    emit(0x8D, 0x23, 0x61, 0x49, 0x5A, 0x8D, 0x34, 0x72)
    emit(0xAD, 0x23, 0x61, 0x4D, 0x34, 0x72, 0x45, 0x10, 0x85, 0x10)

    # Exercise MMC1 consecutive-cycle write cooldown via RMW `INC $E123` (dummy write + real write),
    # then reset the shift register cleanly with `$80` to `$8000` so subsequent serial writes stay aligned.
    emit(0xEE, 0x23, 0xE1)                      # INC $E123 (consecutive-cycle writes)
    emit_sta(0x8000, 0x80)                      # reset shift register

    # Feed checksum into APU pulse 1 and mid-picture scroll.
    emit(0x09, 0x20, 0x8D, 0x02, 0x40)
    emit(0xA5, 0x10, 0x8D, 0x05, 0x20)
    emit(0x4C, main_loop & 0xFF, main_loop >> 8)

    # ---- Subroutine: apply_step ----
    step_addr = pc()
    for pos in jsr_step:
        code[pos - MISC_RUNNER_ADDR + 1] = step_addr & 0xFF
        code[pos - MISC_RUNNER_ADDR + 2] = step_addr >> 8
    emit(0xA6, 0x11)                            # LDX $11
    emit(0xBD, TABLE_ADDR & 0xFF, TABLE_ADDR >> 8, 0x85, 0x01)  # reg_hi -> $01
    emit(0xA9, 0x00, 0x85, 0x00, 0xE8)          # reg_lo = 0 -> $00; INX
    emit(0xBD, TABLE_ADDR & 0xFF, TABLE_ADDR >> 8)              # val -> A
    emit(0xE8, 0xE0, len(steps) * 2, 0xD0, 0x02, 0xA2, 0x00, 0x86, 0x11)
    # Shift 5 bits serially into ($00),Y.
    emit(0xA2, 0x05, 0xA0, 0x00)                # LDX #5; LDY #0
    sh = pc()
    emit(0x91, 0x00, 0x4A, 0xCA)                # STA ($00),Y; LSR A; DEX
    emit_branch_back(0xD0, sh)
    emit(0x60)

    # ---- NMI ----
    nmi_addr = pc()
    emit(0xE6, 0x12, 0x40)
    assert len(code) <= TABLE_OFF - MISC_RUNNER_OFF, f"event runner too large: {len(code)}"

    table = bytearray()
    for hi, val in steps:
        table.extend((hi & 0xFF, val & 0xFF))

    prg = bytearray()
    for b in range(32):
        bank = bytearray(rng.getrandbits(8) for _ in range(8192))
        stub = _build_bank_stub(b)
        bank[0:len(stub)] = stub
        bank[0x0123] = 0x7F if (b & 1) else 0x22
        bank[MISC_RUNNER_OFF:MISC_RUNNER_OFF + len(code)] = code
        bank[TABLE_OFF:TABLE_OFF + len(table)] = table
        bank[0x1FFA] = nmi_addr & 0xFF
        bank[0x1FFB] = nmi_addr >> 8
        bank[0x1FFC] = MISC_RUNNER_ADDR & 0xFF
        bank[0x1FFD] = MISC_RUNNER_ADDR >> 8
        bank[0x1FFE] = 0xEA
        bank[0x1FFF] = 0xEA
        prg.extend(bank)
    return nes2(bytes(prg), b"", mapper=105, prg_ram_shift=7, chr_ram_shift=7)


LONE_CASES = [
    # Mapper 216: $8000-$800F PRG (bit 0) + CHR (bits 3..1) latch, and $5000 port enable (bit 3 = 0).
    ("M216", dict(
        mapper=216, prg_kib=64, chr_kib=64,
        probe_low=(0x5000, False),
        writes=[
            (0x8001, 0x00), (0x5000, 0x00),
            (0x8006, 0x00), (0x5000, 0x08),
            (0x800B, 0x00), (0x5000, 0x00),
            (0x800E, 0x00), (0x5000, 0x08),
        ],
    )),
    # Mapper 244: scrambled 32 KiB PRG (bit 3 = 0, keys 0..3) + 8 KiB CHR (bit 3 = 1, keys 0..7) + 8 KiB RAM.
    ("M244", dict(
        mapper=244, prg_kib=128, chr_kib=64, prg_ram_shift=7,
        probe_low=(0x6123, True),
        writes=[
            (0x8000, 0x00), (0x8000, 0x09),
            (0x8000, 0x11), (0x8000, 0x1A),
            (0x8000, 0x22), (0x8000, 0x2B),
            (0x8000, 0x33), (0x8000, 0x3C),
            (0x8000, 0x02), (0x8000, 0x4D),
            (0x8000, 0x13), (0x8000, 0x5E),
            (0x8000, 0x21), (0x8000, 0x6F),
            (0x8000, 0x30), (0x8000, 0x78),
        ],
    )),
]


# ============================================================================
# Group F: Mapper 234 (read-triggered latches at $FF80-$FF9F and $FFE8-$FFF7)
# ============================================================================

def build_m234_rom(variant="mode1", seed=234):
    """Build a synthetic mapper 234 ROM exercising read/write latches above `rom_top = $FF80`.

    - `variant == "mode1"` (256 KiB PRG, 128 KiB CHR): toggles mirroring via reads of $FF80/$FF81
      while unlocked, cycles $FFE8-$FFEF in Mode 0, locks into Mode 1 via read of $FF82 (`0x42`),
      verifies $FF83 (`0xC4`) is ignored once locked, then cycles PRG/CHR via reads and bus-conflict
      writes to $FFE8-$FFEF in VBlank and mid-picture while crossing all three 8 KiB borders.
    - `variant == "chip2"` (576 KiB PRG > 512 KiB, 128 KiB CHR): locks into chip 2 via $FF82 (`0x62`,
      bit 5 = 1, bit 4 = 0, len > 524288 -> ROM present on chip 2) and cycles $FFE8-$FFEF.
    - `variant == "absent"` (64 KiB PRG <= 512 KiB, 64 KiB CHR): runs fast for 3 frames, then jumps
      into a RAM routine at $0400, reads $FF82 (`0x20` -> absent chip -> NONE pages), reads open bus
      at $8123, and drives scroll/APU from RAM for the remaining frames.
    """
    assert variant in ("mode1", "chip2", "absent")
    rng = random.Random(seed ^ {"mode1": 1, "chip2": 2, "absent": 3}[variant])
    prg_kib = {"mode1": 256, "chip2": 576, "absent": 64}[variant]
    chr_kib = {"mode1": 128, "chip2": 128, "absent": 64}[variant]
    lock_byte = {"mode1": 0x42, "chip2": 0x62, "absent": 0x20}[variant]

    # Small RAM loop copied to $0400 for the "absent" variant (once chip 2 is absent, ROM is open bus).
    ram_origin = 0x0400
    ram_code = bytearray()
    if variant == "absent":
        def rpc():
            return ram_origin + len(ram_code)

        def remit(*bs):
            ram_code.extend(bs)

        def rbranch_back(op, target):
            rel = target - (rpc() + 2)
            assert -128 <= rel < 0, rel
            remit(op, rel & 0xFF)

        # Disable NMI (vectors in ROM will become open bus once absent!), trigger absent latch $FF82.
        remit(0xA9, 0x00, 0x8D, 0x00, 0x20)     # STA $2000 (NMI off)
        remit(0xAD, 0x82, 0xFF)                 # LDA $FF82 -> latches 0x20 (absent!)
        remit(0xAD, 0x81, 0xFF)                 # LDA $FF81 -> ignored (locked!)
        # Loop polling VBlank ($2002) from RAM, probing open bus at $8123 & updating scroll/APU.
        rloop = rpc()
        wv = rpc()
        remit(0x2C, 0x02, 0x20)                 # BIT $2002
        rbranch_back(0x10, wv)                  # BPL wv
        remit(0xAD, 0x23, 0x81, 0x45, 0x10, 0x85, 0x10)  # LDA $8123 (open bus); EOR $10; STA $10
        remit(0xE6, 0x10)                       # INC $10
        remit(0xA5, 0x10, 0x8D, 0x05, 0x20, 0xA9, 0x00, 0x8D, 0x05, 0x20)
        remit(0xA5, 0x10, 0x09, 0x20, 0x8D, 0x02, 0x40)
        remit(0x4C, rloop & 0xFF, rloop >> 8)   # JMP rloop
        assert len(ram_code) <= 0x60

    code = bytearray()

    def pc():
        return MISC_RUNNER_ADDR + len(code)

    def emit(*bs):
        code.extend(bs)

    def emit_sta(addr, val):
        emit(0xA9, val & 0xFF, 0x8D, addr & 0xFF, (addr >> 8) & 0xFF)

    def emit_branch_back(op, target):
        rel = target - (pc() + 2)
        assert -128 <= rel < 0, rel
        emit(op, rel & 0xFF)

    emit(0x78, 0xD8, 0xA2, 0xFF, 0x9A)
    emit_sta(0x2000, 0x00)
    emit_sta(0x2001, 0x00)
    emit_sta(0x4017, 0x40)
    emit_sta(0x4015, 0x0F)
    emit_sta(0x4000, 0xBF); emit_sta(0x4002, 0x46); emit_sta(0x4003, 0x08)
    emit(0xA9, 0x41, 0x85, 0x10, 0xA9, 0x00, 0x85, 0x11, 0x85, 0x12, 0x85, 0x13)
    emit(0x2C, 0x02, 0x20)
    for _ in range(2):
        w = pc()
        emit(0x2C, 0x02, 0x20)
        emit_branch_back(0x10, w)

    # Copy RAM routine for "absent" variant.
    if ram_code:
        for i, b in enumerate(ram_code):
            emit_sta(ram_origin + i, b)

    # Nametables + palettes + OAM.
    emit_sta(0x2006, 0x20); emit_sta(0x2006, 0x00)
    emit(0xA2, 0x10, 0xA0, 0x00)
    nl = pc()
    emit(0xB9, 0x00, 0x82, 0x8D, 0x07, 0x20, 0xC8)
    emit_branch_back(0xD0, nl)
    emit(0xCA)
    emit_branch_back(0xD0, nl)
    emit_sta(0x2006, 0x3F); emit_sta(0x2006, 0x00)
    emit(0xA2, 0x20)
    pl = pc()
    emit(0xBD, 0x40, 0x81, 0x29, 0x3F, 0x8D, 0x07, 0x20, 0xCA)
    emit_branch_back(0xD0, pl)
    emit(0xA2, 0x00)
    ol = pc()
    emit(0xBD, 0x00, 0x83, 0x9D, 0x00, 0x02, 0xE8)
    emit_branch_back(0xD0, ol)
    emit_sta(0x4014, 0x02)
    emit_sta(0x2005, 0x00); emit_sta(0x2005, 0x00)
    emit_sta(0x2000, 0x80); emit_sta(0x2001, 0x1E)

    # Main loop.
    main_loop = pc()
    wn = pc()
    emit(0xA5, 0x12)
    emit_branch_back(0xF0, wn)
    emit(0xA9, 0x00, 0x85, 0x12)
    emit(0xE6, 0x13)                            # INC frame ($13)

    # VBlank: read $FFE8,X to latch reg 3 (CHR + Mode 1 PRG bit 0).
    emit(0xA6, 0x11, 0xBD, 0xE8, 0xFF, 0x45, 0x10, 0x85, 0x10)
    emit(0xE8, 0x8A, 0x29, 0x07, 0x85, 0x11)
    emit(0xA5, 0x10, 0x8D, 0x05, 0x20, 0xA9, 0x00, 0x8D, 0x05, 0x20)

    # Delay into visible picture (~4500 cycles).
    emit(0xA2, 0x09)
    d_out = pc()
    emit(0xA0, 0x60)
    d_in = pc()
    emit(0x88)
    emit_branch_back(0xD0, d_in)
    emit(0xCA)
    emit_branch_back(0xD0, d_out)

    # Mid-picture latch progression by frame counter $13:
    # - Frame 1: read $FF80 (0x80 -> Horiz, still unlocked)
    # - Frame 2: read $FF81 (0x00 -> Vert, still unlocked)
    # - Frame 3: lock via $FF82 (or jump to RAM for "absent")
    # - Frame 4+: read $FF83 (0xC4, ignored since locked) + bus-conflict write STA $FFE8,X!
    emit(0xA5, 0x13, 0xC9, 0x01, 0xD0, 0x03, 0xAD, 0x80, 0xFF)   # if frame==1: LDA $FF80
    emit(0xA5, 0x13, 0xC9, 0x02, 0xD0, 0x03, 0xAD, 0x81, 0xFF)   # if frame==2: LDA $FF81
    if variant == "absent":
        emit(0xA5, 0x13, 0xC9, 0x03, 0xD0, 0x03, 0x4C, ram_origin & 0xFF, ram_origin >> 8)
    else:
        emit(0xA5, 0x13, 0xC9, 0x03, 0xD0, 0x03, 0xAD, 0x82, 0xFF)  # if frame==3: LDA $FF82 (lock!)
        emit(0xA5, 0x13, 0xC9, 0x04)                             # if frame>=4:
        bcc_pos = pc()
        emit(0x90, 0x00)                                         #   BCC skip_locked
        emit(0xAD, 0x83, 0xFF)                                   #   LDA $FF83 (ignored once locked)
        emit(0xA6, 0x11, 0xA9, 0x7F, 0x9D, 0xE8, 0xFF)           #   STA $FFE8,X (bus conflict write!)
        code[bcc_pos + 1 - MISC_RUNNER_ADDR] = (pc() - (bcc_pos + 2)) & 0xFF

    # Mid-picture read latch $FFE8,X (switches CHR and, in Mode 1, 32 KiB PRG!).
    emit(0xA6, 0x11, 0xBD, 0xE8, 0xFF, 0x45, 0x10, 0x85, 0x10)
    emit(0xE8, 0x8A, 0x29, 0x07, 0x85, 0x11)

    # Probe just below rom_top ($FF78 subroutine + $FF7F read) and non-latching above rom_top ($FFA0).
    emit(0x20, 0x78, 0xFF)                      # JSR $FF78 (ends at $FF7D, just below $FF80)
    emit(0x4D, 0x7F, 0xFF, 0x4D, 0xA0, 0xFF, 0x85, 0x10)

    # Cross all three 8 KiB borders and sample all four 8 KiB windows.
    emit(0x20, 0xFE, 0x9F)
    emit(0x20, 0xFE, 0xBF)
    emit(0x20, 0xFE, 0xDF)
    emit(0xAD, 0x23, 0x81, 0x45, 0x10)
    emit(0x4D, 0x23, 0xA1, 0x4D, 0x23, 0xC1, 0x4D, 0x23, 0xE1)
    emit(0x85, 0x10)

    emit(0x09, 0x20, 0x8D, 0x02, 0x40)
    emit(0xA5, 0x10, 0x8D, 0x05, 0x20)
    emit(0x4C, main_loop & 0xFF, main_loop >> 8)

    nmi_addr = pc()
    emit(0xE6, 0x12, 0x40)
    assert len(code) <= 0x1F78 - MISC_RUNNER_OFF, f"m234 runner too large: {len(code)}"

    reg3_vals = bytes([0x00, 0x11, 0x20, 0x31, 0x40, 0x51, 0x60, 0x71])
    n_prg8 = prg_kib // 8
    prg = bytearray()
    for b in range(n_prg8):
        bank = bytearray(rng.getrandbits(8) for _ in range(8192))
        stub = _build_bank_stub(b)
        bank[0:len(stub)] = stub
        bank[MISC_RUNNER_OFF:MISC_RUNNER_OFF + len(code)] = code
        # $FF78..$FF7D: EOR $10; CLC; ADC #tag; RTS (runs right up to rom_top = $FF80).
        bank[0x1F78:0x1F7E] = bytes([0x45, 0x10, 0x18, 0x69, (b * 11 + 3) & 0xFF, 0x60])
        bank[0x1F7F] = ((b * 19) ^ 0x5C) & 0xFF
        # $FF80-$FF83: latch values for reg 2!
        bank[0x1F80] = 0x80                     # Horiz mirroring, unlocked
        bank[0x1F81] = 0x00                     # Vert mirroring, unlocked
        bank[0x1F82] = lock_byte                # Lock into mode1 / chip2 / absent
        bank[0x1F83] = 0xC4                     # Attempted relatch (ignored once locked)
        bank[0x1FA0] = ((b * 23) ^ 0xA3) & 0xFF
        # $FFE8-$FFEF: latch values for reg 3 (CHR bits 6..4 and PRG bit 0).
        bank[0x1FE8:0x1FF0] = reg3_vals
        bank[0x1FFA] = nmi_addr & 0xFF
        bank[0x1FFB] = nmi_addr >> 8
        bank[0x1FFC] = MISC_RUNNER_ADDR & 0xFF
        bank[0x1FFD] = MISC_RUNNER_ADDR >> 8
        bank[0x1FFE] = 0xEA
        bank[0x1FFF] = 0xEA
        prg.extend(bank)
    chr_data = bytes(rng.getrandbits(8) for _ in range(chr_kib * 1024))
    return nes2(bytes(prg), chr_data, mapper=234)


class MoreBoardsTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def path(self, name):
        return os.path.join(self.dir.name, name)

    def check_both(self, rom, name, frames=8, region="ntsc"):
        rom_path = self.path(name + ".nes")
        with open(rom_path, "wb") as f:
            f.write(rom)
        blk_state = self.path(name + ".blk.state")
        cyc_state = self.path(name + ".cyc.state")
        blk_wav = self.path(name + ".blk.wav")
        cyc_wav = self.path(name + ".cyc.wav")
        cov_path = self.path(name + ".cov")
        common = ["--region", region, "--frames", str(frames), "--hash-every", "1"]
        blk = ratnes("run", rom_path, "--save-state", blk_state, "--wav", blk_wav, *common)
        self.assertEqual(blk.returncode, 0, blk.stderr)
        cyc = ratnes("run", rom_path, "--save-state", cyc_state, "--wav", cyc_wav,
                     "--coverage", cov_path, *common)
        self.assertEqual(cyc.returncode, 0, cyc.stderr)
        self.assertEqual(blk.stdout, cyc.stdout, f"{name} ({region}): frame hashes differ")
        pictures = {part for part in blk.stdout.split() if part.startswith(b"sha256=")}
        self.assertGreater(len(pictures), 2, f"{name} ({region}): picture did not vary across frames")
        with open(blk_state, "rb") as f1, open(cyc_state, "rb") as f2:
            self.assertEqual(f1.read(), f2.read(), f"{name} ({region}): savestate differs")
        with open(blk_wav, "rb") as f1, open(cyc_wav, "rb") as f2:
            self.assertEqual(f1.read(), f2.read(), f"{name} ({region}): audio differs")

    def test_group_a_multi_boards(self):
        """All 36 admitted Board::Multi kinds: blocks match single cycles on pictures, sound, and state."""
        for name, kwargs in MULTI_CASES:
            with self.subTest(kind=name):
                rom = build_multi_rom(**kwargs)
                self.check_both(rom, name, frames=8)
        # Also verify PAL timing on representative multicarts with dynamic mirroring, NONE fallback, and low ports.
        for name in ("M15", "M41", "M59", "M143", "M178", "M225", "M228", "M242Two"):
            kwargs = dict(MULTI_CASES)[name]
            with self.subTest(kind=name, region="pal"):
                rom = build_multi_rom(**kwargs)
                self.check_both(rom, name + "_pal", frames=6, region="pal")

    def test_group_b_rambo(self):
        """RAMBO-1 (M64 and M158): blocks match single cycles in CPU-cycle and A12 IRQ modes."""
        for mapper, name in ((64, "M64"), (158, "M158")):
            rom = build_rambo_rom(mapper)
            for region, frames in (("ntsc", 10), ("pal", 8)):
                with self.subTest(kind=name, region=region):
                    self.check_both(rom, f"{name}_{region}", frames=frames, region=region)

    def test_group_c_mmc3x(self):
        """All newly-tabled Mmc3x kinds (115, 189, 250, outer/wired/mixed/plain-RAM): blocks match single cycles."""
        for name, kwargs in MMC3X_CASES:
            with self.subTest(kind=name):
                rom = build_mmc3x_rom(**kwargs)
                self.check_both(rom, name, frames=8)
        for name in ("M115", "M189", "M250", "M52Ram", "M74", "M197Split", "M262", "M473"):
            kwargs = dict(MMC3X_CASES)[name]
            with self.subTest(kind=name, region="pal"):
                rom = build_mmc3x_rom(**kwargs)
                self.check_both(rom, name + "_pal", frames=8, region="pal")

    def test_group_d_ntbank(self):
        """UNROM 512 (30, 595) and GTROM (111): banking, 4-screen, flash ID/program/erase, GTROM open-bus latch."""
        for name, kwargs in NTBANK_CASES:
            frames = 10 if kwargs.get("flash_test") else 8
            with self.subTest(kind=name):
                rom = build_ntbank_rom(**kwargs)
                self.check_both(rom, name, frames=frames)
        for name in ("U512_4Screen", "U512_Sub3", "U512_Flash", "M595_SerialFlash", "GTROM_Flash"):
            kwargs = dict(NTBANK_CASES)[name]
            frames = 10 if kwargs.get("flash_test") else 8
            with self.subTest(kind=name, region="pal"):
                rom = build_ntbank_rom(**kwargs)
                self.check_both(rom, name + "_pal", frames=frames, region="pal")

    def test_group_e_misc(self):
        """Mapper 246, Lone 99/216/244, and Event (105): blocks match single cycles on NTSC and PAL."""
        cases = [
            ("M246", build_m246_rom(), 8),
            ("M99_40k", build_m99_rom("40k"), 8),
            ("M99_24k", build_m99_rom("24k"), 8),
            ("M105_Event", build_event_rom(), 10),
        ]
        for name, kwargs in LONE_CASES:
            cases.append((name, build_multi_rom(**kwargs), 8))
        for name, rom, frames in cases:
            for region, n in (("ntsc", frames), ("pal", 8)):
                with self.subTest(kind=name, region=region):
                    self.check_both(rom, f"{name}_{region}", frames=n, region=region)

    def test_group_f_m234(self):
        """Mapper 234 (read/write latches above rom_top = 0xFF80): blocks match single cycles."""
        for variant, frames in (("mode1", 8), ("chip2", 8), ("absent", 7)):
            rom = build_m234_rom(variant)
            for region, n in (("ntsc", frames), ("pal", 7)):
                with self.subTest(variant=variant, region=region):
                    self.check_both(rom, f"M234_{variant}_{region}", frames=n, region=region)


if __name__ == "__main__":
    unittest.main()
