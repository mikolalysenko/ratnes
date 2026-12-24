"""Test programs from outside nes-test-roms, judged by what their authors say they must show.

`tools/fetch-test-roms.sh` fetches them. `tests/expected/suites.txt` has a line for each,
`path<TAB>outcome<TAB>rule`: the rule says what is looked at and names the readme, the source, the
post or the wiki page that asks for it, never what an emulator shows. A program that has no such
rule, or that ratnes cannot run to its end, is `path<TAB># reason`. The tests of sound are in
`tests/test_suites_audio.py`, and those of the DMC's transfers in `tests/test_suites_dma.py`.

Files under `nesdev-forum/` come from posts on forums.nesdev.org, which may be out of reach: a
test whose file is missing there is skipped everywhere, the hosted job included.
"""
import hashlib
import os
import re
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor

from harness import ROMS, need, ratnes
from screen_pictures import decode_png

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXPECTED_PATH = os.path.join(ROOT, "tests", "expected", "suites.txt")
FORUM = "nesdev-forum/"


def load_expected(path=EXPECTED_PATH):
    """`{rel: (outcome, rule)}` and `{rel: reason}`, checked for order and form."""
    judged, unjudged, names = {}, {}, []
    with open(path, encoding="utf-8") as source:
        for line in source.read().splitlines():
            parts = line.split("\t")
            names.append(parts[0])
            if len(parts) == 2 and parts[1].startswith("# "):
                unjudged[parts[0]] = parts[1][2:]
            elif len(parts) == 3 and (parts[1] == "pass" or parts[1].startswith("fail ")):
                judged[parts[0]] = (parts[1], parts[2])
            else:
                raise ValueError("bad line in %s: %r" % (os.path.basename(path), line))
    if names != sorted(set(names)):
        raise ValueError("%s is not sorted or has a name twice" % os.path.basename(path))
    return judged, unjudged


def find(case, rel):
    """The path of a fetched ROM; a forum file that is missing skips the test even in the hosted job."""
    path = os.path.join(ROMS, *rel.split("/"))
    if rel.startswith(FORUM) and not os.path.exists(path):
        case.skipTest("no %s: the forum did not give it (tools/fetch-test-roms.sh)" % path)
    return need(case, *rel.split("/"))


def pad(buttons):
    return "".join(c if c in buttons else "." for c in "RLDUTSBA")


def pad_movie(rom, frames, presses=(), resets=(), events=(), alignment=0, dot_offset=0):
    """`.rnm` text for controller 1, with the letters of docs/movie-format.md (`T` is Start, `S` is
    Select). `presses` is (frame, buttons), each held for four frames. `events` is (cycle, buttons) for
    changes within a frame; a movie has either those or the frames. `alignment` is the position of the
    PPU's clock against the CPU's, `dot_offset` a start of the PPU some dots later."""
    pads = [pad("")] * frames
    for frame, buttons in presses:
        for n in range(frame, min(frames, frame + 4)):
            pads[n] = pad(buttons)
    with open(rom, "rb") as source:
        sha = hashlib.sha256(source.read()).hexdigest()
    lines = ["rnm 1", "rom-sha256 " + sha, "region ntsc", "power-on.ram fill:00", "power-on.alignment %d" % alignment,
             "power-on.dot-offset %d" % dot_offset, "port0 gamepad", "port1 gamepad", "port2 none"]
    if events:
        lines += ["e %d . %s ........" % (cycle, pad(buttons)) for cycle, buttons in events]
    else:
        lines += ["f %s %s ........" % ("r" if n in resets else ".", held) for n, held in enumerate(pads)]
    return "\n".join(lines) + "\n"


class Shown:
    """What a run left behind: nametable 0 as tile numbers, sprites, picture, and the bytes asked for."""

    def __init__(self, state, output, picture):
        # docs/savestate-format.md: the PPU's section holds 21 bytes of clock, then the nametable RAM,
        # the sprite memory and the palette.
        at = 6
        while state[at:at + 4] != b"PPU\0":
            at += 8 + int.from_bytes(state[at + 4:at + 8], "little")
        ppu = state[at + 8 + 21:]
        self.tiles = [ppu[y * 32:y * 32 + 32] for y in range(30)]
        self.oam = ppu[2048:2304]
        self.memory = {int(a, 16): int(v, 16) for a, v in re.findall(r"^peek (\w{4})=(\w\w)$", output, re.M)}
        self.rows = decode_png(picture)[2]

    def row(self, y, start=0, end=32):
        """A row whose tile numbers are ASCII."""
        return "".join(chr(c) if 32 <= c < 127 else " " for c in self.tiles[y][start:end]).strip()

    def text(self):
        return "\n".join(self.row(y) for y in range(30))

    def tall_text(self):
        """Damian Yerrick's font of 8x16: the upper half of a character is the tile 2 * ASCII."""
        return "\n".join("".join(chr(c >> 1) if c % 2 == 0 and 64 <= c < 254 else " " for c in row).strip()
                         for row in self.tiles)


