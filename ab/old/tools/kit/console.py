"""The console around the processor of lift.py, as rules for its ports: what a game's frame loop needs.

    m = Console(program)
    m.run(...)                      # NMI off: no interrupt can come
    m.wait_for_blank()              # the program spins on $2002 until the vertical blank
    for t in m.blank(): ...         # NMI on, and the program spins at m.pc until its handler has run

Time is counted from the start of the last vertical blank: `lo` and `hi` are the least and the most cycles since
then, `frames` counts blanks. The rules give a lower bound in frames, so what isn't known must never save time:

  - with NMI on, a state that could still run when the next blank starts is `Rejected`. The caller cuts the game's
    frame at its waits, where it doesn't matter at which instruction of the loop the interrupt comes;
  - a wait may miss a blank that has passed. That costs the real program more frames than are counted;
  - $2002 reads as any value, so both sides of every test of it are followed;
  - NMI goes on only when the flag has been read in this blank, so none comes at once;
  - sample playback, whose fetches would add cycles, is an error, and so is an IRQ.

Everything here is for NTSC. A game's own subclass adds places (`traps`), bytes (`guard`) and what it knows about
the sprite-zero flag. tests/test_kit_console.py tries the rules on made-up programs.

https://www.nesdev.org/wiki/PPU_registers
https://www.nesdev.org/wiki/PPU_frame_timing
https://www.nesdev.org/wiki/NMI
https://www.nesdev.org/wiki/Controller_reading
https://www.nesdev.org/wiki/DMA
https://www.nesdev.org/wiki/APU
"""
from tools.kit import explore, sets
from tools.kit.lift import ANY, NO, NOWHERE, YES, Machine, mute_ports, require, single
from tools.kit.sets import HIGH

# UNPINNED, rounded outwards. A frame has 89,341 or 89,342 dots, and a cycle three.
LONG = 29781
SAFE = 29760            # nothing that must be done before the next blank may end later
FLAG = 2300             # the flag stays up for 20 lines, and a wait sees it a few cycles later
SLACK = 16              # from the blank to the first instruction of the handler, at most, beside the 7 cycles
SPIN = 32               # one turn of a waiting loop
# A standard pad, or nothing, in either port: D1 to D4 are low. The upper bits are what the bus held.
PORT = sets.setof(v for v in range(256) if not v & 0x1E)


