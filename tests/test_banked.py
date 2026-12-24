"""tools/banked: the step interpreter for NROM and MMC1 games, on images made here.

The game switches banks, copies a routine to cartridge RAM and runs it there, and reads a controller.
A second image has a handler of adjustable length, to put the next NMI into the few instructions
between switching NMI on and the RTI, where the handlers nest; `ratnes` says what a console does.
"""
import os
import re
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SWITCH = 0xFF00  # A = bank: five writes to the MMC1's last register


def mmc1_write(addr):
    """STA addr; LSR A; four times more; RTS."""
    out = b""
    for i in range(5):
        out += bytes([0x8D, addr & 0xFF, addr >> 8]) + (b"\x4A" if i < 4 else b"\x60")
    return out


def image(banks, fixed, nmi, reset=0xC000):
    """`banks`: code at $8000 of each switched bank. `fixed`: {address: bytes} in the last one."""
    prg = bytearray()
    for code in banks:
        prg += bytes(code) + b"\xEA" * (0x4000 - len(code))
    last = bytearray(b"\xEA" * 0x4000)
    fixed = dict(fixed)
    fixed[SWITCH] = mmc1_write(0xE000)
    fixed[0xFFFA] = bytes([nmi & 0xFF, nmi >> 8, reset & 0xFF, reset >> 8, reset & 0xFF, reset >> 8])
    for at, code in fixed.items():
        last[at - 0xC000:at - 0xC000 + len(code)] = code
    return harness.ines(bytes(prg) + bytes(last), mapper=1, flags6=2)


WAIT = bytes([0x2C, 0x02, 0x20, 0x10, 0xFB])  # BIT $2002; BPL back
START = bytes([0x78, 0xD8, 0xA2, 0xFF, 0x9A, 0xA9, 0x00, 0x8D, 0x00, 0x20]) + WAIT + WAIT


def bank_game():
    # Bank n: LDA #n; STA $20,X with X = n; JSR $6100; RTS
    banks = [bytes([0xA9, 0x10 + n, 0x95, 0x20, 0x20, 0x00, 0x61, 0x60]) for n in range(3)]
    ram_code = bytes([0xE6, 0x30, 0xEE, 0x00, 0x62, 0x60])  # INC $30; INC $6200; RTS
    reset = START
    for i, b in enumerate(ram_code):
        reset += bytes([0xA9, b, 0x8D, i, 0x61])
    reset += bytes([0xA9, 0x80, 0x8D, 0x00, 0x20])
    idle = 0xC000 + len(reset)
    reset += bytes([0x4C, idle & 0xFF, idle >> 8])
    nmi = bytes([0xA9, 0x00, 0x8D, 0x00, 0x20])               # NMI off
    nmi += bytes([0xA2, 0x01, 0x8E, 0x16, 0x40, 0xCA, 0x8E, 0x16, 0x40])  # strobe
    nmi += bytes([0xA0, 0x08, 0xAD, 0x16, 0x40, 0x4A, 0x26, 0x31, 0x88, 0xD0, 0xF7])  # 8 bits to $31
    for n in range(3):
        nmi += bytes([0xA9, n, 0x20, 0x00, 0xFF, 0xA2, n, 0x20, 0x00, 0x80])
    nmi += bytes([0xAD, 0x02, 0x20, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40])
    return image(banks, {0xC000: reset, 0xD000: nmi}, nmi=0xD000)


def nesting_game(delay):
    """$10 counts handlers begun, $13 handlers finished, $11 is the lowest stack pointer at an entry."""
    reset = START + bytes([0xA9, 0xFF, 0x85, 0x11, 0xA9, 0x80, 0x8D, 0x00, 0x20])
    idle = 0xC000 + len(reset)
    reset += bytes([0x4C, idle & 0xFF, idle >> 8])
    nmi = bytes([0xE6, 0x10, 0xBA, 0xE4, 0x11, 0xB0, 0x02, 0x86, 0x11, 0xA9, 0x00, 0x8D, 0x00, 0x20])
    # 22 rounds of 256 * 5 + 4 cycles, then 5 a round, then 0 to 4 with 2- and 3-cycle instructions
    outer, rest = divmod(delay, 1284)
    inner, odd = divmod(rest, 5)
    nmi += bytes([0xA0, outer, 0xA2, 0x00, 0xCA, 0xD0, 0xFD, 0x88, 0xD0, 0xF8])
    nmi += bytes([0xA2, inner, 0xCA, 0x10, 0xFD])
    nmi += {0: b"", 1: b"\xA5\x00\xEA", 2: b"\xEA", 3: b"\xA5\x00", 4: b"\xEA\xEA"}[odd]
    nmi += bytes([0xAD, 0x02, 0x20, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x85, 0x12, 0xE6, 0x13, 0x40])
    return image([b"\x60"], {0xC000: reset, 0xD000: nmi}, nmi=0xD000)