def show(rom, frames, args=(), peek=(), **moves):
    """Runs a ROM; `moves` are those of `pad_movie`."""
    with tempfile.TemporaryDirectory() as folder:
        state, picture, movie = (os.path.join(folder, name) for name in ("state", "a.png", "in.rnm"))
        command = ["run", rom, "--frames", frames, "--save-state", state, "--png", picture, *args]
        if moves:
            with open(movie, "w", encoding="ascii") as out:
                out.write(pad_movie(rom, frames, **moves))
            command += ["--movie", movie]
        if peek:
            command += ["--peek", ",".join("%04X" % a for a in peek)]
        done = ratnes(*command, timeout=600)
        if done.returncode:
            raise RuntimeError("rc=%d %s" % (done.returncode, done.stderr.decode("utf-8", "replace").strip()))
        with open(state, "rb") as saved, open(picture, "rb") as drawn:
            return Shown(saved.read(), done.stdout.decode("ascii", "replace"), drawn.read())


def differences(got, want):
    """One line for each name whose value is not the wanted one; None wants nothing."""
    return ["%s=%s, want %s" % (name, got[name], value) for name, value in want.items()
            if value is not None and got[name] != value]


# --- NES 2.0 submappers of the boards with and without bus conflicts (Brad Smith) ---

SUBMAPPER_FIELDS = {
    "2": ("start", "prg", "bus0", "bus1", "bus2", "bus3", "bus", "sub"),
    "3": ("start", "wram", "chr", "bus0", "bus1", "bus2", "bus3", "bus", "sub"),
    "34": ("start", "vram", "wram", "bnrom-prg", "bnrom-bus", "nina-prg", "nina-chr", "sub"),
}
SUBMAPPER_FIELDS["7"] = SUBMAPPER_FIELDS["2"]
# The columns after `start` of the .txt files in the author's archives. Submapper 0 leaves the bus
# conflicts open.
SUBMAPPER_WANT = {
    "2_test_0": (0x10,), "2_test_1": (0x10, 0x0F, 0, 0x0F, 0x0F, 0, 1), "2_test_2": (0x10, 0, 0, 1, 2, 1, 2),
    "3_test_0": (0, 4), "3_test_1": (0, 4, 3, 0, 3, 3, 0, 1), "3_test_2": (0, 4, 0, 0, 1, 2, 1, 2),
    "7_test_0": (0x08,), "7_test_1": (0x08, 7, 0, 7, 7, 0, 1), "7_test_2": (0x08, 0, 0, 1, 2, 1, 2),
    "34_test_1": (0, 1, None, None, 0x02, 0x10, 1), "34_test_2": (1, 1, 0x08, None, None, 1, 2),
}


def check_submapper(rom):
    """Reads the variables from which the screen is printed: its words for the RAM and the bus conflicts
    are always YES, because PPU_LATCH_AT in the source overwrites A before print_yes_no looks at it."""
    name = os.path.basename(rom)[:-4]
    fields = SUBMAPPER_FIELDS[name.split("_")[0]]
    memory = show(rom, 300, peek=range(0x300, 0x300 + len(fields))).memory
    got = {field: memory[0x300 + n] for n, field in enumerate(fields)}
    return differences(got, dict(zip(fields[1:], SUBMAPPER_WANT[name])))


# --- Programs that say themselves whether all is well ---

def missing(text, wanted):
    """What of `wanted` does not stand in `text`, in that order."""
    problems, at = [], 0
    for words in wanted:
        found = text.find(words, at)
        if found < 0:
            problems.append("no %r" % words)
        else:
            at = found + len(words)
    return problems


def says(frames, *wanted, tall=False, **moves):
    def check(rom):
        shown = show(rom, frames, **moves)
        return missing(shown.tall_text() if tall else shown.text(), wanted)
    return check


def keeps(frames, **wanted):
    """For programs that draw their text dot by dot: the variables that the text is made from, as
    `z16=3` for the byte at $0016. The addresses are read off the program's own code."""
    def check(rom):
        memory = show(rom, frames, peek=[int(name[1:], 16) for name in wanted]).memory
        return differences({name: memory[int(name[1:], 16)] for name in wanted}, wanted)
    return check


def check_bntest(rom):
    """It writes a number to each nametable and reads all four back; the header says how they lie."""
    with open(rom, "rb") as source:
        vertical = source.read(7)[6] & 1
    return says(200, "0123456789ABCDEF", "01010101" if vertical else "00220022", tall=True)(rom)


def check_allpads(rom):
    """It names the console by the bits of $4016 that follow the bus, which it keeps as the difference of $15 and $16
    (`open_bus_to_name` in its main.s). To it an AV Famicom is a Famicom."""
    problems = []
    for console, name in (("nes-001", 0xE0), ("nes-101", 0xE4), ("av-famicom", 0xF8), ("famicom", 0xF8)):
        memory = show(rom, 100, ("--console", console), peek=(0x15, 0x16)).memory
        problems += differences({console: memory[0x15] ^ memory[0x16]}, {console: name})
    return problems


def check_test28(rom):
    """Its automatic tests end with a request to press Reset; only then can it say that all passed."""
    shown = show(rom, 1_900, presses=[(200, "T")], resets=[1_700])
    text = "\n".join("".join(chr(c + 64) if 0 < c < 27 else chr(c % 127) for c in row) for row in shown.tiles)
    return missing(text, ("PASS!", "RESET LEAVES BANK UNCHANGED."))


