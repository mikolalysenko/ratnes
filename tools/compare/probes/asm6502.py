"""Minimal zero-dependency 6502 assembler for hardware probe ROMs.

Only official opcodes are emitted. Every helper tracks exact byte addresses
and asserts branch ranges (and optional same-page requirements for
cycle-exact timing loops).
"""


def _lo(v):
    return v & 0xFF


def _hi(v):
    return (v >> 8) & 0xFF


class AsmError(Exception):
    pass


class Asm:
    """Single-pass-with-fixups 6502 assembler targeting $C000-$FFFF (or any base)."""

    def __init__(self, origin=0xC000):
        self.origin = origin
        self.buf = bytearray()
        self.labels = {}
        self.fixups = []  # (offset, kind, target, extra)
        self.comments = {}  # offset -> str

    @property
    def pc(self):
        return self.origin + len(self.buf)

    def label(self, name):
        if name in self.labels:
            raise AsmError(f"duplicate label: {name}")
        self.labels[name] = self.pc

    def align(self, boundary, fill=0xEA):
        rem = self.pc % boundary
        if rem:
            self.buf.extend(bytes([fill]) * (boundary - rem))

    def emit(self, data, comment=""):
        off = len(self.buf)
        if comment:
            self.comments[off] = comment
        self.buf.extend(bytes(data))

    def byte(self, *vals, comment=""):
        self.emit([v & 0xFF for v in vals], comment)

    def word(self, val, comment=""):
        self.emit([_lo(val), _hi(val)], comment)

    def _ref(self, target, kind, offset_from_end=0):
        if isinstance(target, int):
            return target
        self.fixups.append((len(self.buf), kind, target, offset_from_end))
        return 0

    # --- Implied / Accumulator ---
    def brk(self): self.emit([0x00], "BRK")
    def clc(self): self.emit([0x18], "CLC")
    def cld(self): self.emit([0xD8], "CLD")
    def cli(self): self.emit([0x58], "CLI")
    def clv(self): self.emit([0xB8], "CLV")
    def dex(self): self.emit([0xCA], "DEX")
    def dey(self): self.emit([0x88], "DEY")
    def inx(self): self.emit([0xE8], "INX")
    def iny(self): self.emit([0xC8], "INY")
    def nop(self): self.emit([0xEA], "NOP")
    def pha(self): self.emit([0x48], "PHA")
    def php(self): self.emit([0x08], "PHP")
    def pla(self): self.emit([0x68], "PLA")
    def plp(self): self.emit([0x28], "PLP")
    def rti(self): self.emit([0x40], "RTI")
    def rts(self): self.emit([0x60], "RTS")
    def sec(self): self.emit([0x38], "SEC")
    def sed(self): self.emit([0xF8], "SED")
    def sei(self): self.emit([0x78], "SEI")
    def tax(self): self.emit([0xAA], "TAX")
    def tay(self): self.emit([0xA8], "TAY")
    def tsx(self): self.emit([0xBA], "TSX")
    def txa(self): self.emit([0x8A], "TXA")
    def txs(self): self.emit([0x9A], "TXS")
    def tya(self): self.emit([0x98], "TYA")
    def asl_a(self): self.emit([0x0A], "ASL A")
    def lsr_a(self): self.emit([0x4A], "LSR A")
    def rol_a(self): self.emit([0x2A], "ROL A")
    def ror_a(self): self.emit([0x6A], "ROR A")

    # --- Immediate ---
    def _imm(self, op, name, val):
        if isinstance(val, str):
            off = len(self.buf) + 1
            self.emit([op, 0], f"{name} #<{val}")
            self.fixups.append((off, "lo", val, 0))
        else:
            self.emit([op, val & 0xFF], f"{name} #${val & 0xFF:02X}")

    def adc_imm(self, v): self._imm(0x69, "ADC", v)
    def and_imm(self, v): self._imm(0x29, "AND", v)
    def cmp_imm(self, v): self._imm(0xC9, "CMP", v)
    def cpx_imm(self, v): self._imm(0xE0, "CPX", v)
    def cpy_imm(self, v): self._imm(0xC0, "CPY", v)
    def eor_imm(self, v): self._imm(0x49, "EOR", v)
    def lda_imm(self, v): self._imm(0xA9, "LDA", v)
    def ldx_imm(self, v): self._imm(0xA2, "LDX", v)
    def ldy_imm(self, v): self._imm(0xA0, "LDY", v)
    def ora_imm(self, v): self._imm(0x09, "ORA", v)
    def sbc_imm(self, v): self._imm(0xE9, "SBC", v)

    # --- Zero page / ZP indexed ---
    def _zp(self, op, name, addr):
        self.emit([op, addr & 0xFF], f"{name} ${addr & 0xFF:02X}")

    def adc_zp(self, a): self._zp(0x65, "ADC", a)
    def and_zp(self, a): self._zp(0x25, "AND", a)
    def bit_zp(self, a): self._zp(0x24, "BIT", a)
    def cmp_zp(self, a): self._zp(0xC5, "CMP", a)
    def dec_zp(self, a): self._zp(0xC6, "DEC", a)
    def inc_zp(self, a): self._zp(0xE6, "INC", a)
    def lda_zp(self, a): self._zp(0xA5, "LDA", a)
    def ldx_zp(self, a): self._zp(0xA6, "LDX", a)
    def ldy_zp(self, a): self._zp(0xA4, "LDY", a)
    def ora_zp(self, a): self._zp(0x05, "ORA", a)
    def sta_zp(self, a): self._zp(0x85, "STA", a)
    def stx_zp(self, a): self._zp(0x86, "STX", a)
    def sty_zp(self, a): self._zp(0x84, "STY", a)
    def lda_zpx(self, a): self._zp(0xB5, "LDA,X", a)
    def sta_zpx(self, a): self._zp(0x95, "STA,X", a)
    def sta_zpy(self, a): self._zp(0x96, "STA,Y", a)
    def lda_izx(self, a): self._zp(0xA1, "LDA (zp,X)", a)
    def lda_izy(self, a): self._zp(0xB1, "LDA (zp),Y", a)
    def sta_izy(self, a): self._zp(0x91, "STA (zp),Y", a)

    # --- Absolute / Abs indexed ---
    def _abs(self, op, name, target):
        if isinstance(target, str):
            off = len(self.buf) + 1
            self.emit([op, 0, 0], f"{name} {target}")
            self.fixups.append((off, "abs", target, 0))
        else:
            self.emit([op, _lo(target), _hi(target)], f"{name} ${target:04X}")

    def bit_abs(self, a): self._abs(0x2C, "BIT", a)
    def cmp_abs(self, a): self._abs(0xCD, "CMP", a)
    def dec_abs(self, a): self._abs(0xCE, "DEC", a)
    def inc_abs(self, a): self._abs(0xEE, "INC", a)
    def jmp(self, a): self._abs(0x4C, "JMP", a)
    def jsr(self, a): self._abs(0x20, "JSR", a)
    def lda_abs(self, a): self._abs(0xAD, "LDA", a)
    def ldx_abs(self, a): self._abs(0xAE, "LDX", a)
    def ldy_abs(self, a): self._abs(0xAC, "LDY", a)
    def sta_abs(self, a): self._abs(0x8D, "STA", a)
    def stx_abs(self, a): self._abs(0x8E, "STX", a)
    def sty_abs(self, a): self._abs(0x8C, "STY", a)
    def lda_abx(self, a): self._abs(0xBD, "LDA,X", a)
    def lda_aby(self, a): self._abs(0xB9, "LDA,Y", a)
    def sta_abx(self, a): self._abs(0x9D, "STA,X", a)
    def sta_aby(self, a): self._abs(0x99, "STA,Y", a)

    # --- Branches ---
    def _br(self, op, name, target, same_page=False):
        off = len(self.buf) + 1
        self.emit([op, 0], f"{name} {target}")
        self.fixups.append((off, "rel_same" if same_page else "rel", target, 0))

    def bcc(self, t, same_page=False): self._br(0x90, "BCC", t, same_page)
    def bcs(self, t, same_page=False): self._br(0xB0, "BCS", t, same_page)
    def beq(self, t, same_page=False): self._br(0xF0, "BEQ", t, same_page)
    def bmi(self, t, same_page=False): self._br(0x30, "BMI", t, same_page)
    def bne(self, t, same_page=False): self._br(0xD0, "BNE", t, same_page)
    def bpl(self, t, same_page=False): self._br(0x10, "BPL", t, same_page)
    def bvc(self, t, same_page=False): self._br(0x50, "BVC", t, same_page)
    def bvs(self, t, same_page=False): self._br(0x70, "BVS", t, same_page)

    # --- Exact delays ---
    def delay_small(self, cycles):
        """Exact delay of 0 or >= 2 CPU cycles. Clobbers nothing."""
        if cycles == 0:
            return
        if cycles == 1 or cycles < 0:
            raise AsmError(f"cannot delay {cycles} cycles")
        rem = cycles
        if rem % 2 == 1:
            # JMP next (3 cycles, touches no registers or flags).
            self.jmp(self.pc + 3)
            rem -= 3
        while rem > 0:
            self.nop()
            rem -= 2

    def delay_y(self, cycles, uid):
        """Exact delay using Y register (clobbers Y and N/Z). Works for any cycles >= 0,
        except cycles == 1. Guarantees BNE does not cross a page boundary."""
        if cycles == 0:
            return
        if cycles == 1 or cycles < 0:
            raise AsmError(f"cannot delay {cycles} cycles")
        if cycles < 16:
            self.delay_small(cycles)
            return
        # Ensure LDY #k; loop: DEY; BNE loop stays on one page.
        # Loop body is 3 bytes at pc+2..pc+4; branch is taken from pc+5.
        rem = cycles
        while rem >= 16:
            # Check if (self.pc + 2) and (self.pc + 5) cross a page boundary.
            if ((self.pc + 2) >> 8) != ((self.pc + 5) >> 8):
                if rem - 2 >= 16:
                    self.nop()
                    rem -= 2
                    continue
                else:
                    self.jmp(self.pc + 3)
                    rem -= 3
                    continue
            # Max with Y=0 (256 iterations): 2 + 5*256 - 1 = 1281 cycles.
            if rem >= 1281 + 2:
                k = 0
                used = 1281
            elif rem >= 1281:
                # 1281 or 1282: take 255 iterations (1276) so remainder >= 5.
                k = 255
                used = 1276
            else:
                k = (rem - 1) // 5
                # Ensure remainder is not 1.
                if rem - (5 * k + 1) == 1:
                    k -= 1
                used = 5 * k + 1
            lbl = f"__dly_{uid}_{len(self.buf)}"
            self.ldy_imm(k)
            self.label(lbl)
            self.dey()
            self.bne(lbl, same_page=True)
            rem -= used
        self.delay_small(rem)

    def delay_xy(self, cycles, uid):
        """Exact delay up to millions of cycles using X and Y (clobbers X, Y, N, Z)."""
        if cycles < 2600:
            self.delay_y(cycles, uid)
            return
        # Outer loop: LDX #outer (2); outer_lbl: LDY #0 (2); inner: DEY (2); BNE inner (3); DEX (2); BNE outer (3)
        # Each outer iteration: 2 + (5*256 - 1) + 2 + 3 = 1286 cycles (-1 on last outer).
        # Total = 2 + 1286 * outer - 1 = 1286 * outer + 1.
        # Keep the whole 8-byte loop on one page!
        rem = cycles
        while ((self.pc + 2) >> 8) != ((self.pc + 10) >> 8):
            self.nop()
            rem -= 2
        outer = (rem - 1) // 1286
        if outer > 255:
            outer = 255
        while outer > 0 and (rem - (1286 * outer + 1) == 1):
            outer -= 1
        # If there are more chunks needed (> ~327k), recurse.
        while outer == 255 and rem > 1286 * 255 + 1000:
            self._emit_outer(255, f"{uid}_{len(self.buf)}")
            rem -= 1286 * 255 + 1
            while ((self.pc + 2) >> 8) != ((self.pc + 10) >> 8):
                self.nop()
                rem -= 2
            outer = min(255, (rem - 1) // 1286)
            while outer > 0 and (rem - (1286 * outer + 1) == 1):
                outer -= 1
        if outer > 0:
            self._emit_outer(outer, f"{uid}_{len(self.buf)}")
            rem -= 1286 * outer + 1
        self.delay_y(rem, f"{uid}_tail")

    def _emit_outer(self, outer, tag):
        lo = f"__dlyo_{tag}"
        li = f"__dlyi_{tag}"
        self.ldx_imm(outer)
        self.label(lo)
        self.ldy_imm(0)
        self.label(li)
        self.dey()
        self.bne(li, same_page=True)
        self.dex()
        self.bne(lo, same_page=True)

    def resolve(self):
        out = bytearray(self.buf)
        for off, kind, target, extra in self.fixups:
            if target not in self.labels:
                raise AsmError(f"undefined label: {target}")
            addr = self.labels[target] + extra
            if kind == "abs":
                out[off] = _lo(addr)
                out[off + 1] = _hi(addr)
            elif kind == "lo":
                out[off] = _lo(addr)
            elif kind in ("rel", "rel_same"):
                next_pc = self.origin + off + 1
                delta = addr - next_pc
                if delta < -128 or delta > 127:
                    raise AsmError(
                        f"branch to {target} out of range ({delta}) from ${next_pc:04X}"
                    )
                if kind == "rel_same" and (next_pc >> 8) != (addr >> 8):
                    raise AsmError(
                        f"timing-sensitive branch to {target} crosses page "
                        f"(${next_pc:04X} -> ${addr:04X})"
                    )
                out[off] = delta & 0xFF
            else:
                raise AsmError(f"unknown fixup kind: {kind}")
        return bytes(out)

    def build_nrom(self, reset_label="reset", nmi_label=None, irq_label=None,
                   chr_data=b"", flags6=0, prg_size=16384):
        """Builds a complete iNES NROM image (mapper 0, PRG RAM byte 8 = 0)."""
        code = self.resolve()
        if len(code) > prg_size - 6:
            raise AsmError(f"code too large: {len(code)} bytes for {prg_size} PRG")
        prg = bytearray([0xEA] * prg_size)
        base_off = self.origin - (0x10000 - prg_size)
        if base_off < 0 or base_off + len(code) > prg_size - 6:
            raise AsmError(
                f"origin ${self.origin:04X} with {len(code)} bytes does not fit "
                f"PRG base ${0x10000 - prg_size:04X}"
            )
        prg[base_off:base_off + len(code)] = code
        nmi_addr = self.labels[nmi_label] if nmi_label else self.labels[reset_label]
        reset_addr = self.labels[reset_label]
        irq_addr = self.labels[irq_label] if irq_label else self.labels[reset_label]
        prg[-6:-4] = bytes([_lo(nmi_addr), _hi(nmi_addr)])
        prg[-4:-2] = bytes([_lo(reset_addr), _hi(reset_addr)])
        prg[-2:] = bytes([_lo(irq_addr), _hi(irq_addr)])

        chr_buf = bytes(chr_data)
        chr_buf += b"\x00" * (-len(chr_buf) % 8192)
        if not chr_buf:
            chr_buf = bytes(8192)
        header = bytes([
            0x4E, 0x45, 0x53, 0x1A,
            prg_size // 16384,
            len(chr_buf) // 8192,
            flags6 & 0x0F,
            0x00,
        ]) + bytes(8)
        return header + bytes(prg) + chr_buf