class Console(Machine):
    # The ports for which io_read and io_write below do nothing. A subclass that adds a rule for one takes it out.
    mute = mute_ports([0x2000, 0x2001, 0x2003, 0x2004, 0x2005, 0x2006, 0x2007, *range(0x4000, 0x4016), 0x4020],
                      [0x2002, 0x2005, 0x2006, 0x2007, *range(0x4000, 0x4014), 0x4017, 0x4020])
    nmi = False         # PPUCTRL has it on
    fresh = False       # the blank flag has been read since the last blank
    frames = 0
    busy = False        # in the handler
    oam = None          # OAMADDR, if it was set in this blank
    display = None      # whether PPUMASK shows anything, or None
    strobe = False
    reads = None        # how often each port was read since the strobe, or None

    def group(self):
        return super().group() + (self.nmi, self.fresh, self.busy, self.oam, self.display, self.strobe, self.reads)

    # --- ports

    def io_write(self, addr, value):
        reg = 0x2000 | addr & 7 if addr < 0x4000 else addr
        if reg == 0x2000:
            require(sets.count(value) == 1 or not (value & HIGH and value & ~HIGH), "NMI may go on or off at $%04X" % self.at)
            self.switch_nmi(bool(value & HIGH))
        elif reg == 0x2001:
            shown = {bool(v & 0x18) for v in sets.bits(value)}
            self.display = shown.pop() if len(shown) == 1 else None
        elif reg == 0x2003:
            self.oam = single(value)
        elif reg == 0x2004:
            self.oam = None
        elif reg == 0x4014:
            self.sprite_dma(value)
        elif reg == 0x4016:
            self.write_strobe(single(value) & 1)
        elif reg == 0x4015:
            require(not any(v & 16 for v in sets.bits(value)), "sample playback at $%04X" % self.at)
        elif 0x6000 <= addr:
            require(not self.program.image.prg_ram and not self.program.image.prg_nvram, "cartridge RAM: say cartridge=True")
        # What is left changes only the picture or the sound, or goes to an address where these boards have nothing.

    def io_read(self, addr):
        reg = 0x2000 | addr & 7 if addr < 0x4000 else addr
        if reg == 0x2002:
            self.fresh = True
        elif reg in (0x4016, 0x4017):
            return self.read_pad(reg - 0x4016)
        elif 0x6000 <= addr:
            require(not self.program.image.prg_ram and not self.program.image.prg_nvram, "cartridge RAM: say cartridge=True")
        return ANY

    def switch_nmi(self, on):
        require(self.hi < SAFE or not (on or self.nmi), "NMI is switched while the next blank may start")
        require(self.nmi or not on or self.fresh, "NMI goes on while the blank flag may be up")
        self.nmi = on
        self.ceiling = SAFE if on else Machine.ceiling

    def sprite_dma(self, page):
        self.spend(513, 514)
        self.oam = None

    def write_strobe(self, on):
        self.strobe, self.reads = bool(on), None if on else (0, 0) if self.strobe else self.reads

    def read_pad(self, port):
        """One bit of a controller. A pad gives eight buttons and then 1."""
        if self.reads is None:          # strobed, or never: A, or anything
            return PORT
        n = self.reads[port]
        self.reads = tuple(k + (i == port) for i, k in enumerate(self.reads))
        return self.button(port, n) if n < 8 else PORT

    def button(self, port, n):
        """The bit of one button, from A (0) to Right (7). A subclass can rule buttons out, or tell cases apart."""
        return PORT

    # --- blanks

    def wait_for_blank(self, behind=5):
        """Stands at a loop that reads $2002 until bit 7 is set, with NMI off; goes on `behind` bytes later. For a loop
        that isn't the usual LDA or BIT $2002, BPL, the caller gives its length, and has to know that it is one."""
        require(behind != 5 or self.pc >= 0x8000 and wait_at(self.program, self.map, self.pc) == "flag", "no wait for the flag at $%04X" % self.pc)
        require(not self.nmi and not self.busy, "a wait for the flag with NMI on")
        require(self.fresh or self.frames == 0, "the flag may be left from an earlier blank")
        self.settle()
        # As many blanks as fit into the time that has surely passed; each of them could have been missed.
        self.frames += max(1, (self.lo - FLAG + LONG - 1) // LONG)
        self.lo, self.hi = 0, SPIN if self.hi < SAFE else FLAG
        self.fresh, self.oam = True, None
        self.a = HIGH
        self.fn, self.fz = YES, NO
        self.pc += behind

    def blank(self, turn=SPIN, splits=0):
        """NMI is on and the program spins at `pc`, wherever in the loop: the handler runs. Returns the states after it,
        at the start of the loop, with all registers unknown; this one is used up. The interrupt may have come after the loop had looked,
        so up to `turn` cycles, one round of the loop, are added to `hi`."""
        require(self.nmi and not self.busy and self.hi < SAFE, "no wait for an NMI")
        resume, roof = self.pc, self.roof
        self.frames += 1
        self.fresh = False
        self.oam = None
        self.lo, self.hi = 0, SLACK
        self.interrupt(exact=False)
        self.busy, self.roof = True, self.sp
        out = []
        for m in explore.paths([self], NOWHERE, splits):
            require(m.nmi and m.hi < SAFE, "the handler leaves NMI off, or lasts until the next one")
            m.busy, m.roof, m.pc = False, roof, resume
            m.spend(0, turn)
            m.forget()
            out.append(m)
        return out

    def implied(self, name):
        if name != "RTI" or not self.busy:
            require(name != "TXS" or not self.busy, "the handler moves the stack")
            return super().implied(name)
        require(self.sp == self.roof, "the handler leaves something on the stack")
        self.sp += 3
        self.halt = True

    def cut(self):
        """The registers and what lies below the stack pointer don't matter here: forgets them, so states meet."""
        self.forget()
        self.clear_stack()


def wait_at(program, state, at):
    """What the loop at an address waits for: "flag" for $2002, "byte" for a byte of RAM, "idle" for a jump to itself,
    None if it isn't one of these."""
    code = [program.board.byte(state, at + i) for i in range(5)]
    if None in code:
        return None
    if code[0] in (0xAD, 0x2C) and code[1:] == [0x02, 0x20, 0x10, 0xFB]:
        return "flag"
    if code[0] in (0xA5, 0xA6, 0xA4) and code[2] in (0xF0, 0xD0, 0x10, 0x30) and code[3] == 0xFC:
        return "byte"
    if code[0] in (0xAD, 0xAE, 0xAC) and code[2] < 8 and code[3] in (0xF0, 0xD0, 0x10, 0x30) and code[4] == 0xFB:
        return "byte"
    return "idle" if code[0] == 0x4C and code[1] | code[2] << 8 == at else None


def loops(program, state=None):
    """Places that look like waits: {address: kind}, see `wait_at`. What a game really waits for has to be checked;
    `state` is the board's, by default at power-on."""
    state = program.board.start if state is None else state
    found = ((at, wait_at(program, state, at)) for at in range(0x8000, 0xFFFA))
    return {at: kind for at, kind in found if kind}