# --- x0000's test_apu_2 ---

def check_apu_2(rom, number):
    """Runs it from every state that ratnes lets one choose for the console's start: whether the CPU's
    first cycle is a GET cycle, and the PPU's lead in dots. tepples saw 2 and 6 pass or fail by chance at
    a reset. He explains it (https://forums.nesdev.org/viewtopic.php?t=11174&start=15): the program waits
    for the PPU first, and that decides in which half of the APU's cycle the test begins. So wherever the
    PPU stands, the other kind of first cycle must turn the result round. Which one passes is not known."""
    outcomes = {}
    for first in (0, 1):
        for dots in (0, 1, 2):
            args = ("--power-on-get-first", first, "--power-on-dot-offset", dots)
            text = show(rom, 90, args=args).text()
            outcomes[first, dots] = "PASSED" in text
            if "PASSED" not in text and "FAILED" not in text:
                return ["no verdict"]
    if number in (2, 6):
        same = [dots for dots in (0, 1, 2) if outcomes[0, dots] == outcomes[1, dots]]
        return ["the CPU's first cycle makes no difference at dot offsets %s" % same] if same else []
    failed = [state for state, passed in outcomes.items() if not passed]
    return ["fails in %d of %d states" % (len(failed), len(outcomes))] if failed else []


# --- Mapper 1: every value of the bank registers ---

