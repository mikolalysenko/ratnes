"""From a ROM image to what machine.h is compiled with: spec.h (the board and the opcode table), rom.bin
(program, characters and marks at waiting loops) and, from the places that a run has used, lifted.h.

All three are made from the game, so they stay out of the repository."""
import os, re, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import m6502
from m6502 import CYC, LEN, LOADS, MODES, OPS, RMW, STORES
from tools.kit import image

# mapper: (bus conflicts by submapper, as ratnes has them; bytes that the program can switch at once)
BOARDS = {0: (lambda s: False, 0x8000), 1: (lambda s: False, 0x4000), 2: (lambda s: s != 1, 0x4000), 3: (lambda s: s != 1, 0x8000), 4: (lambda s: False, 0x2000), 7: (lambda s: s == 2, 0x8000),
          11: (lambda s: s == 2, 0x8000), 34: (lambda s: True, 0x8000), 66: (lambda s: True, 0x8000)}
LOOK, POLL, COUNT, MIX, STIR = 1, 2, 3, 4, 255   # the marks at waiting loops, as in machine.h
COUNTED = dict(INX=3, DEX=4, INY=5, DEY=6) # short codes for a loop that gives up when this instruction has brought a register to 0
ALWAYS = 0x80                  # in a program that slice.h has changed: a branch that is always taken
# Only an absolute JMP or a relative branch can close one of the loops below.
LOOP_END = re.compile(b'[' + re.escape(bytes([0x4C, ALWAYS] + [op for op, mode in MODES.items() if mode == 'REL'])) + b']')


READS = {op for op in OPS if OPS[op] in LOADS and MODES[op] in ('AB', 'AX', 'AY')}


class Refused(Exception): pass


def places(data, what):
    at = data.find(what)
    while at >= 0:
        yield at
        at = data.find(what, at + 1)