def every_opcode(seed):
    """A handler with every official opcode but BRK, in random order with random operands; what each
    instruction leaves in A, X, Y and the flags goes into a checksum in RAM."""
    import random
    rnd = random.Random(seed)
    one = [0x0A, 0x2A, 0x4A, 0x6A, 0xAA, 0xA8, 0x8A, 0x98, 0xE8, 0xC8, 0xCA, 0x88, 0x18, 0x38, 0x58, 0x78, 0xB8, 0xD8, 0xF8, 0xEA, 0xBA]
    two = [b + lo for b in (0x00, 0x20, 0x40, 0x60, 0xA0, 0xC0, 0xE0) for lo in (1, 5, 9, 0x11, 0x15)]
    two += [0x06, 0x16, 0x26, 0x36, 0x46, 0x56, 0x66, 0x76, 0xC6, 0xD6, 0xE6, 0xF6, 0x24, 0xA2, 0xA6, 0xB6, 0xA0, 0xA4, 0xB4, 0xC0, 0xC4, 0xE0, 0xE4]
    two += [0x81, 0x84, 0x85, 0x86, 0x91, 0x94, 0x95, 0x96]
    three = [b + lo for b in (0x00, 0x20, 0x40, 0x60, 0xA0, 0xC0, 0xE0) for lo in (0x0D, 0x19, 0x1D)]
    three += [0x0E, 0x1E, 0x2E, 0x3E, 0x4E, 0x5E, 0x6E, 0x7E, 0xCE, 0xDE, 0xEE, 0xFE, 0x2C, 0xAC, 0xAE, 0xBC, 0xBE, 0xCC, 0xEC]
    three += [0x8C, 0x8D, 0x8E, 0x99, 0x9D]
    # Pointers at even places in $40-$5F lead to $0300-$06FF; operands stay in $60-$7F, indexes below 32.
    nmi = bytes([0xA9, 0x00, 0x8D, 0x00, 0x20])
    for i in range(16):
        nmi += bytes([0xA9, rnd.randrange(256), 0x85, 0x40 + 2 * i, 0xA9, 3 + i % 3, 0x85, 0x41 + 2 * i])
    branches = [0x10, 0x30, 0x50, 0x70, 0x90, 0xB0, 0xD0, 0xF0]
    store = [0x81, 0x91]
    for _ in range(2):
        ops = one + two + three + branches + [0x20, 0x48, 0x08]
        rnd.shuffle(ops)
        for op in ops:
            nmi += bytes([0xA2, 2 * rnd.randrange(4), 0xA0, rnd.randrange(32)])  # LDX, LDY
            nmi += bytes([0xA5, 0x7F, 0x69, rnd.randrange(256)])                  # LDA sum; ADC #
            if op in one:
                nmi += bytes([op])
            elif op in store or op & 0x1F in (0x01, 0x11):
                nmi += bytes([op, 0x40 + 2 * rnd.randrange(12)])
            elif op in two:
                nmi += bytes([op, 0x60 + rnd.randrange(24)])
            elif op in three:
                nmi += bytes([op, rnd.randrange(256), 3 + rnd.randrange(3)])
            elif op in branches:
                nmi += bytes([op, 2, 0xE6, 0x7E])                                  # over INC $7E, or not
            elif op == 0x20:
                nmi += bytes([0x20, 0x00, 0xFE])                                   # JSR to an RTS
            else:
                nmi += bytes([op, {0x48: 0x68, 0x08: 0x28}[op]])                   # PHA PLA, PHP PLP
            nmi += bytes([0x08, 0x45, 0x7F, 0x85, 0x7F, 0x8A, 0x45, 0x7F, 0x85, 0x7F, 0x98, 0x45, 0x7F, 0x85, 0x7F])
            nmi += bytes([0x68, 0x45, 0x7F, 0x85, 0x7F])                          # A, X, Y and P into the sum
    nmi += bytes([0xAD, 0x02, 0x20, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40])
    assert len(nmi) < 0x2D00
    reset = START + bytes([0xA9, 0x80, 0x8D, 0x00, 0x20])
    idle = 0xC000 + len(reset)
    reset += bytes([0x4C, idle & 0xFF, idle >> 8])
    return image([b"\x60"], {0xC000: reset, 0xD000: nmi, 0xFE00: b"\x60"}, nmi=0xD000)