def check_mmc1a(rom):
    """The readme's table from a console with an MMC1A, and its words for the two 32 KiB modes."""
    tiles = show(rom, 300).tiles
    pairs = ["%X%X" % (n & 14, n | 1) for n in range(16)]
    want = {0: pairs * 2, 4: pairs * 2}
    want[8] = ["0%X" % n for n in range(16)] + ["%d%X" % (n & 8, n) for n in range(16)]
    want[12] = ["%XF" % n for n in range(16)] + ["%X%X" % (n, n | 7 if n > 7 else 7) for n in range(16)]
    problems = []
    for mode, banks in want.items():
        # A heading and four rows of eight pairs for each mode; the digits are the low half of the tiles.
        for n in range(32):
            row, x = tiles[8 + 5 * (mode // 4) + n // 8], 6 + n % 8 * 2
            got = "%X%X" % (row[x] & 15, row[x + 1] & 15)
            if got != banks[n]:
                problems.append("$8000=%02X $E000=%02X: %s, want %s" % (mode, n, got, banks[n]))
    return problems[:4]


# --- Mapper 34 with 512 KiB ---

def check_bxrom(rom):
    """"A digit counting in hex from 0-F repeatedly": the sprite's tile is $A0 and the bank's number."""
    seen = [show(rom, 45 + 30 * n).oam[1] for n in range(17)]
    return [] if seen == [0xA0 + n % 16 for n in range(seen[0] - 0xA0, seen[0] - 0xA0 + 17)] else [
        "the digits are " + " ".join("%02X" % tile for tile in seen)]


# --- Konami VRC2 and VRC4 (AWJ) ---

VRC_LETTERS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ-!?.,;:()/="


def check_vrc24(rom):
    """The program finds out itself on which board it runs, and colours what is right for a cartridge
    green. The header says which board it has to find."""
    board = VRC_WANT[os.path.basename(rom)[7:-4]]
    shown = show(rom, 300)
    rows = ["".join(VRC_LETTERS[c] if c < len(VRC_LETTERS) else " " for c in row).strip() for row in shown.tiles]
    colours = set()
    # A short value is a row of sprites, 24 lines further down than its place in the nametable.
    for at in range(0, 256, 4):
        y, tile, colour, _ = shown.oam[at:at + 4]
        if y < 0xEF:
            rows[(y - 23) // 8] += VRC_LETTERS[tile]
            colours.add(colour & 3)
    can = "YES" if board[0] == "VRC4" else "NO"
    wanted = ["%s:%s" % (name, can) for name in (
        "ONE-SCREEN MIRRORING", "FIX 8000,SWITCH C000", "PSEUDO-SCANLINE IRQ", "CYCLE COUNTER IRQ")]
    wanted += ["%s:%s" % pair for pair in zip(("ASIC", "PCB", "MAPPER", "SUBMAPPER"), board)]
    problems = missing(re.sub(r": +", ":", "\n".join(rows)), wanted)
    return problems + ([] if colours == {3} else ["not all is green: %s" % sorted(colours)])


# --- Namco 163 ---

def check_n163_soundram(rom):
    """256 numbers of a Fibonacci series go through the data port with the address counting up, then
    $38 to $47 get their own address with it standing still. The address stops at $7F
    (https://www.nesdev.org/wiki/Namco_163_audio, measured in
    https://forums.nesdev.org/viewtopic.php?p=294940), so all numbers after the 127th land there. The
    table in the author's source has the address wrap instead; he made it for a PowerPak, not for the chip."""
    memory, last, new = [0] * 128, 0, 1
    for n in range(256):
        memory[min(n, 127)] = (last + new) & 255
        last, new = new, (last + new) & 255
    memory[0x38:0x48] = range(0x38, 0x48)
    shown = show(rom, 200)
    want = [memory[8 * n:8 * n + 8] for n in range(16)] + [memory[8:16]]
    problems = []
    for n, values in enumerate(want):
        y = 4 + n if n < 16 else 21
        got = shown.row(y)
        if got != " ".join("%02X" % v for v in values):
            problems.append("row %d: %s" % (y, got))
    return problems


def check_n163_wrap(rom):
    """The program fills the RAM with the numbers of its addresses. Select has the address count up, Down
    takes it to $7D, A sets it, and each B reads once: it must stay at $7F then, as the authors of the
    test and of the post before it saw on two cartridges."""
    presses, seen = [(60, "S"), (80, "D"), (90, "D"), (100, "D"), (110, "A")], []
    for n in range(5):
        presses.append((130 + 10 * n, "B"))
        tiles = show(rom, 145 + 10 * n, presses=presses).tiles
        seen.append("".join(chr(c + 32) for c in tiles[21] if c)[-2:])
    return differences({"values": " ".join(seen)}, {"values": "7D 7E 7F 7F 7F"})


# --- MMC5: how much RAM the program finds ---

# By the size in the header: the lowest $5113 that reaches each RAM bank, $FF for none.
MMC5_BANKS = {"0": [0xFF] * 8, "1": [0] * 4 + [0xFF] * 4, "2": [0] * 4 + [4] * 4, "2u1": [0] * 4 + [4] * 4,
              "4": [0, 1, 2, 3] + [0xFF] * 4, "8": list(range(8))}


def check_mmc5_ram(rom):
    size = os.path.basename(rom).split("_")[-1][:-4]
    want = list(range(8)) if size == "ines1" else MMC5_BANKS[size]
    tiles = show(rom, 300).tiles
    got = [(tiles[10 + n // 8][4 + n % 8 * 3] & 15) << 4 | tiles[10 + n // 8][5 + n % 8 * 3] & 15 for n in range(128)]
    return [] if got == want * 16 else ["the first row is " + " ".join("%02X" % v for v in got[:8])]


# --- Colours of the picture ---

def bright(shown):
    """The part of the picture that is white or nearly so."""
    pixels = [p for row in shown.rows for p in row]
    return sum(min(p) > 0xE0 for p in pixels) / len(pixels)


def dma_sync(corrupt):
    """thefox: the screen stays black as long as every read of the controller is right and goes white
    when one is not; pressing Right turns it white, too, and shows that the program runs."""
    def check(rom):
        before, after = bright(show(rom, 150)), bright(show(rom, 300, presses=[(200, "R")]))
        problems = [] if (before > 0.5) == corrupt else ["white" if before > 0.5 else "black"]
        return problems + ([] if after > 0.5 else ["not white after Right"])
    return check


def check_mmc3_irq(rom):
    """The handler of an interrupt on every line draws 96 pixels of grey. With A pressed it also writes
    $C001 each time, and then a console with a Sharp MMC3B draws two bars of about two lines and no
    more. $01 holds the latch, bit 7 of $03 whether the handler writes $C001."""
    def grey(shown):
        return [y for y, row in enumerate(shown.rows) if sum(p[0] == p[1] == p[2] > 0 for p in row[:96]) > 48]
    ups = [(60 + 20 * n, "U") for n in range(3)]
    plain = show(rom, 240, peek=(1, 3), presses=ups)
    again = show(rom, 240, peek=(1, 3), presses=ups + [(140, "A")])
    if (plain.memory[1], plain.memory[3] >> 7, again.memory[1], again.memory[3] >> 7) != (0, 0, 0, 1):
        return ["the buttons did not arrive: %s %s" % (plain.memory, again.memory)]
    problems = [] if len(grey(plain)) > 180 else ["%d grey lines with $C000 = 0" % len(grey(plain))]
    if len(grey(again)) > 16:
        problems.append("%d grey lines with $C001 written in the handler, want two bars of two" % len(grey(again)))
    return problems


# --- Sprite memory left at another address than 0 ---

def check_oam3(rom):
    """The program sends 14 bytes to $2004 and leaves the address at 14. Then the start of the picture
    copies the eight bytes from 8 on over the first eight."""
    presses, at = [], 30
    # Up makes the number of bytes 14; two steps to the right are the next byte.
    for steps, ups in ((0, 1), (2, 1), (2, 2), (14, 3), (2, 4), (2, 5), (2, 6), (2, 7)):
        for button in "R" * steps + "U" * ups:
            presses.append((at, button))
            at += 8
    shown = show(rom, at + 10, presses=presses)
    sent = [0x10, 0x20, 0, 0, 0, 0, 0, 0, 0x30, 0x40, 0x50, 0x60, 0x70, 0]
    if [int(shown.row(15)[2 + 2 * n:4 + 2 * n], 16) for n in range(14)] != sent:
        return ["the buttons did not arrive: " + shown.row(15)]
    first, second = bytes(shown.oam[:8]), bytes(shown.oam[8:16])
    return [] if first == second else ["the first bytes are %s, those from 8 on %s" % (first.hex(" "), second.hex(" "))]


# --- The console's controllers change at any time of the frame ---

def check_telling_lys(rom):
    """The eight buttons, one after the other, each at another line of the picture. With all of them on
    the same line the program must find fault, which shows that the first result means something."""
    def verdict(step):
        events = []
        for n, button in enumerate("RLDUTSBA"):
            start = 3_583_600 + n * (20 * 29_780 + 10) + n * step
            events += [(start, button), (start + 150_000, "")]
        rows = [min(min(p) for p in row) < 0x80 for row in show(rom, 800, events=events).rows]
        # Both verdicts are dark on white. "Pass!" is in large letters from line 75 on, "Incorrect
        # behavior" in small ones from line 97 on. Until then the lowest lines are black.
        return "none" if any(rows[200:]) else "pass" if any(rows[70:90]) else "fault"
    got = {"different lines": verdict(3_300), "one line": verdict(0)}
    return differences(got, {"different lines": "pass", "one line": "fault"})


# --- INC $2007 ---

# The readme's table for its author's console, an RP2A03G with an RP2C02G: what INC $2007 and then
# INC $2007,X leave with $55 in the read buffer and the address at $2110, by the clocks' position.
INC_2007 = {
    "0": "2111=11 2112=00 2156=56 2111=11 2112=00 2156=56", "1": "2111=11 2112=56 2156=56 2112=12 2113=56 2156=56",
    "2": "2111=11 2112=56 2156=56 2112=12 2113=11 2111=11", "3": "2111=11 2112=56 2156=56 2112=12 2113=01 2101=01",
}


def check_inc_2007(rom):
    """The program finds out the position itself and names it. All four must turn up."""
    letters, problems, phases = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ ...:", [], []
    for alignment in range(4):
        tiles = show(rom, 600, alignment=alignment).tiles
        text = "\n".join("".join(letters[c % len(letters)] for c in row) for row in tiles)
        phase = "".join(re.findall(r"PHASE (\d)", text))
        got = " ".join("%s=%s" % pair for pair in re.findall(r"(21[0-9A-F]{2}): ([0-9A-F]{2})", text))
        phases.append(phase)
        if "PASS" not in text or got != INC_2007.get(phase):
            problems.append("phase %s: %s" % (phase, got))
    return problems + ([] if sorted(phases) == list("0123") else ["the phases are %s" % phases])


# --- Writes to the PPU while M2 is high and the CPU's byte isn't on the bus yet ---

def in_each_position(rom, *args):
    """The picture after 200 frames for each position of the PPU's clock against the CPU's."""
    shown = [show(rom, 200, args, alignment=alignment).rows for alignment in range(4)]
    return [[tuple(tuple(p) for p in row) for row in rows] for rows in shown]


def in_positions(found, what, count):
    return [] if sum(map(bool, found)) == count else ["%s in the positions %s" % (what, found)]


def check_scroll_race(rom):
    """A register is written in dot 257 of every third line, as `v` takes the scroll from `t`. In one position of
    the clocks a dot ends between M2's rise and the CPU's byte, and the next line shows what the byte that was
    on the bus says. The program's author: "It only occurs reliably on one of the four possible CPU-PPU
    alignments." In another they saw it at times; docs/test-roms.md has the counts from a second console: half of
    all resets for $2000, where the CPU has to raise a bit, and a quarter for the others. So it must be with
    `--slow-rise on`."""
    raises = "ppu_2000" in rom
    return scroll_race(rom, 1) + scroll_race(rom, 2 if raises else 1, "--slow-rise", "on")


def scroll_race(rom, count, *args):
    found, problems = [], []
    for alignment, rows in enumerate(in_each_position(rom, *args)):
        wrong = []
        for top in range(0, 192, 8):
            block = rows[top:top + 8]
            usual = max(block, key=block.count)
            wrong += [top + n for n in range(8) if block[n] != usual]
        found.append(bool(wrong))
        if wrong and wrong != list(range(wrong[0], 192, 3)):
            problems.append("position %d: not every third line: %s" % (alignment, wrong))
    return problems + in_positions(found, "wrong lines" + " ".join(("",) + args), count)


def split_rows(rom, line, cycle, alignment):
    """The rows of two pictures in a row, without the sprites that show the settings."""
    steps = [("U" if line < 0x40 else "D", abs(line - 0x40)), ("L" if cycle < 0x39 else "R", abs(cycle - 0x39))]
    presses = [button for button, count in steps for _ in range(count)]
    presses = [(20 + 8 * n, button) for n, button in enumerate(presses)]
    frames = 20 + 8 * len(presses) + 20
    pictures = [show(rom, frames + n, presses=presses, alignment=alignment).rows for n in range(2)]
    return [[[tuple(p) for p in (row[:120] + row[176:] if y >= 100 else row)] for y, row in enumerate(rows)]
            for rows in pictures]


def triangles(rom, frames, left, count, **moves):
    """How wide the lit part of a tile is in each row of a line of equal triangles."""
    rows = show(rom, frames, **moves).rows
    back = tuple(rows[120][0])
    lit = [sum(tuple(p) != back for p in row[left:left + 8 * count]) // count for row in rows[:14]]
    return "".join(map(str, lit)).rstrip("0")


def check_256inc(rom):
    """The second write to $2006 comes around dot 256 of a line, in ten places by turns. A recording of a Famicom AV,
    https://forums.nesdev.org/viewtopic.php?p=230085#p230085, repeats every ten frames: once the triangles begin
    again (the write met the step of `v`), three frames later no row is doubled (the write came after it), and in the
    other eight a row is (it came before). Where the ten places lie depends on the start, which the recording
    doesn't tell; a PPU that starts a dot later gives the console's order."""
    problems = []
    for alignment in range(4):
        seen = [triangles(rom, 90 + n, 0, 32, alignment=alignment, dot_offset=1) for n in range(10)]
        at = seen.index("1212345678") if "1212345678" in seen else 0
        if seen[at:] + seen[:at] != ["1212345678"] + 2 * ["122345678"] + ["12345678"] + 6 * ["122345678"]:
            problems.append("position %d: %s" % (alignment, " ".join(seen)))
    return problems


def check_second_2006(rom):
    """As 256inc, but the write alternates between two places, and each press of Right moves both by a dot. The
    recording, https://forums.nesdev.org/viewtopic.php?p=230105#p230105, has these two pictures at each offset, with
    the start as in `check_256inc`. The header asks for a bank that the file doesn't have, as the thread says. The
    program first waits until it has seen the flag without an NMI in two frames in a row. In position 3 of the clocks
    only one dot does that, so it waits for ever, and only the others are looked at."""
    want = ("1245678", "1235678", "1234678", "1245678", "1232345678 1235678", "12345678 1234678",
            "1212345678 12345678", "12345678", "12345678")
    problems = []
    with tempfile.TemporaryDirectory() as folder:
        mended = os.path.join(folder, "a.nes")
        with open(rom, "rb") as source, open(mended, "wb") as out:
            image = source.read()
            out.write(image[:4] + b"\x01" + image[5:])
        for alignment in range(3):
            for offset, both in enumerate(want):
                presses = [(100 + 8 * n, "R") for n in range(offset)]
                seen = {triangles(mended, 180 + n, 96, 8, presses=presses, alignment=alignment, dot_offset=1)
                        for n in range(2)}
                if " ".join(sorted(seen)) != both:
                    problems.append("position %d, offset %d: %s" % (alignment, offset, " ".join(sorted(seen))))
    return problems


def check_split_scroll_delay(rom):
    """Writes $2006 at the end of a line after a random number of cycles, and moves the split by a row of tiles
    every four frames. If the copy meets the PPU's own step of `v` in dot 256, both get the bits that are set
    in both: a value from $0120 to $01FF leads to $0100, one from $0200 to $02FF to $0000. The author listed that
    from a video of a Famicom AV: https://forums.nesdev.org/viewtopic.php?p=230336#p230336
    The pictures are the first with a fault for six of the values; the split of picture 89 goes to $0100."""
    problems = []
    for alignment in range(4):
        rows = {frame: [[tuple(p) for p in row[:48]] for row in show(rom, frame, alignment=alignment).rows]
                for frame in (75, 89, 137, 215, 287, 329, 393)}
        first, ninth = rows[89][10:50], rows[89][74:114]
        for frame, value, want in ((75, 0x0180, ninth), (137, 0x0280, first), (215, 0x0260, first),
                                   (287, 0x01E0, ninth), (329, 0x0340, ninth), (393, 0x0200, first)):
            if rows[frame][74:114] != want:
                problems.append("position %d, picture %d: $%04X" % (alignment, frame, value))
    return problems


def check_split_scroll(rom):
    """Fiskbit's console: the part below the split jitters at 40,39 after 73 of 90 resets, and at 3F,38
    instead in "another PPU alignment", never at 41,3A. At 3F,10 the split's own line jitters by a tile, at
    40,11 its first tile flickers, and at 3E,10 nothing changes. In which alignment those three were seen the
    posts don't say; here they hold together in the one with 3F,38.
    https://forums.nesdev.org/viewtopic.php?p=231274#p231274
    https://forums.nesdev.org/viewtopic.php?p=231283#p231283"""
    settings = [(0x40, 0x39), (0x3F, 0x38), (0x41, 0x3A), (0x3F, 0x10), (0x3E, 0x10), (0x40, 0x11)]
    seen = []
    for alignment in range(4):
        changed = []
        for line, cycle in settings:
            first, second = split_rows(rom, line, cycle, alignment)
            changed.append(sum(a != b for a, b in zip(first, second)))
        seen.append(changed)
    usual = [n for n in seen if [rows > 100 for rows in n[:3]] == [True, False, False]]
    other = [n for n in seen if [rows > 100 for rows in n[:3]] == [False, True, False]]
    if len(usual) != 3 or len(other) != 1 or other[0][3:] != [1, 0, 1]:
        return ["rows that change from picture to picture, by position: %s" % seen]
    return []


def check_monochrome_race(rom):
    """$00 is written to $2101 all the time, so greyscale is on for as long as the $21 stays on the bus, and in one
    position of the clocks a pixel catches it: white dots on black, or nothing."""
    problems = []
    for args in ((), ("--slow-rise", "on")):
        shown = [any(max(p) > 0x80 for row in rows for p in row) for rows in in_each_position(rom, *args)]
        problems += in_positions(shown, "dots" + " ".join(("",) + args), 1)
    return problems


class SuiteMatrix:
    """Runs what `checks` has a judge for and compares with the lines of `expected`. A judge takes the
    path of the ROM and gives a list of what is wrong."""

    expected, checks = None, None

    def test_the_list_and_the_judges_agree(self):
        judged, unjudged = load_expected(self.expected)
        self.assertEqual(sorted(judged), sorted(self.checks))
        self.assertFalse(set(judged) & set(unjudged))

    def test_outcomes_match_expected(self):
        judged, _ = load_expected(self.expected)
        only = [part for part in os.environ.get("RATNES_BLARGG_ONLY", "").split(",") if part]
        jobs = []
        for rel in judged:
            if only and not any(rel.startswith(part) for part in only):
                continue
            with self.subTest(rom=rel):
                jobs.append((rel, find(self, rel)))

        def run_one(job):
            try:
                problems = self.checks[job[0]](job[1])
            except Exception as error:  # One program that shows something odd must not hide the others.
                problems = ["%s: %s" % (type(error).__name__, error)]
            return "fail " + "; ".join(problems) if problems else "pass"

        with ThreadPoolExecutor(max_workers=min(2, os.cpu_count() or 1)) as pool:
            for (rel, _), got in zip(jobs, pool.map(run_one, jobs)):
                with self.subTest(rom=rel):
                    self.assertEqual(got, judged[rel][0], "%s, by the rule: %s" % (rel, judged[rel][1]))


# --- The table ---

VRC_WANT = {
    "21s1": ("VRC4", "352398", "21", "1"), "21s2": ("VRC4", "352889", "21", "2"), "22": ("VRC2", "351618", "22"),
    "23s1": ("VRC4", "WORLD HERO", "23", "1"), "23s2": ("VRC4", "352396", "23", "2"),
    "23s3": ("VRC2", "350926,ETC.", "23", "3"), "25s1": ("VRC4", "351406", "25", "1"),
    "25s2": ("VRC4", "352400", "25", "2"), "25s3": ("VRC2", "351948", "25", "3"),
}
APU, LITTLE = "MesenTests/NES/APU/test_apu_2/", "little-things-nes/"
MAPPERS = "MesenTests/NES/Mappers/"


def check_mapper_31(size):
    """The mapper sets the last bank to $FF at power-on and leaves it alone at a reset, before which the
    program sets it to 0."""
    last = size // 4 - 1

    def check(rom):
        problems = []
        for shown, bank, mode in ((show(rom, 300), last, "POWER ON"), (show(rom, 600, resets=[400]), 0, "RESET")):
            problems += missing(shown.text(), [mode, "%dK" % size] + ["PASS / PASS"] * 8)
            got = [(shown.tiles[y][18] & 15) << 4 | shown.tiles[y][19] & 15 for y in (6, 7)]
            if got != [bank, last]:
                problems.append("%s with bank %02X of %02X" % (mode, *got))
        return problems
    return check


CHECKS = {
    "Famicom-Tests/n163_rammirroringtest/n163_rammirroringtest.nes": says(200, "WRAM IS NOT MIRRORED"),
    "INC2007Alignment/INC2007Alignment.nes": check_inc_2007,
    MAPPERS + "Submappers/serom.nes": says(200, "All tests passed"),
    "nestests/mmc5_multiplier_check.nes": says(3_000, "Test PASSED."),
    LITTLE + "a53bigchrram/a53bigchrram.nes": keeps(100, z16=3, z17=0),
    LITTLE + "bntest/bntest-aorom.nes": says(200, "0123456701234567", "00004444", tall=True),
    "allpads/allpads.nes": check_allpads,
    LITTLE + "bntest/bntest-h.nes": check_bntest,
    LITTLE + "bntest/bntest-v.nes": check_bntest,
    LITTLE + "fme7acktest/fme7acktest.nes": says(
        200, "$0D=$00   Acked", "$0D=$01   Acked", "$0D=$80   Acked", "$0D=$81   Acked",
        "$0E=$FF   No ack", "$0F=$FF   No ack", tall=True),
    LITTLE + "fme7ramtest/fme7ramtest.nes": says(
        200, "C0: C0 C1 C2 C3 C0 C1 C2 C3", "C8: C0 C1 C2 C3 C0 C1 C2 C3", tall=True),
    LITTLE + "mmc3bigchrram/mmc3bigchrram.nes": says(
        400, "Congratulations!", "This system supports 32 KiB", "CHR RAM.", tall=True, presses=[(60, "T")]),
    LITTLE + "tellinglys/tellinglys.nes": check_telling_lys,
    LITTLE + "test28/test28.nes": check_test28,
    # One bit for each of the eight digits of the readme's results.
    LITTLE + "test78/test78-0h.nes": keeps(100, z11=0b0011_0011),
    LITTLE + "test78/test78-0v.nes": keeps(100, z11=0b0101_0101),
    LITTLE + "test78/test78-submapper1.nes": keeps(100, z11=0b0000_1111),
    LITTLE + "test78/test78-submapper3.nes": keeps(100, z11=0b0011_0101),
    FORUM + "bxrom_512k_test/bxrom_512k_test.nes": check_bxrom,
    FORUM + "dma_sync_test/dma_sync_test_even.nes": dma_sync(corrupt=False),
    FORUM + "dma_sync_test/dma_sync_test_odd.nes": dma_sync(corrupt=True),
    "MesenTests/NES/CPU/dma_sync_test/dma_sync_test.nes": dma_sync(corrupt=False),
    FORUM + "mmc1atest/mmc1atest.nes": check_mmc1a,
    FORUM + "mmc1atest/mmc1atest-sn.nes": check_mmc1a,
    FORUM + "mmc3irqtest/mmc3irqtest.nes": check_mmc3_irq,
    FORUM + "catcmono/catcmono.nes": check_monochrome_race,
    FORUM + "n163_soundram/n163_soundram.nes": check_n163_soundram,
    FORUM + "n163wraptest/n163wraptest.nes": check_n163_wrap,
    FORUM + "ppu_2000_glitch/ppu_2000_glitch.nes": check_scroll_race,
    FORUM + "ppu_2005_glitch/ppu_2005_glitch.nes": check_scroll_race,
    FORUM + "ppu_2100_glitch/ppu_2100_glitch.nes": check_scroll_race,
    FORUM + "ppu_2406_glitch/ppu_2406_glitch.nes": check_scroll_race,
    FORUM + "oamtest3/oam3.nes": check_oam3,
    "2nd2006/roms/2nd2006_next_level.nes": check_second_2006,
    FORUM + "2nd2006-256/256inc.nes": check_256inc,
    FORUM + "split_scroll_test/split_scroll_test/split_scroll_delay.nes": check_split_scroll_delay,
    FORUM + "split_scroll_test_v2/split_scroll_test_v2/split_scroll_test_v2.nes": check_split_scroll,
}
CHECKS.update({APU + "test_%d.nes" % n: (lambda rom, n=n: check_apu_2(rom, n)) for n in range(1, 12)})
CHECKS.update({MAPPERS + "Submappers/%s.nes" % name: check_submapper for name in SUBMAPPER_WANT})
CHECKS.update({MAPPERS + "VRC2-4/vrctest%s.nes" % name: check_vrc24 for name in VRC_WANT})
CHECKS.update({MAPPERS + "VRC6/vrc6test%d.nes" % n: says(700, "All Tests Passed!") for n in (24, 26)})
CHECKS.update({MAPPERS + "Homebrew Mappers/31_test_%d.nes" % size: check_mapper_31(size)
               for size in (16, 32, 64, 128, 256, 512, 1_024)})
CHECKS.update({FORUM + "mmc5ramsize/mmc5ramsize_%s.nes" % name: check_mmc5_ram
               for name in ("s_ines1", "u_ines1", "s_ines2_2u1", *(
                   "%s_ines2_%s" % (kind, size) for kind in "su" for size in "01248"))})


class Matrix(SuiteMatrix, unittest.TestCase):
    expected, checks = EXPECTED_PATH, CHECKS


class Forms(unittest.TestCase):
    """The judges themselves, with made-up input."""

    def test_words_must_all_be_there_and_in_order(self):
        self.assertEqual(missing("a PASS b PASS", ("PASS", "PASS")), [])
        self.assertEqual(missing("a PASS b FAIL", ("PASS", "PASS")), ["no 'PASS'"])
        self.assertEqual(missing("two one", ("one", "two")), ["no 'two'"])

    def test_bad_lines_are_refused(self):
        for text in ("a.nes\tpass\n", "a.nes\tmaybe\trule\n", "a.nes\tfail\trule\n", "b.nes\t# x\na.nes\t# x\n",
                     "a.nes\t# x\na.nes\tpass\trule\n"):
            with self.subTest(text=text), tempfile.TemporaryDirectory() as folder:
                path = os.path.join(folder, "list.txt")
                with open(path, "w", encoding="utf-8") as out:
                    out.write(text)
                self.assertRaises(ValueError, load_expected, path)

    def test_every_fetched_program_has_a_line(self):
        """Not the demos in little-things-nes, nor the copies of nes-audio-tests for a swapped cartridge."""
        listed = set()
        for name in ("suites.txt", "suites_audio.txt", "suites_dma.txt"):
            judged, unjudged = load_expected(os.path.join(ROOT, "tests", "expected", name))
            listed |= set(judged) | set(unjudged)
        for top in ("2nd2006", "allpads", "Famicom-Tests", "INC2007Alignment", "MesenTests", "nes-audio-tests", "nesdev-forum", "nestests"):
            for folder, _, files in os.walk(os.path.join(ROMS, top)):
                for name in files:
                    rel = os.path.relpath(os.path.join(folder, name), ROMS).replace(os.sep, "/")
                    if name.endswith(".nes") and "_nrom" not in name:
                        self.assertIn(rel, listed)

    def test_only_forum_files_may_be_absent(self):
        """`need` fails for the others when RATNES_REQUIRE_ROMS is set, as it is in the hosted job."""
        with self.assertRaises(unittest.SkipTest):
            find(self, FORUM + "no-such-test/none.nes")


if __name__ == "__main__":
    unittest.main()