class Game:
    def __init__(self, path, ram_code=False, phase=(0, 0), sound=None, wram=False):
        """sound: does the program hear of the sound chip's counters (RT_SOUND)? None: only if it holds a read of $4015.
        Whether it lets interrupts in is only known when it runs. wram: give the machine the cartridge's RAM? Many old
        headers name one that isn't there, so without it the machine stops at an access, and on the MMC1 and MMC3 it
        always has it."""
        try: i = self.file = image.read(path)
        except (image.ImageError, OSError) as e: raise Refused('%s: %s' % (path, e))
        self.mapper, self.sub, self.prg, self.chr = i.mapper, i.submapper, i.prg, i.chr
        self.vertical, self.sha, self.ram_code, self.phase = int(i.mirroring == 'vertical'), i.sha256, ram_code, phase
        if self.mapper not in BOARDS: raise Refused('mapper %d is not supported yet' % self.mapper)
        if i.mirroring == 'four': raise Refused('four-screen boards are not supported')
        if i.region != 'ntsc': raise Refused('only NTSC consoles are supported')
        for part, size in (('program', len(self.prg)), ('characters', len(self.chr))):
            if size & (size - 1): raise Refused('the size of the %s is not a power of two' % part)
        self.sound = any(self.prg[at - 1] in READS for at in places(self.prg, b'\x15\x40') if at) if sound is None else sound
        conflicts, self.window = BOARDS[self.mapper]
        self.conflicts = int(conflicts(self.sub))
        self.wram = i.prg_ram + i.prg_nvram
        if self.mapper == 4:
            if self.sub or self.wram not in (0, 8192): raise Refused('of the MMC3 boards only those with the usual chip and at most 8 KiB of RAM are supported')
        if self.mapper == 1:
            if self.wram not in (0, 8192) or len(self.prg) > 0x80000: raise Refused('MMC1 boards with more than 8 KiB of RAM or 512 KiB of program are not supported')
        if self.wram & (self.wram - 1) or 0 < self.wram < 256 or self.wram > 8192: raise Refused('%d bytes of RAM on the cartridge are not supported' % self.wram)
        if self.mapper == 34 and (self.sub == 1 or len(self.chr) > 8192): raise Refused('of the boards of mapper 34 only BNROM is supported')
        self.sliced, self.marks, self.waits_of = False, None, (None, None)
        self.left_out = self.wram if self.mapper not in (1, 4) and not wram else 0
        self.wram -= self.left_out

    def reduce(self, prg, sliced):
        """Another program in the place of this one: reduce.c. sliced: its NOPs take no time, and 0x80 is a branch that is
        always taken. The waiting loops stay those of the whole program."""
        self.marks = self.waits()
        self.prg, self.sliced = prg, sliced

    def without_reads(self):
        """For plain.h, which has no picture chip: a load from $2007 with the next one right behind it, whose byte nobody uses,
        reads the program instead. It takes as long."""
        prg = bytearray(self.prg)
        for load in 0xAD, 0xAE, 0xAC:
            for p in places(self.prg, bytes([load, 0x07, 0x20])):
                after = self.decode(p + 3) if self.decode(p) else None
                if after and OPS[after[0]] == OPS[load]: prg[p + 1:p + 3] = b'\xFA\xFF'
        self.prg = bytes(prg)

    # -- places: offsets into the program. A place can answer at more than one address if banks move.

    def slots(self, p):
        """The CPU addresses at which the program can see this place."""
        size = len(self.prg)
        if self.mapper in (0, 3): return [0x8000 + a for a in range(p, 0x8000, size)]
        if self.window == 0x8000: return [0x8000 + p % 0x8000]
        if self.mapper == 2: return [0x8000 + p % 0x4000] + ([0xC000 + p % 0x4000] if p >= size - 0x4000 else [])
        if self.mapper == 4: return [0x8000 + p % 0x2000, 0xA000 + p % 0x2000, 0xC000 + p % 0x2000] + ([0xE000 + p % 0x2000] if p >= size - 0x2000 else [])
        return [0x8000 + p % 0x4000, 0xC000 + p % 0x4000]

    def decode(self, p):
        """(opcode, mode, operand), or None where no whole instruction stands in this 8 KiB."""
        op = self.prg[p] if p < len(self.prg) else 0x02
        if op == ALWAYS and self.sliced and p % 0x2000 < 0x1FFF: return op, 'REL', self.prg[p + 1]
        if op not in OPS or p % 0x2000 + LEN[MODES[op]] > 0x2000: return None
        n = LEN[MODES[op]]
        return op, MODES[op], 0 if n == 1 else self.prg[p + 1] if n == 2 else self.prg[p + 1] | self.prg[p + 2] << 8

    def waits(self):
        """Marks for loops that only look at memory until an interrupt changes it, at the jump that closes the
        loop. They say where machine.h should look for a loop, no more: it checks what it finds."""
        if self.marks: return self.marks
        if self.waits_of[0] is self.prg: return self.waits_of[1]
        out, prg = bytearray(len(self.prg)), self.prg
        for hit in LOOP_END.finditer(prg):
            p = hit.start()
            d = self.decode(p)
            if not d: continue
            op, mode, arg = d
            if op == 0x4C and arg >= 0x8000: t = p - p % 0x2000 + arg % 0x2000
            elif mode == 'REL': t = p + 2 + (arg ^ 0x80) - 0x80
            else: continue
            if not 0 <= p - t <= 24 or t // 0x2000 != p // 0x2000: continue
            if op == 0x4C and p - t == 6 and prg[t] == 0xA5 and prg[t + 2] == 0x65 and prg[t + 4] == 0x85 and prg[t + 3] == prg[t + 5] != prg[t + 1]:
                out[p] = STIR
                continue
            out[p] = self.counts(t, p) or self.looks(t, p) or self.mixes(t, p)
        self.waits_of = prg, bytes(out)
        return self.waits_of[1]

    def looks(self, t, end):
        """LOOK or POLL if the loop from t to the jump at `end` only looks at memory (or at $2002) and settles after a turn, else 0.
        One of COUNTED if it also counts its turns in a register, and nothing but a branch at 0 depends on that."""
        q, wrote, needs, mark, count, counted = t, set(), set(), LOOK, 0, ''
        while q <= end:
            d = self.decode(q)
            if not d: return 0
            op, mode, arg = d
            what = OPS[op]
            if what in COUNTED and not count:
                count, counted = COUNTED[what], what[2].lower() + 'n'
                if counted[0] in wrote | needs: return 0
                wrote.add('z'); q += LEN[mode]
                continue
            if what not in EFFECT or (q != end and what == 'JMP'): return 0
            if what in LOADS and mode == 'AB' and arg & 0xE007 == 0x2002: mark = POLL
            elif what in LOADS and mode not in ('IMM', 'ZP') and not (mode == 'AB' and (arg < 0x2000 or arg >= 0x8000)): return 0
            reads, writes = EFFECT[what] if what != 'BRANCH' else (FLAG_OF[op >> 6], '')
            if set(reads) & set(counted) or counted[:1] in tuple(writes): return 0
            counted = counted.replace('n', '') if 'n' in writes else counted
            needs |= set(reads) - wrote
            wrote |= set(writes)
            if q == end: return 0 if needs & wrote or 'n' in counted or (count and 'z' in needs) else count or mark
            q += LEN[mode]
        return 0

    def counts(self, t, end):
        """COUNT, if the loop from t to the jump at `end` looks at $2002 and also counts its turns in X or Y, with a branch right
        behind that asks whether the count is 0. In bits 3 to 7 how far before `end` the counting stands."""
        q, wrote, needs, poll, where = t, set(), set(), 0, None
        while q <= end:
            d = self.decode(q)
            if not d: return 0
            op, mode, arg = d
            what = OPS[op]
            if what in COUNTING:
                after = self.decode(q + 1)
                if where is not None or not after or after[0] not in (0xD0, 0xF0): return 0
                where, own = q, COUNTING[what]
                q += 1
                if q == end: break # the branch that closes the loop asks for it
                q += 2
                continue
            if what not in EFFECT or (q != end and what == 'JMP'): return 0
            if what in LOADS and mode == 'AB' and arg & 0xE007 == 0x2002: poll = POLL
            elif what in LOADS and mode not in ('IMM', 'ZP') and not (mode == 'AB' and (arg < 0x2000 or arg >= 0x8000)): return 0
            reads, writes = EFFECT[what] if what != 'BRANCH' else (FLAG_OF[op >> 6], '')
            needs |= set(reads) - wrote
            wrote |= set(writes)
            q += LEN[mode]
        if where is None or not poll or q < end: return 0
        # nobody else has the register, and no flag of the turn before, or of the counting, is looked at
        if needs & (wrote | {own, 'n', 'z'}) or own in wrote or (where + 1 != end and not self.flags_again(where + 3, end)): return 0
        return COUNT | end - where << 3

    def flags_again(self, q, end):
        """Does an instruction from q on set N and Z before anything looks at them, and before the jump at `end`?"""
        while q < end:
            op, mode, arg = self.decode(q)
            reads, writes = EFFECT[OPS[op]] if OPS[op] != 'BRANCH' else (FLAG_OF[op >> 6], '')
            if set(reads) & {'n', 'z'} or OPS[op] == 'BRANCH': return False
            if 'z' in writes: return True
            q += LEN[mode]
        return False

    def mixes(self, t, end):
        """MIX, if every turn of the loop from t to the jump at `end` changes one byte of the RAM, always the same, and the way
        through the loop doesn't hang on that byte or on a register that counts: then the program goes round until somebody
        else changes memory. With POLL if it looks at $2002, and in bits 3 to 7 how far before `end` the instruction
        stands that changes the byte."""
        loop, q = [], t
        while q <= end:
            d = self.decode(q)
            if not d or OPS[d[0]] not in CHANGES or (q != end and OPS[d[0]] == 'JMP'): return 0
            loop.append((q,) + d)
            q += LEN[d[1]]
        changes = [(q, arg) for q, op, mode, arg in loop if OPS[op] in STORES or OPS[op] in RMW and mode != 'ACC']
        if q != end + LEN[loop[-1][2]] or len(changes) != 1 or changes[0][1] >= 0x2000: return 0
        where, byte = changes[0][0], changes[0][1] % 0x800
        poll, needs, wrote, steps, sure = 0, set(), set(), [], True
        for q, op, mode, arg in loop:
            what = OPS[op]
            reads, writes = map(set, CHANGES[what] if what != 'BRANCH' else (FLAG_OF[op >> 6], ''))
            if mode == 'ACC': reads.add('a'); writes.add('a')
            if mode in ('ZX', 'AX'): reads.add('x')
            if mode in ('ZY', 'AY'): reads.add('y')
            hangs = q == where and what in RMW # does it read the byte?
            if q == where and mode not in ('ZP', 'AB'): return 0
            if what in LOADS and mode != 'IMM':
                last = arg + (255 if mode in ('AX', 'AY') else 0)
                if mode == 'AB' and arg & 0xE007 == 0x2002: poll = POLL
                elif mode in ('IX', 'IY') or not (last < 0x2000 or 0x8000 <= arg and last < 0x10000): return 0
                elif arg < 0x2000: hangs = mode not in ('ZP', 'AB') or arg % 0x800 == byte
            steps.append((what, reads, writes, hangs, sure))
            needs |= reads - wrote
            if sure: wrote |= writes
            if what == 'BRANCH' and q != end and t <= q + 2 + (arg ^ 0x80) - 0x80 <= end: sure = False # what follows may be left out
        changed = set().union(*(writes for _, _, writes, _, _ in steps))
        on = needs & changed # the registers and flags that hang on the byte, or on the turn before
        for _ in range(2):
            for what, reads, writes, hangs, sure in steps:
                hangs = hangs or bool(reads & on)
                if hangs and what == 'BRANCH': return 0
                if hangs: on |= writes
                elif sure: on -= writes
        return MIX | poll | end - where << 3

    def spec(self):
        return ('#define RT_MAPPER %d\n#define RT_PRG 0x%X\n#define RT_CHR 0x%X\n#define RT_MIRROR %d\n#define RT_WRAM %d\n#define RT_CONFLICTS %d\n#define RT_RAM_CODE %d\n#define RT_DOT_OFFSET %d\n#define RT_GET_FIRST %d\n#define RT_SOUND %d\n#define RT_WRAM_LEFT_OUT %d\n#define RT_SLICED %d\n'
                % ((self.mapper, len(self.prg), len(self.chr), self.vertical, self.wram, self.conflicts, self.ram_code) + self.phase + (self.sound, self.left_out > 0, self.sliced))) + m6502.table()

    def image(self): return self.prg + (self.chr or bytes(16)) + self.waits()