def page_branches():
    """Every branch across the end of a page, forwards and backwards, taken and not; $7E counts the
    branches not taken: 16 a step."""
    at, code = 0xD000, bytearray([0xA9, 0x00, 0x8D, 0x00, 0x20])

    def jump_to(addr):
        code.extend([0x4C, addr & 0xFF, addr >> 8])
        code.extend(bytes(addr - at - len(code)))

    for op in (0x10, 0x30, 0x50, 0x70, 0x90, 0xB0, 0xD0, 0xF0):
        for flags in (0x04, 0xC7):                     # N, V, C, Z all clear, all set
            page = (at + len(code) + 11 + 0xFF) & 0xFF00  # room for a JMP and the 8 bytes before it
            jump_to(page - 0x08)                       # LDA #; PHA; PLP; branch at FC over INC $7E
            code.extend([0xA9, flags, 0x48, 0x28, op, 0x02, 0xE6, 0x7E])
            on = page + 0x104
            jump_to(page + 0xF3)
            code.extend([0xA9, flags, 0x48, 0x28, 0x4C, 0x00, (page >> 8) + 1])
            code.extend([0x4C, on & 0xFF, on >> 8, 0, 0, 0])  # at FA: the target
            code.extend([op, 0xF8, 0xE6, 0x7E])        # at 00: back to FA, or on to INC $7E
    code.extend([0xAD, 0x02, 0x20, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40])
    assert len(code) < 0x2F00
    reset = START + bytes([0xA9, 0x80, 0x8D, 0x00, 0x20])
    idle = 0xC000 + len(reset)
    reset += bytes([0x4C, idle & 0xFF, idle >> 8])
    return image([b"\x60"], {0xC000: reset, 0xD000: bytes(code)}, nmi=0xD000)


def as_nrom(rom):
    """The same program without a mapper: bank 0 at $8000 and the last at $C000, no cartridge RAM."""
    rom = bytearray(rom)
    assert rom[4] == 2
    rom[6] &= 0x0F
    return bytes(rom)


def patching_game():
    """The routine in cartridge RAM changes the operand of its own first instruction. And cartridge RAM
    is switched off for a store and a load, which then reads the open bus: $62."""
    ram_code = bytes([0xE6, 0x30, 0xEE, 0x01, 0x61, 0xA5, 0x30, 0x60])  # INC $30..; INC $6101; LDA $30; RTS
    reset = START
    for i, b in enumerate(ram_code):
        reset += bytes([0xA9, b, 0x8D, i, 0x61])
    reset += bytes([0xA9, 0x80, 0x8D, 0x00, 0x20])
    idle = 0xC000 + len(reset)
    reset += bytes([0x4C, idle & 0xFF, idle >> 8])
    nmi = bytes([0xA9, 0x00, 0x8D, 0x00, 0x20, 0x20, 0x00, 0x61])
    nmi += bytes([0xA9, 0x10, 0x20, 0x00, 0xFF, 0xEE, 0x00, 0x62, 0xAD, 0x00, 0x62, 0x18, 0x65, 0x20, 0x85, 0x20])
    nmi += bytes([0xA9, 0x00, 0x20, 0x00, 0xFF, 0xEE, 0x00, 0x62, 0xAD, 0x00, 0x62, 0x85, 0x21])
    nmi += bytes([0xAD, 0x02, 0x20, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40])
    return image([b"\x60"], {0xC000: reset, 0xD000: nmi}, nmi=0xD000)


def rooms_game():
    """$10 = the player's place 0-5, $11 = the room, $12 = steps left of the change to the next room.
    Right moves one place a step; the sixth place is the next room. Between places 3 and 4 is a gate
    that is shut for eight of sixteen steps ($42 counts), as long as the object $40 is there."""
    code, labels, refs = bytearray(), {}, []

    def op(*b): code.extend(b)

    def branch(opcode, label):
        op(opcode, 0)
        refs.append((len(code), label))

    op(0xA9, 0x00, 0x8D, 0x00, 0x20)
    op(0xA2, 0x01, 0x8E, 0x16, 0x40, 0xCA, 0x8E, 0x16, 0x40)
    op(0xA0, 0x08, 0xAD, 0x16, 0x40, 0x4A, 0x26, 0x31, 0x88, 0xD0, 0xF7)  # the last bit read is Right
    op(0xE6, 0x42, 0xA5, 0x12)
    branch(0xF0, "play")
    op(0xC6, 0x12)
    branch(0x10, "done")                                   # always: $12 was 1 to 5
    labels["play"] = len(code)
    op(0xA5, 0x31, 0x29, 0x01)
    branch(0xF0, "done")
    op(0xA5, 0x10, 0xC9, 0x03)
    branch(0xD0, "move")
    op(0xA5, 0x40)
    branch(0xF0, "move")
    op(0xA5, 0x42, 0x29, 0x08)
    branch(0xD0, "done")
    labels["move"] = len(code)
    op(0xE6, 0x10, 0xA5, 0x10, 0xC9, 0x06)
    branch(0xD0, "done")
    op(0xA9, 0x00, 0x85, 0x10, 0xE6, 0x11, 0xA9, 0x05, 0x85, 0x12)
    labels["done"] = len(code)
    op(0xAD, 0x02, 0x20, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40)
    for at, label in refs:
        code[at - 1] = (labels[label] - at) & 0xFF
    reset = START + bytes([0xA9, 0x01, 0x85, 0x40, 0xA9, 0x80, 0x8D, 0x00, 0x20])
    idle = 0xC000 + len(reset)
    reset += bytes([0x4C, idle & 0xFF, idle >> 8])
    return image([b"\x60"], {0xC000: reset, 0xD000: bytes(code)}, nmi=0xD000)


LOCK = (0x01, 0x04, 0x01, 0x08)  # Right, Down, Right, Up, as $31 has them


