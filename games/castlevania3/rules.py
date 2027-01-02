"""The frames of Castlevania III, as rules on top of tools/kit/console.py.

This model assumes the foreground loop only stirs a random number, at IDLE. All of the game runs in the interrupt handler, which
comes once in a frame. So frames are counted by how often the handler goes through the game's work, and time
within a frame isn't looked at: a handler that lasts longer than a frame costs the real game more frames than are
counted. An interrupt that comes while the handler still works goes a short way that only feeds the sound driver
and the picture; what it changes is NOISE or SOUND, which can be anything at any time here.
"""
from tools.kit.console import PORT, Console
from tools.kit import cpu, explore, sets
from tools.kit.lift import ANY, BYTE, mark, require

IDLE = 0xE047
RTI = 0xE0BD
RTI_END = mark((RTI + 1,))                      # PC immediately after 1F:E0BD RTI
STATE, STEP = 0x18, 0x19
TITLE, PLAY, PASSWORD, SOUND_TEST, ENDINGS = 0, 4, 10, 15, (12, 13)
BLANKS = (0xE018, 0xE01D)                       # loops that wait for the flag in $2002
DRIVER = {0x875E, 0x8837, 0x89DE}               # the sound driver's ways in, in BANK
BANK = 0x18
VALID_SOUND = sets.setof(range(1, 0x7D))        # valid sound/music/DMC IDs in 18:8837 (tbl_8F2E..tbl_A150)
SPRITE_ENGINE, SPRITE_BANK = 0x8001, 0x1A       # 1A:8001 builds OAM ($0200..$02FF) from objects
PASSWORD_CHECK, PASSWORD_BANK = 0xB656, 0x02    # 03:B656 decodes and validates the 4x4 password grid
# Every RAM byte written by 03:B656 and its callees (03:B6CD..B8B5 and 00:9005), beside $0021 ($82) and $002E (0..17).
PASSWORD_OUT = (*range(0x00, 0x11), 0x2F, 0x3A, 0x788, 0x789, 0x78A, 0x78B, 0x78F, *range(0x7A0, 0x7A9), 0x7F6)
STAGES = sets.setof(range(0x12))                # valid password stages 0..17 from tbl_B937 (9 entries * 2 + bit 0)
MARKERS = (
    (0x790, sets.setof((0x00, 0x01, 0x02, 0x03))),
    (0x796, sets.setof((0x00, 0x19, 0x1A, 0x1B))),
    (0x79D, sets.setof((0x00, 0x35, 0x36, 0x37))),
)
SOUND = (*range(0xE0, 0xF0), *range(0x100, 0x1A0), *range(0x3C0, 0x3E4), *range(0x6A0, 0x6D0))
NOISE = (0x1F, 0x6D, 0x6F, 0x70, 0x75)          # the random number, and what an interrupt in the handler writes
LINES = (0x44, 0x45, *range(0x4A, 0x4E), 0x6D, 0x789, 0x78A, 0x78B, 0x792)    # what the intro's IRQ ($1E..$22) writes
SCRATCH = (*range(0x00, 0x18), 0x22, 0x23)      # zero-page temporaries and saved PRG banks, overwritten within a frame
FOUR = sets.setof(range(0, 256, 4))             # $0020 starts at 0 and only adds $44 (1A:8012)
FRAME = 0x1A                                    # counts frames
ROUTINE = 0x3F                                  # which routine the next interrupt at a line starts with
SPRITES = 0x200
HERE = mark((IDLE,))

# Intra-frame join points in strict topological order (joining only adds states, never loses one):
# 1F:E0A6 merges joystick double-read branches; 1F:E0A9 merges before the sprite engine.
JOINS_BASE = (0xE0A6, 0xE0A9)
# In mode $0A (bank $82), sequential steps of cursor movement (03:B0CC), name entry (03:B06E/AFE3), and password entry (03:B300).
JOINS_PASSWORD = (0xE0A6, 0xB0ED, 0xB100, 0xB113, 0xB126, 0xB071, 0xB074, 0xB077, 0xAFE3, 0xB303, 0xB306, 0xB309, 0xE0A9)


def _sprite_ta_safe(program, t, a):
    """Whether (obj_type=t, anim_id=a) in 1A:8079 reads only from ROM ($8000..$FFFF), never a port."""
    s = program.board.write(program.board.write(program.board.start, 0x5100, 2), 0x5115, 0x9A)
    lo1, hi1 = program.board.byte(s, 0x823E + t), program.board.byte(s, 0x823F + t)
    ok = False
    if lo1 is not None and hi1 is not None:
        p1 = hi1 << 8 | lo1
        a1 = p1 + a
        a2 = p1 + ((a + 1) & 0xFF)
        if 0x8000 <= p1 <= 0xFFFF and 0x8000 <= a1 <= 0xFFFF and 0x8000 <= a2 <= 0xFFFF:
            lo2, hi2 = program.board.byte(s, a1), program.board.byte(s, a2)
            if lo2 is not None and hi2 is not None:
                p2 = hi2 << 8 | lo2
                # (0A),Y reads p2 + Y for 8-bit Y; p2 <= $FF00 guarantees p2 + 255 <= $FFFF (ROM only).
                ok = 0x8000 <= p2 <= 0xFF00
    return ok