# what an instruction reads and writes among the registers and flags, for those that a waiting loop may hold
FLAG_OF = {0: 'n', 1: 'v', 2: 'c', 3: 'z'}
EFFECT = dict(LDA=('', 'anz'), LDX=('', 'xnz'), LDY=('', 'ynz'), CMP=('a', 'cnz'), CPX=('x', 'cnz'), CPY=('y', 'cnz'), BIT=('a', 'nzv'), AND=('a', 'anz'), ORA=('a', 'anz'),
              EOR=('a', 'anz'), TAX=('a', 'xnz'), TAY=('a', 'ynz'), TXA=('x', 'anz'), TYA=('y', 'anz'), CLC=('', 'c'), SEC=('', 'c'), CLV=('', 'v'), NOP=('', ''), BRANCH=('', ''), JMP=('', ''))
COUNTING = dict(INX='x', DEX='x', INY='y', DEY='y')
# ... or a loop that changes a byte
CHANGES = dict(EFFECT, STA=('a', ''), STX=('x', ''), STY=('y', ''), INC=('', 'nz'), DEC=('', 'nz'), ASL=('', 'cnz'), LSR=('', 'cnz'), ROL=('c', 'cnz'), ROR=('c', 'cnz'),
               ADC=('ac', 'acnvz'), SBC=('ac', 'acnvz'), INX=('x', 'xnz'), INY=('y', 'ynz'), DEX=('x', 'xnz'), DEY=('y', 'ynz'))