def lock_game():
    """$50 counts how much of the sequence LOCK was pressed; other buttons change nothing. After the last one the handler
    never ends. B alone before it sets $51, and then the game takes no input any more. $52 = the buttons."""
    code, labels, refs = bytearray(), {}, []

    def branch(opcode, label):
        code.extend((opcode, 0))
        refs.append((len(code), label))

    code.extend([0xA9, 0x00, 0x8D, 0x00, 0x20, 0xA2, 0x01, 0x8E, 0x16, 0x40, 0xCA, 0x8E, 0x16, 0x40])
    code.extend([0xA0, 0x08, 0xAD, 0x16, 0x40, 0x4A, 0x26, 0x31, 0x88, 0xD0, 0xF7])
    code.extend([0xA5, 0x51])
    branch(0xD0, "done")
    code.extend([0xA5, 0x31, 0x85, 0x52, 0xA6, 0x50, 0xDD, 0x00, 0xD1])  # CMP $D100,X
    branch(0xD0, "other")
    code.extend([0xE6, 0x50, 0xA5, 0x50, 0xC9, len(LOCK)])
    branch(0xD0, "done")
    labels["hang"] = 0xD000 + len(code)
    code.extend([0x4C, labels["hang"] & 0xFF, labels["hang"] >> 8])
    labels["other"] = len(code)
    code.extend([0xE0, len(LOCK) - 1])
    branch(0xD0, "done")
    labels["late"] = 0xD000 + len(code)                    # comes only after the first three
    code.extend([0xC9, 0x40])
    branch(0xD0, "done")
    code.extend([0xE6, 0x51])
    labels["done"] = len(code)
    code.extend([0xAD, 0x02, 0x20, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40])
    for at, label in refs:
        code[at - 1] = (labels[label] - at) & 0xFF
    reset = START + bytes([0xA9, 0x80, 0x8D, 0x00, 0x20])
    idle = 0xC000 + len(reset)
    reset += bytes([0x4C, idle & 0xFF, idle >> 8])
    return image([b"\x60"], {0xC000: reset, 0xD000: bytes(code), 0xD100: bytes(LOCK)}, nmi=0xD000), labels


def rooms_steps(ram, gate):
    """Least steps to room 2 from this RAM: Right is never worse than waiting."""
    place, room, change, count = ram[0x10], ram[0x11], ram[0x12], ram[0x42]
    steps = 0
    while room < 2:
        steps, count = steps + 1, count + 1
        if change:
            change -= 1
        elif not (place == 3 and gate and count & 8):
            place += 1
            if place == 6:
                place, room, change = 0, room + 1, 5
    return steps


GAME_FILE = """
static int even; /* an extra condition for the goal: the counter $42 is even */
static int game_option(const char *o, char *v) { if (strcmp(o, "--even")) return 0; even = atoi(v); return 1; }
static int game_goal(const uint8_t *ram) { return !even || !(ram[0x42] & 1); }
static int game_keep(const uint8_t *ram) { return ram[0x11] < 3; }
static uint32_t game_rest(const uint8_t *ram, uint32_t rest) { (void)ram; return rest; }
static void game_show(const uint8_t *ram) { printf(" | place %d", ram[0x10]); }
"""