class Game(Console):
    traps = mark(BLANKS + tuple(DRIVER) + (SPRITE_ENGINE, PASSWORD_CHECK))
    lines = False           # the board may ask for an interrupt at a line
    start = True            # whether Start can be pressed

    def group(self):
        return super().group() + (self.lines, self.start)

    def check_program(self):
        """The code that the rules below stand for."""
        # Shared by copies of this machine only. The lookups depend on the program.
        self.sprite_pointers = {}
        for at in BLANKS:
            self.program.expect(self.map, at, "AD 02 20 10 FB")
        self.program.expect(self.map, IDLE, "E6 1F 18 A5 1F 65 1A 85 1F 4C 47 E0")
        self.program.expect(self.map, RTI, "40")
        b = self.program.board
        mode2 = b.write(b.start, 0x5100, 2)
        # Bank $82: IRQ table entries $1E..$22 ($A488, $A4C8, $A4E6, $A488, $A501) and password check 03:B656.
        s82 = b.write(mode2, 0x5115, 0x82)
        self.program.expect(s82, 0x9F31 + 2 * 0x1E, "88 A4 C8 A4 E6 A4 88 A4 01 A5")
        self.program.expect(s82, PASSWORD_CHECK, "20 CD B6 85 10 20 9A B7")
        # Bank $98: sound driver entry points that preserve X and Y.
        s98 = b.write(mode2, 0x5115, 0x98)
        self.program.expect(s98, 0x875E, "A9 00 86 E2")
        self.program.expect(s98, 0x8837, "85 EF C9 6D")
        # Bank $9A: sprite engine entry.
        s9a = b.write(mode2, 0x5115, 0x9A)
        self.program.expect(s9a, SPRITE_ENGINE, "A5 18 C9 0C D0 03 4C 88 81")

    # --- ports

    def io_write(self, addr, value):
        if addr == 0x5204:
            self.lines = any(v & 0x80 for v in sets.bits(value))
        super().io_write(addr, value)

    def switch_nmi(self, on):
        require(self.nmi or not on or self.fresh, "NMI goes on while the blank flag may be up")
        self.nmi = on

    def unmasked(self):
        """The board may interrupt the program from here on. It does so only during the intro (00/00..00/02),
        using IRQ handlers $1E (chaining to $1F/$20) or $21 (same entry $A488, chaining to $22). All RAM
        bytes written by those handlers are in LINES and are widened to ANY."""
        require(not self.lines or self.ram[STATE] == BYTE[TITLE] and not (self.ram[STEP] & ~(BYTE[0] | BYTE[1] | BYTE[2])),
                "an interrupt at a line, at $%04X" % self.at)
        require(not self.lines or not (self.ram[ROUTINE] & ~(BYTE[0x1E] | BYTE[0x21])), "another routine for the interrupt at a line")
        if self.lines:
            for c in LINES:
                self.ram[c] = ANY

    def button(self, port, n):
        return PORT & ~sets.ODD if n == 3 and not self.start else PORT

    def write(self, name, mode, arg):
        """A store somewhere in the list of sprites, from a place on that isn't known: all of the list is unknown."""
        if name in cpu.STORES and mode == "abx" and arg >= SPRITES and sets.count(self.x) > 1:
            if arg + self.x.bit_length() - 1 < SPRITES + 0x100:
                return self.ram.fill(SPRITES, SPRITES + 0x100, ANY)
        super().write(name, mode, arg)

    # --- places

    def _sprites_safe(self):
        """Checks preconditions for summarizing 1A:8001: $0020 in FOUR, room on stack, not credits, all sprite pointers in ROM."""
        if self.ram[0x20] & ~FOUR or self.sp < 6 or self.ram[STATE] & BYTE[0x0C]:
            return False
        for x in range(0x1C):
            anim = self.ram[0x400 + x] & ~1
            if not anim or not (self.ram[0x470 + x] & ~sets.HIGH):
                continue
            typ = self.ram[0x48C + x]
            for t in sets.bits(typ):
                for a in sets.bits(anim):
                    if (t, a) not in self.sprite_pointers:
                        self.sprite_pointers[t, a] = _sprite_ta_safe(self.program, t, a)
                    if not self.sprite_pointers[t, a]:
                        return False
        return True

    def instruction(self):
        if self.pc in BLANKS:
            return self.wait_for_blank()
        if self.pc in DRIVER and self.map_bank(0x8000) == BANK:
            # 18:875E (disable) and 18:8837 (play sound, for valid IDs $01..$7C) preserve X and Y on every path.
            keep_xy = self.pc == 0x875E
            if self.pc == 0x8837:
                require(not (self.a & ~VALID_SOUND), "sound id out of range at $%04X" % self.at)
                keep_xy = True
            x_id, y_id = self.x_id, self.y_id
            for c in SOUND:
                self.ram[c] = ANY
            self.clear_stack()
            self.forget()
            if keep_xy:
                self.x_id, self.y_id = x_id, y_id
            return self.implied("RTS")
        if self.pc == SPRITE_ENGINE and self.map_bank(0x8000) == SPRITE_BANK and self._sprites_safe():
            # 1A:8001 writes only $00..$10, $20 (still in FOUR), OAM ($0200..$02FF), and stack below SP; no port I/O.
            for c in range(0x00, 0x11):
                self.ram[c] = ANY
            self.ram[0x20] = FOUR
            self.ram.fill(SPRITES, SPRITES + 0x100, ANY)
            self.clear_stack()
            self.forget()
            return self.implied("RTS")
        if self.pc == PASSWORD_CHECK and self.map_bank(0x8000) == PASSWORD_BANK and self.sp >= 8:
            # 03:B656 writes only PASSWORD_OUT, $2E, and restores $21/$5115 to $82; fixed-count loops, no port I/O.
            for c in PASSWORD_OUT:
                self.ram[c] = ANY
            # If the 3 marker cells ($0790, $0796, $079D) hold only valid icon bytes, 03:B79A matches tbl_B937 (X < 9)
            # and $2E is always in 0..17 (or unchanged if no marker matched).
            if all(not (self.ram[c] & ~ok) for c, ok in MARKERS):
                self.ram[0x2E] = self.ram[0x2E] | STAGES
            else:
                self.ram[0x2E] = ANY
            self.ram[0x21] = BYTE[0x82]
            self.clear_stack()
            self.forget()
            return self.implied("RTS")
        return super().instruction()

    def map_bank(self, addr):
        """Which 8 KiB of the ROM stand at an address."""
        n, size = self.program.board.bank(self.map, addr)
        return n * (size >> 13) + (addr % size >> 13)

    # --- frames

    def rest(self):
        """Stands at IDLE. Every widening below strictly adds states and never loses a reachable state."""
        require(self.pc == IDLE and self.nmi and not self.busy, "no place to wait")
        for c in NOISE + SOUND + SCRATCH + (LINES if self.lines else ()):
            self.ram[c] = ANY
        if not self.ram[0x20] & ~FOUR:
            # $0020 starts at 0 and only adds $44; keep multiples of 4 so $0201..$0203,X stay in $0200..$02FF.
            self.ram[0x20] = FOUR
        self.ram[FRAME] = ANY
        # Bytes in $0300..$03BF past the $00 end marker (written at index < $1D) are never read by 1F:ED27.
        hi_1d = max(1, self.ram[0x1D].bit_length() - 1)
        if hi_1d < 0xC0:
            self.ram.fill(0x300 + hi_1d, 0x3C0, ANY)
        self.ram.fill(SPRITES, SPRITES + 0x100, ANY)
        self.cut()
        self.lo = self.hi = 0

    def wake(self, splits=0, group=None):
        """One frame: the handler goes through the game's work. Gives back the states after it, at IDLE."""
        require(self.pc == IDLE and self.nmi and not self.busy, "the game doesn't wait")
        require(self.ram[0x1B] == BYTE[0], "the handler takes the game to be late")
        m, roof = self.copy(), self.roof
        m.frames += 1
        m.fresh, m.oam = False, None
        m.interrupt(exact=False)
        m.busy, m.roof = True, m.sp
        joins = JOINS_PASSWORD if m.ram[STATE] == BYTE[PASSWORD] else JOINS_BASE

        def sweep_key(s):
            stack = bytes(s.ram.ids[s.sp + 0x101:0x200])
            extra = s.ram.ids[0x2E] if s.ram[STATE] == BYTE[0x0E] else 0
            return (group(s), stack, extra) if group else (stack, extra)

        def tidy(t):
            require(t.at == RTI and t.nmi, "the handler leaves NMI off or exits unexpectedly")
            t.busy, t.roof, t.pc = False, roof, IDLE
            t.rest()

        start = list(explore.split(m, 0x2E)) if m.ram[STATE] == BYTE[0x0E] and sets.count(m.ram[0x2E]) > 1 else [m]
        return explore.sweep(start, RTI_END, joins, sweep_key, splits=splits, tidy=tidy)