class Banked(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        harness.need_c()
        cls.dir = tempfile.TemporaryDirectory(prefix="banked_")
        subprocess.run(["make", "-s", "-C", os.path.join(ROOT, "tools", "banked"), "OUT=" + cls.dir.name], check=True)
        cls.tool = os.path.join(cls.dir.name, "banked")

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def path(self, name, data):
        p = os.path.join(self.dir.name, name)
        with open(p, "wb") as f:
            f.write(data)
        return p

    def run_tool(self, rom, *args):
        r = subprocess.run([self.tool, "run", rom, *args], capture_output=True, text=True, timeout=120)
        return r.returncode, r.stdout

    def test_banks_and_code_in_cartridge_ram(self):
        rom = self.path("banks.nes", bank_game())
        pads = self.path("pads.txt", b"00 00\n" * 20 + b"81 00\n" * 100)
        writers = os.path.join(self.dir.name, "writers.txt")
        rc, out = self.run_tool(rom, "--pads", pads, "--steps", "40", "--peek", "20,21,22,30,31,6200", "--writers", writers)
        self.assertEqual(rc, 0, out)
        self.assertIn("0020=10 0021=11 0022=12 0030=78 0031=81 6200=78", out)
        with open(writers) as f:
            text = f.read()
        self.assertIn("01:8002 0021-0021 40", text)      # the store in bank 1 has a place of its own
        self.assertIn("wram:6102 6200-6200 120", text)   # and so has one that runs from cartridge RAM

    def test_both_loops_agree(self):
        # The same games through the fast loop and through the reference loop: state, cycles, stack.
        import random
        rnd = random.Random(7)
        pads = self.path("rnd.txt", b"".join(b"%02x %02x\n" % (rnd.randrange(256), rnd.randrange(256)) for _ in range(400)))
        games = [("a.nes", bank_game()), ("b.nes", nesting_game(29700)), ("pages.nes", page_branches())]
        games += [("op%d.nes" % seed, every_opcode(seed)) for seed in range(8)]
        for name, rom in games:
            path, seen = self.path(name, rom), []
            for extra in ([], ["--plain-loop"]):
                state = os.path.join(self.dir.name, "state.bin")
                rc, out = self.run_tool(path, "--pads", pads, "--steps", "300", "--save", state, *extra)
                self.assertEqual(rc, 0, out)
                with open(state, "rb") as f:
                    seen.append((out, f.read()))
            self.assertEqual(seen[0], seen[1], name)

    def test_translated_code_agrees(self):
        # Programs made into C by translate.py, from the places seen in two steps only, against the interpreter.
        import random
        rnd = random.Random(11)
        pads = self.path("rnd.txt", b"".join(b"%02x %02x\n" % (rnd.randrange(256), rnd.randrange(256)) for _ in range(400)))
        games = [("banks", bank_game(), 0.99), ("nest", nesting_game(29700), 0.9), ("pages", page_branches(), 0.9), ("patch", patching_game(), 0.0)]
        games += [("op%d" % seed, every_opcode(seed), 0.9) for seed in range(3)]
        games += [("nrom", as_nrom(every_opcode(5)), 0.9), ("nrom2", as_nrom(page_branches()), 0.9)]
        for name, rom, least in games:
            path = self.path(name + ".nes", rom)
            cover, first, code = (os.path.join(self.dir.name, name + end) for end in (".cover", ".first", ".inc"))
            rc, out = self.run_tool(path, "--pads", pads, "--steps", "2", "--cover", cover, "--save", first)
            self.assertEqual(rc, 0, out)
            wram = [] if name.startswith("nrom") else ["--wram", first]
            subprocess.run([sys.executable, os.path.join(ROOT, "tools", "banked", "translate.py"), path, "--cover", cover, "--out", code, *wram],
                           check=True, stdout=subprocess.DEVNULL)
            built = os.path.join(self.dir.name, name)
            subprocess.run(["make", "-s", "-C", os.path.join(ROOT, "tools", "banked"), "OUT=" + built, "CODE=" + code,
                            "CFLAGS=-O2 -Wall -Wextra -Werror -std=gnu11", built + "/banked"], check=True)
            seen = []
            for tool in (self.tool, os.path.join(built, "banked")):
                state = os.path.join(self.dir.name, "state.bin")
                r = subprocess.run([tool, "run", path, "--pads", pads, "--steps", "300", "--save", state], capture_output=True, text=True, timeout=120)
                self.assertEqual(r.returncode, 0, name + r.stdout)
                share = re.search(r"translated code: (\d+) of these instructions\n", r.stdout)
                with open(state, "rb") as f:
                    seen.append((r.stdout.replace(share.group(0), "") if share else r.stdout, f.read()))
            self.assertEqual(seen[0], seen[1], name)
            total = int(re.search(r"instructions (\d+), cycles", seen[0][0]).group(1))
            self.assertGreaterEqual(int(share.group(1)), least * total, name)

    def test_branches_across_a_page(self):
        rc, out = self.run_tool(self.path("pages.nes", page_branches()), "--steps", "5", "--peek", "7E")
        self.assertEqual(rc, 0, out)
        self.assertIn("007E=50", out)                      # 16 not taken in each of 5 steps

    def other_tool(self, name, *args):
        r = subprocess.run([os.path.join(self.dir.name, name), *args], capture_output=True, text=True, timeout=120)
        return r.returncode, r.stdout + r.stderr

    def test_walk_and_layers_find_the_earliest_step(self):
        rom = self.path("rooms.nes", rooms_game())
        table, pads = os.path.join(self.dir.name, "go.bin"), os.path.join(self.dir.name, "found.txt")
        waits = set()
        for before in (1, 4, 7, 10, 13):
            state = os.path.join(self.dir.name, "start.bin")
            rc, out = self.run_tool(rom, "--steps", str(before), "--save", state)
            self.assertEqual(rc, 0, out)
            with open(state, "rb") as f:
                ram = f.read(2048)
            free, real = rooms_steps(ram, 0), rooms_steps(ram, 1)
            waits.add(real - free)
            common = ["--load", state, "--play", "12=00", "--goal", "11=02", "--pads", "00,80"]
            walk = ["walk", rom, *common, "--key", "10,11", "--room", "11", "--rooms", "0,1", "--out", table]
            rc, out = self.other_tool(*walk, "--clear", "40-40", "--avoid", "11=01")
            self.assertEqual(rc, 3, out)                   # room 1 is on the only way
            for gate_off in (["--clear", "40-40"], ["--put", "40=00"]):
                rc, out = self.other_tool(*walk, *gate_off)
                self.assertEqual(rc, 0, out)
                self.assertIn("from the start: 0 + %d steps" % free, out)
            for guide in ([], ["--go", table, "--go-key", "10,11"]):
                search = ["layers", rom, *common, "--key", "10,11", "--out", pads, *guide]
                rc, out = self.other_tool(*search, "--max", str(real))
                self.assertEqual(rc, 0, out)
                self.assertIn("reached after %d steps" % real, out)
                rc, out = self.other_tool(*search, "--max", str(real - 1))
                self.assertEqual(rc, 3, out)
            with open(pads) as f:
                self.assertEqual(len(f.read().split("\n")) - 1, real)
        self.assertGreater(len(waits), 2)                  # the gate cost something, and not always the same

    def rooms(self):
        """The rooms game's image and a maker of states: values for RAM bytes into a state in play."""
        rom, start = self.path("rooms.nes", rooms_game()), os.path.join(self.dir.name, "rooms.start")
        rc, out = self.run_tool(rom, "--steps", "1", "--save", start)
        self.assertEqual(rc, 0, out)
        with open(start, "rb") as f:
            plain = f.read()

        def state(name, **ram):
            b = bytearray(plain)
            for at, value in {"x10": 0, "x11": 0, "x12": 0, "x42": 0, **ram}.items():
                b[int(at[1:], 16)] = value
            return self.path(name, bytes(b))
        return rom, state

    def found(self, out):
        """(start, steps to the goal, frames until control, total) of each result of layers --best."""
        return [tuple(map(int, m)) for m in re.findall(
            r"from start (\d+), reached after (\d+) steps, \d+ frames; control again after \d+ steps, (\d+) frames, and with the steps to go from there (\d+)", out)]

    def test_layers_reports_several_goals(self):
        rom, state = self.rooms()
        table, pads, end = (os.path.join(self.dir.name, n) for n in ("more.go", "more.pads", "more.st"))
        start = state("more.start", x42=12)                    # the gate is open when the player gets there: 6 steps
        common = ["--play", "12=00", "--pads", "00,80", "--key", "10,11"]
        rc, out = self.other_tool("walk", rom, "--load", start, *common, "--room", "11", "--rooms", "0,1", "--goal", "11=02", "--put", "40=00", "--out", table)
        self.assertEqual(rc, 0, out)
        search = ["layers", rom, "--load", start, *common, "--goal", "11=01", "--go", table, "--go-key", "10,11", "--then", "--out", pads, "--save", end]
        # 6 steps to the next room, 5 until the player has control there, 6 more to the end of that room. The limit is one
        # frame above that; after the first goal it opens, so that three later arrivals follow.
        rc, out = self.other_tool(*search, "--best", "4", "--after", "3", "--max", "18")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.found(out), [(1, 6 + n, 11 + n, 17 + n) for n in range(4)])
        for n in range(4):
            with open("%s.%d" % (pads, n + 1)) as f:
                self.assertEqual(len(f.read().split("\n")) - 1, 11 + n)
            with open("%s.%d" % (end, n + 1), "rb") as f:
                ram = f.read(2048)
            self.assertEqual((ram[0x10], ram[0x11], ram[0x12], ram[0x42]), (0, 1, 0, 12 + 11 + n))
        rc, out = self.other_tool(*search, "--best", "4", "--max", "18")
        self.assertEqual(self.found(out), [(1, 6, 11, 17), (1, 7, 12, 18)])   # without --after the limit holds
        rc, out = self.other_tool(*search, "--best", "4", "--vary", "42", "--max", "16")
        self.assertEqual(rc, 3, out)

    def test_layers_keeps_starts_apart(self):
        # From the first start the gate is shut on arrival, from the second, a frame later, it is open. By the
        # key both are at the same places, and the first is ahead.
        rom, state = self.rooms()
        search = ["layers", rom, "--load", state("shut.st", x42=4) + "@0", "--load", state("open.st", x42=12) + "@1", "--play", "12=00", "--pads", "00,80",
                  "--key", "10,11", "--goal", "11=01", "--then", "--best", "2", "--max", "60"]
        rc, out = self.other_tool(*search)
        self.assertEqual((rc, self.found(out)[0]), (0, (1, 14, 19, 19)), out)
        rc, out = self.other_tool(*search, "--apart")
        self.assertEqual((rc, self.found(out)[0]), (0, (2, 6, 12, 12)), out)
        rc, out = self.other_tool(*search, "--set", "42=0C")       # changes both starts
        self.assertEqual((rc, self.found(out)[0]), (0, (1, 6, 11, 11)), out)
        rc, out = self.other_tool(*search, "--key", "42:08")       # one more byte of the key: only bit 3 counts
        self.assertEqual((rc, self.found(out)[0]), (0, (2, 6, 12, 12)), out)

    def test_layers_with_a_table_for_other_bytes(self):
        # The table holds only states without the object $40. The game's states have it: they are lost, or looked up as if they hadn't.
        rom, state = self.rooms()
        table, start = os.path.join(self.dir.name, "alt.go"), state("alt.st", x42=12)
        common = ["--load", start, "--play", "12=00", "--pads", "00,80", "--key", "10,11,40", "--goal", "11=01"]
        rc, out = self.other_tool("walk", rom, *common, "--room", "11", "--rooms", "0", "--put", "40=00", "--out", table)
        self.assertEqual(rc, 0, out)
        search = ["layers", rom, *common, "--go", table, "--go-key", "10,11,40", "--max", "6"]
        rc, out = self.other_tool(*search, "--go-alt", "40=00")
        self.assertIn("reached after 6 steps", out)
        rc, out = self.other_tool(*search, "--lost", "2")
        self.assertEqual(rc, 3, out)
        rc, out = self.other_tool(*search, "--lost", "9")
        self.assertIn("reached after 6 steps", out)

    def test_layers_thins_and_stops(self):
        rom, state = self.rooms()
        pads = os.path.join(self.dir.name, "stop.pads")
        search = ["layers", rom, "--load", state("thin.st", x42=12), "--play", "12=00", "--pads", "80,00", "--key", "10,11", "--goal", "11=02", "--max", "60"]
        steps = lambda out: int(re.search(r"(\d+) steps run", out).group(1))
        rc, all_ = self.other_tool(*search)
        rc, thin = self.other_tool(*search, "--niche", "40", "--per", "1")  # one state a layer: the first of equal rank, who went right
        want = "reached after %d steps" % rooms_steps({0x10: 0, 0x11: 0, 0x12: 0, 0x42: 12}, 1)
        self.assertIn(want, thin)
        self.assertIn(want, all_)
        self.assertLess(steps(thin), steps(all_))
        rc, out = self.other_tool(*search, "--stop", "4", "--out", pads)
        self.assertIn("reached after 4 steps", out)
        with open(pads) as f:
            self.assertEqual(f.read(), "80 00\n" * 4)

    def test_layers_with_a_game_file(self):
        rom, state = self.rooms()
        tool = os.path.join(self.dir.name, "layers_game")
        game = self.path("game.inc", GAME_FILE.encode())
        subprocess.run(["cc", "-O1", "-std=gnu11", "-DGAME=\"%s\"" % game, "-o", tool, "layers.c", "banked.c"], cwd=os.path.join(ROOT, "tools", "banked"), check=True)
        for count in (12, 13):                                 # 17 steps to room 2, and one more if the counter is odd then
            search = [tool, rom, "--load", state("game.st", x42=count, x40=0), "--play", "12=00", "--pads", "00,80", "--key", "10,11", "--goal", "11=02",
                      "--max", "60", "--progress", "3"]
            for even in (0, 1):
                out = subprocess.run([*search, "--even", str(even)], capture_output=True, text=True, timeout=120).stdout
                self.assertIn("reached after %d steps" % (17 + (even and (count + 17) % 2)), out)
                self.assertIn(" | place ", out)

    def test_walk_with_rooms_that_change(self):
        # The gate is shut in a base with the counter at 8, and open with 0.
        rom, state = self.rooms()
        table, places = os.path.join(self.dir.name, "base.go"), os.path.join(self.dir.name, "base.map")
        start, shut, open_ = state("w0.st"), state("w1.st", x11=1, x42=8), state("w2.st", x11=1)
        walk = ["walk", rom, "--load", start, "--play", "12=00", "--pads", "00,80", "--key", "10,11", "--room", "11", "--rooms", "0,1", "--goal", "11=02", "--out", table]
        rc, out = self.other_tool(*walk, "--base", shut)
        self.assertEqual(rc, 3, out)
        rc, out = self.other_tool(*walk, "--base", open_)
        self.assertIn("from the start: 0 + 17 steps", out)
        rc, out = self.other_tool(*walk, "--base", shut, "--base", open_ + "@10:FF=03", "--map", places, "--at", "11,10")
        self.assertIn("from the start: 0 + 17 steps", out)     # open for a player who stands at the gate
        with open(places, "rb") as f:
            got = f.read()
        got = {(got[i + 1], got[i + 2]): int.from_bytes(got[i + 4:i + 8], "little") for i in range(0, len(got), 8)}
        self.assertEqual(got, {(room, place): rooms_steps({0x10: place, 0x11: room, 0x12: 0, 0x42: 0}, 0) for room in (0, 1) for place in range(6)})
        for place, want in ((5, 0), (4, 3)):                   # the way out of room 0 is from place 5
            rc, out = self.other_tool(*walk, "--base", open_, "--must", "00:10=%02X" % place)
            self.assertEqual(rc, want, out)
        rc, out = self.other_tool(*walk, "--base", open_, "--enter", "01:10=04")
        self.assertIn("from the start: 0 + 13 steps", out)     # into room 1 at place 4: four steps less
        # The counter as a key byte makes a state of every step ($42 counts all the time). Tied to the gate's object, which is
        # there in room 0 and gone in room 1, it does so only in room 0; tied to a value that the object never has, nowhere.
        gone = state("w5.st", x11=1, x40=0)
        counted = []
        for tie in ("", "?40", "?40=01", "?40=02"):
            keyed = list(walk)
            keyed[keyed.index("--key") + 1] = "10,11,40,42" + tie
            rc, out = self.other_tool(*keyed, "--base", gone, "--enter", "01:40=00")
            counted.append((rc, int(re.match(r"(\d+) states", out).group(1))))
        self.assertEqual(counted[3], (0, 12))
        self.assertEqual(counted[1], counted[2])
        self.assertLess(12, counted[1][1])
        self.assertLess(counted[1][1], counted[0][1])
        rc, out = self.other_tool(*walk[:walk.index("--key") + 1], "10,11,42?40", *walk[walk.index("--key") + 2:])
        self.assertEqual(rc, 2, out)                           # the byte that decides has to be in the key
        # From place 3 on nobody comes to the places before it, unless the walk starts there too.
        size = []
        walk[3] = state("w3.st", x10=3)
        for more in ([], ["--from", state("w4.st", x10=1)]):
            rc, out = self.other_tool(*walk, "--base", open_, *more)
            size.append(os.path.getsize(table) // 12)
        self.assertEqual(size, [9, 11])

    def test_fuzz_finds_what_the_record_does_not_show(self):
        game, labels = lock_game()
        rom, start = self.path("lock.nes", game), os.path.join(self.dir.name, "lock.st")
        nothing = self.path("nothing.pads", b"00 00\n" * 60)
        cover, places, found = (os.path.join(self.dir.name, n) for n in ("lock.cover", "lock.places", "lock"))
        os.mkdir(found)
        rc, out = self.run_tool(rom, "--pads", nothing, "--steps", "50", "--cover", cover)
        self.assertEqual(rc, 0, out)
        with open(cover) as f, open(places, "w") as g:
            g.write("\n".join(line.split()[0] for line in f if line.strip()))
        rc, out = self.other_tool("fuzz", rom, "--record", nothing, "--steps", "20000", "--seed", "3", "--every", "20", "--instrs", places, "--limit", "20000",
                                  "--tuple", "50", "--alive", "50,52", "--stuck", "300", "--out", found, "--save-starts", found)
        self.assertEqual(rc, 0, out)
        new, hang, off = ("code that is not in the list: 01:%04X" % labels["late"], "stop: instruction limit at 01:%04X" % labels["hang"], "stuck, idle at 01:")
        with open(os.path.join(found, "examples.txt")) as f:
            example = {what: next((m for m in re.finditer(r"(\d+-\d+) frame (\d+) \+\d+ opposite 0 second 00 step \d+: " + re.escape(what), text)), None)
                       for text in [f.read()] for what in (new, hang, off)}
        self.assertTrue(all(example.values()), example)
        # The shortest input is known: each button of the sequence for one step, and for the code after three of them one more step.
        first = ["80 00", "20 00", "80 00"]
        for what, last in ((hang, "10 00"), (new, "00 00")):
            name, frame = example[what].groups()
            short = os.path.join(self.dir.name, "short.pads")
            args = ["fuzz", rom, "--load", os.path.join(found, frame + ".st"), "--limit", "20000", "--instrs", places]
            rc, out = self.other_tool(*args, "--replay", os.path.join(found, name + ".pads"), "--shrink", what, "--out", short)
            self.assertIn("shrunk to 4 frames", out)
            with open(short) as f:
                self.assertEqual(f.read().split("\n")[:-1], first + [last])
            rc, out = self.other_tool(*args, "--replay", short)
            self.assertIn("step 4, frame +3: " + what, out)

    def test_code_below_2000_stops_the_run(self):
        banks = [bytes([0x4C, 0x00, 0x03])]
        fixed = {0xC000: START + bytes([0xA9, 0x80, 0x8D, 0x00, 0x20, 0x4C, 0x19, 0xC0]), 0xD000: bytes([0x4C, 0x00, 0x80])}
        rc, out = self.run_tool(self.path("ram.nes", image(banks, fixed, nmi=0xD000)), "--steps", "3")
        self.assertEqual(rc, 1)
        self.assertIn("code outside ROM and cartridge RAM at step 1", out)

    def counts(self, text):
        return tuple(int(v, 16) for v in re.findall(r"00(?:10|11|13)=([0-9A-Fa-f]{2})", text))

    def test_nested_handlers_happen_only_near_a_whole_frame(self):
        def nested(delay):
            _, out = self.run_tool(self.path("n%d.nes" % delay, nesting_game(delay)), "--steps", "60", "--peek", "10,11,13")
            return int(re.search(r"nested handlers (\d+)", out).group(1)), self.counts(out)
        found = {d: nested(d) for d in list(range(29600, 29800, 1))}
        hits = [d for d, (n, _) in found.items() if n]
        self.assertTrue(hits)
        self.assertLess(max(hits) - min(hits), 40)
        self.assertEqual(nested(20000), (0, (60, 0xFC, 60)))
        n, (begun, lowest, _) = found[hits[len(hits) // 2]]
        self.assertEqual(begun, 60)
        self.assertLess(lowest, 0xFC)


if __name__ == "__main__":
    unittest.main()
