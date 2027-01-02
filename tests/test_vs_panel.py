"""The Vs. System: its control panel and its RGB PPUs (`crates/nes/src/vs.rt`, `src/vs.rt`, `src/rgb.rt`).

Programs read the ports the way a game does; what they must see is what
https://www.nesdev.org/wiki/Vs._System#Registers and the board's schematic,
https://nesdev.org/VSSCHEM.pdf, say. How long a coin takes and how long the watchdog waits
were measured on boards: https://forums.nesdev.org/viewtopic.php?p=127443#p127443.
"""
import os
import random
import re
import tempfile
import unittest

from harness import ratnes
from screen_pictures import decode_png
from test_board_mmc5 import _Asm

CYCLES_PER_FRAME = 29780.5
CYCLES_PER_SECOND = 1789773


def vs_image(body, ppu=0, hardware=0, device=4, console=1, chr_rom=bytes(8192)):
    """An image for mapper 99 whose program starts with `body(asm)`, and then stands still."""
    a = _Asm(0xE000)
    a.sei(), a.cld(), a.ldx_imm(0xFF), a.txs()
    a.lda_imm(0x40), a.sta_abs(0x4017)
    body(a)
    a.label("end")
    a.jmp("end")
    prg = bytearray(b"\xEA" * 32768)
    code = a.finish()
    prg[0x6000:0x6000 + len(code)] = code
    prg[0x7FFA:] = a.labels["end"].to_bytes(2, "little") + b"\x00\xE0" + b"\x00\xE0"
    head = bytes([0x4E, 0x45, 0x53, 0x1A, 2, 1, 0x30, 0x68 | console, 0, 0, 0, 0, 0, ppu | hardware << 4, 0, device])
    return head + bytes(prg) + chr_rom


def read_ports(a):
    """$4016 to $10, and $4017 to $11, over and over. The strobe holds the sticks at button A."""
    a.lda_imm(1), a.sta_abs(0x4016)
    a.label("again")
    a.lda_abs(0x4016), a.sta_zp(0x10)
    a.lda_abs(0x4017), a.sta_zp(0x11)
    a.jmp("again")


def count_coins(a):
    """Counts the turns of 20 cycles in which a coin is in the first slot in $10-$11."""
    a.label("again")
    a.lda_abs(0x4017)          # 4: the watchdog's
    a.lda_abs(0x4016)          # 4
    a.emit(0x29, 0x20)         # 2: AND #$20
    a.beq("again")             # 2 when a coin is there
    a.inc_zp(0x10)             # 5
    a.bne("again")             # 3, but for one turn in 256
    a.inc_zp(0x11)
    a.jmp("again")


def count_starts(watch):
    """Counts how often the program starts in $0300, which a reset leaves alone."""
    def body(a):
        a.op_abs(0xEE, 0x0300)
        a.label("again")
        if watch:
            a.lda_abs(0x4017)
        a.jmp("again")
    return body


def read_sticks(a):
    """Eight reads of each port, to $20-$27 and $30-$37, once a frame."""
    a.label("again")
    a.label("wait"), a.bit_abs(0x2002), a.bpl("wait")
    a.lda_imm(1), a.sta_abs(0x4016), a.lda_imm(0), a.sta_abs(0x4016)
    a.ldx_imm(0)
    a.label("next")
    a.lda_abs(0x4016), a.emit(0x29, 1), a.emit(0x95, 0x20)
    a.lda_abs(0x4017), a.emit(0x29, 1), a.emit(0x95, 0x30)
    a.inx(), a.emit(0xE0, 8), a.bne("next")
    a.jmp("again")


# Tiles 0 to 3 are solid, in the colour of their number.
SOLID = b"".join(bytes([255 * (n & 1)] * 8 + [255 * (n >> 1)] * 8) for n in range(4)) + bytes(8192 - 64)


def sixteen_stripes(colours, mask, control=0x2000):
    """A picture of stripes 8 pixels wide: the backdrop, and three more colours, for each of four palettes in turn."""
    def body(a):
        a.lda_imm(0), a.sta_abs(control), a.sta_abs(control ^ 1)
        for turn in range(2):
            a.label("wait%d" % turn), a.bit_abs(0x2002), a.bpl("wait%d" % turn)
        a.lda_imm(0x3F), a.sta_abs(0x2006), a.lda_imm(0), a.sta_abs(0x2006)
        for colour in colours:
            a.lda_imm(colour), a.sta_abs(0x2007)
        a.lda_imm(0x20), a.sta_abs(0x2006), a.lda_imm(0), a.sta_abs(0x2006)
        a.ldy_imm(4), a.ldx_imm(0)
        a.label("tiles")
        a.emit(0x8A, 0x29, 0x03), a.sta_abs(0x2007)          # TXA; AND #3
        a.inx(), a.bne("tiles")
        a.emit(0x88), a.bne("tiles")                         # DEY
        a.lda_imm(0x23), a.sta_abs(0x2006), a.lda_imm(0xC0), a.sta_abs(0x2006)
        a.ldx_imm(16)
        a.label("attributes")
        for palette in range(4):
            a.lda_imm(palette * 0x55), a.sta_abs(0x2007)
        a.dex(), a.bne("attributes")
        a.lda_imm(0), a.sta_abs(0x2005), a.sta_abs(0x2005)
        a.label("start"), a.bit_abs(0x2002), a.bpl("start")
        a.lda_imm(mask), a.sta_abs(control ^ 1)
    return body


# A movie that only says where the clocks stand at power-on.
MOVIE = """rnm 1
region ntsc
power-on.ram fill:00
power-on.alignment {}
port0 gamepad
port1 gamepad
port2 none
f . ........ ........
"""

# What games expect of the four 2C05, and a guess for the first.
# https://www.nesdev.org/wiki/PPU_registers#2C05_identifier
IDENTIFIERS = {8: 0x1E, 9: 0x3D, 10: 0x1C, 11: 0x1B}

# Red, green and blue in octal, 0 to 7, for each PPU number of the header.
PALETTES = {
    0: (
        "333 014 006 326 403 503 510 420 320 120 031 040 022 000 000 000 "
        "555 036 027 407 507 704 700 630 430 140 040 053 044 000 000 000 "
        "777 357 447 637 707 737 740 750 660 360 070 276 077 000 000 000 "
        "777 567 657 757 747 755 764 772 773 572 473 276 467 000 000 000 "
    ),
    2: (
        "755 637 700 447 044 120 222 704 777 333 750 503 403 660 320 777 "
        "357 653 310 360 467 657 764 027 760 276 000 200 666 444 707 014 "
        "003 567 757 070 077 022 053 507 000 420 747 510 407 006 740 000 "
        "000 140 555 031 572 326 770 630 020 036 040 111 773 737 430 473 "
    ),
    3: (
        "000 750 430 572 473 737 044 567 700 407 773 747 777 637 467 040 "
        "020 357 510 666 053 360 200 447 222 707 003 276 657 320 000 326 "
        "403 764 740 757 036 310 555 006 507 760 333 120 027 000 660 777 "
        "653 111 070 630 022 014 704 140 000 077 420 770 755 503 031 444 "
    ),
    4: (
        "507 737 473 555 040 777 567 120 014 000 764 320 704 666 653 467 "
        "447 044 503 027 140 430 630 053 333 326 000 006 700 510 747 755 "
        "637 020 003 770 111 750 740 777 360 403 357 707 036 444 000 310 "
        "077 200 572 757 420 070 660 222 031 000 657 773 407 276 760 022 "
    ),
    5: (
        "430 326 044 660 000 755 014 630 555 310 070 003 764 770 040 572 "
        "737 200 027 747 000 222 510 740 653 053 447 140 403 000 473 357 "
        "503 031 420 006 407 507 333 704 022 666 036 020 111 773 444 707 "
        "757 777 320 700 760 276 777 467 000 750 637 567 360 657 077 120 "
    ),
}


class VsPanelTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def write(self, name, data):
        path = os.path.join(self.dir.name, name)
        with open(path, "wb") as f:
            f.write(data)
        return path

    def peek(self, image, frames, addresses, *args):
        done = ratnes("run", self.write("t.nes", image), "--frames", frames,
                      "--peek", ",".join("%04X" % a for a in addresses), *args)
        self.assertEqual(done.returncode, 0, done.stderr)
        found = dict(re.findall(r"([0-9A-F]{4})=([0-9A-F]{2})", done.stdout.decode()))
        return [int(found["%04X" % a], 16) for a in addresses]

    def ports(self, *args, frames=3, **more):
        return self.peek(vs_image(read_ports, **more), frames, (0x10, 0x11), *args)

    def panel(self, script, **more):
        return self.ports("--panel", script, **more)

    def test_every_line_is_driven(self):
        """All of D1-D7 are the panel's, so nothing of the address's high byte stays on the bus."""
        self.assertEqual(self.ports(), [0x80, 0x00])
        self.assertEqual(self.panel("main"), [0x00, 0x00])
        # A home console leaves $40 there.
        self.assertEqual(self.ports(console=0), [0x40, 0x40])

    def test_switches(self):
        """Switches 1 and 2 are on D3 and D4 of $4016, and 3 to 8 on D2 to D7 of $4017."""
        self.assertEqual(self.panel("dip=FF"), [0x98, 0xFC])
        for number, want in enumerate([(0x88, 0), (0x90, 0)] + [(0x80, 1 << bit) for bit in range(2, 8)]):
            self.assertEqual(self.panel("dip=%02X" % (1 << number)), list(want), "switch %d" % (number + 1))

    def test_coins_and_service(self):
        self.assertEqual(self.panel("coin=2"), [0xA0, 0])
        self.assertEqual(self.panel("coin2=2"), [0xC0, 0])
        self.assertEqual(self.panel("coin=2,coin2=1"), [0xE0, 0])
        self.assertEqual(self.panel("service=2-2"), [0x84, 0])
        self.assertEqual(self.panel("service=0-1"), [0x80, 0])
        self.assertEqual(self.panel("service=0-1,service=2-9,dip=03,main"), [0x1C, 0])

    def test_a_coin_takes_its_time(self):
        """Eight coins took 50 to 80 ms each."""
        def turns(*args):
            low, high = self.peek(vs_image(count_coins), 30, (0x10, 0x11), *args)
            count = low + 256 * high
            return 20 * count + 7 * (count // 256)  # INC $11 and a JMP for the BNE: 7 more
        self.assertEqual(turns(), 0)
        one = turns("--panel", "coin=3")
        self.assertTrue(0.050 < one / CYCLES_PER_SECOND < 0.080, one)
        self.assertAlmostEqual(one, 116000, delta=40)
        self.assertAlmostEqual(turns("--panel", "coin=3,coin=15"), 2 * one, delta=80)
        self.assertEqual(turns("--panel", "coin2=3"), 0)
        # A second coin right behind the first keeps the contact closed.
        self.assertAlmostEqual(turns("--panel", "coin=3,coin=4"), 116000 + CYCLES_PER_FRAME, delta=40)

    def test_movie_drops_a_coin(self):
        """https://fceux.com/web/FM2.html calls bit 4 of a frame's commands "VS Insert Coin"."""
        lines = ["version 3", "port0 1", "port1 1", "port2 0"]
        lines += ["|%d|........|........||" % (16 if i in (4, 14) else 0) for i in range(30)]
        movie = self.write("m.fm2", ("\n".join(lines) + "\n").encode())
        low, high = self.peek(vs_image(count_coins), 30, (0x10, 0x11), "--movie", movie, "--force")
        self.assertAlmostEqual((low + 256 * high) * 20, 2 * 116000, delta=400)
        # On another console the movie is refused.
        done = ratnes("run", self.write("h.nes", vs_image(count_coins, console=0)), "--movie", movie, "--force")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn(b"VS coin", done.stderr)

    def test_a_recording_has_the_coins_or_is_refused(self):
        image = vs_image(count_coins)
        path, out = self.write("t.nes", image), os.path.join(self.dir.name, "out.rnm")
        lines = ["version 3", "port0 1", "port1 1", "port2 0"]
        lines += [f"|{16 if frame == 10 else 0}|........|........||" for frame in range(40)]
        movie = self.write("coin.fm2", "\n".join(lines).encode() + b"\n")
        peek = lambda *args: ratnes("run", path, "--force", "--peek", "10,11", *args)
        want = peek("--movie", movie)
        self.assertEqual(peek("--movie", movie, "--record", out).stdout, want.stdout)
        self.assertEqual(peek("--movie", out).stdout, want.stdout)
        # With --cycles it has `e` lines, which can't say it.
        done = peek("--movie", movie, "--record", out, "--cycles", "1000000")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn(b"coins", done.stderr)

    def test_watchdog(self):
        """Without a read of $4017 the board resets after 1.23 to 1.33 s: twice in 200 frames."""
        starts = lambda watch, frames, *args: self.peek(vs_image(count_starts(watch)), frames, (0x300,), *args)[0]
        self.assertEqual(starts(True, 200), 1)
        self.assertEqual(starts(False, 200), 3)
        self.assertEqual(starts(False, int(1.23 * CYCLES_PER_SECOND / CYCLES_PER_FRAME)), 1)
        self.assertEqual(starts(False, int(1.33 * CYCLES_PER_SECOND / CYCLES_PER_FRAME) + 1), 2)
        # It watches the second CPU only.
        self.assertEqual(starts(False, 200, "--panel", "main"), 1)

    def test_seven_bit_device_number(self):
        # https://www.nesdev.org/wiki/NES_2.0#Default_Expansion_Device
        # $05 denotes the left stick. $45 is the Gigggle TV Pump.
        # Even on a mismatched image that number must not swap sticks.
        row = "|0|.......A|........||\n"
        header = "version 3\nport0 1\nport1 1\nport2 0\n|0|........|........||\n"
        movie = self.write("stick.fm2", (header + row * 4).encode())
        for number, left in ((5, True), (0x85, True), (0x45, False), (0xC5, False)):
            with self.subTest(number=number):
                got = self.ports("--movie", movie, "--force", device=number)
                self.assertEqual([b & 1 for b in got], [0, 1] if left else [1, 0])

    def test_sticks(self):
        """The left stick is on $4017. Whoever has it, buttons 1 to 4 stay where they are."""
        # Both players hold one thing each at a time, in the order of the shift register.
        order = "ABSTUDLR"
        for player in (0, 1):
            for bit, name in enumerate(order):
                held = "".join(c if c == name else "." for c in "RLDUTSBA")
                row = "|0|%s|%s||\n" % ((held, "." * 8) if player == 0 else ("." * 8, held))
                head = "version 3\nport0 1\nport1 1\nport2 0\n|0|........|........||\n"
                movie = self.write("s.fm2", (head + row * 6).encode())
                for device, script in ((4, None), (5, None), (4, "left"), (5, "right")):
                    left = (device == 5) if script is None else script == "left"
                    args = [] if script is None else ["--panel", script]
                    got = self.peek(vs_image(read_sticks, device=device), 5, list(range(0x20, 0x28)) + list(range(0x30, 0x38)),
                                    "--movie", movie, "--force", *args)
                    port = player if name in "ST" or not left else 1 - player
                    want = [0] * 16
                    want[8 * port + bit] = 1
                    self.assertEqual(got, want, (player, name, device, script))

    def gun(self, colour, *args, ppu=0, **more):
        """The eight bits that a gun at $4016 sends just after a frame of this colour, and those of the other stick."""
        def body(a):
            sixteen_stripes([colour] * 16, 0x0A)(a)
            read_sticks(a)
        return self.peek(vs_image(body, ppu=ppu, chr_rom=SOLID, **more), 8, list(range(0x20, 0x28)) + list(range(0x30, 0x38)), *args)

    def test_a_light_gun_stands_in_for_the_right_stick(self):
        """"This Zapper communicates with the same protocol as the standard controller": Up is always held, Left is the
        light, and Right the trigger. https://www.nesdev.org/wiki/Zapper#Output_($4016/$4017_read)"""
        for colour, spec, light, trigger in (
            (0x30, "1:128/232", 1, 0), (0x30, "1:away", 0, 0), (0x0F, "1:128/232", 0, 0), (0x30, "1:128/40", 0, 0),
            (0x30, "1:128/232,5=128/232+", 1, 1), (0x0F, "1:away,5=away+", 0, 1),
        ):
            for more in ({}, {"device": 5}):
                with self.subTest(colour=colour, spec=spec, **more):
                    self.assertEqual(self.gun(colour, "--zapper", spec, **more), [0, 0, 0, 0, 1, 0, light, trigger] + [0] * 8)

    def test_the_gun_sees_the_colours_of_the_cabinets_ppu(self):
        """$3E is black on a home console and cyan on the 2C04-0004."""
        self.assertEqual(self.gun(0x3E, "--zapper", "1:128/232", ppu=0)[6], 0)
        self.assertEqual(self.gun(0x3E, "--zapper", "1:128/232", ppu=5)[6], 1)

    def test_a_movie_holds_the_gun(self):
        for aim, light in (("128 232 0 0 0", 1), ("128 40 0 0 0", 0)):
            movie = self.write("m.fm2", b"version 3\nport0 2\nport1 1\nport2 0\n" + b"|0|%s|........||\n" % aim.encode() * 8)
            self.assertEqual(self.gun(0x30, "--movie", movie, "--force"), [0, 0, 0, 0, 1, 0, light, 0] + [0] * 8, aim)

    def test_what_a_cabinet_has_no_place_for(self):
        path = self.write("t.nes", vs_image(read_ports))
        for more in (("--zapper", "2:1/1"), ("--zapper", "expansion:1/1"), ("--zapper", "1:1/1", "--zapper", "1:2/2"),
                     ("--vaus", "1:5"), ("--vaus", "expansion:5")):
            done = ratnes("run", path, "--frames", 1, *more)
            self.assertNotEqual(done.returncode, 0, more)
            self.assertIn(b"a Vs. System", done.stderr, more)
        four = self.write("f.fm2", b"version 3\nfourscore 1\n|0|........|........|........|........||\n")
        self.assertIn(b"a Vs. System", ratnes("run", path, "--movie", four, "--force").stderr)

    def test_playchoice(self):
        """The machine for the home console's own games has a 2C03 too, but no panel.
        https://www.nesdev.org/wiki/INES#Flags_7"""
        screen = [0x16, 0x21, 0x2A, 0x30] * 4
        want = self.colours(screen, 0)
        self.assertNotEqual(self.colours(screen, 0, console=0), want)
        self.assertEqual(self.colours(screen, 0, console=2), want)
        image = bytearray(vs_image(read_ports, console=2))
        self.assertEqual(self.peek(bytes(image), 3, (0x10, 0x11)), [0x40, 0x40])
        self.assertIn("console: playchoice-10", ratnes("info", self.write("p.nes", bytes(image))).stdout.decode())
        # An old header says it with bit 1 of byte 7, if nothing wrote over it.
        image[4:16] = bytes([2, 1, 0x10, 0x02] + [0] * 8)
        self.assertIn("console: playchoice-10", ratnes("info", self.write("p.nes", bytes(image))).stdout.decode())
        image[12:16] = b"Dude"
        self.assertNotIn("console:", ratnes("info", self.write("p.nes", bytes(image))).stdout.decode())

    def test_after_the_eighth_button(self):
        """The shift register's serial input is grounded, and the buffer behind it inverts: from there on D0 is 1."""
        def body(a):
            a.lda_imm(1), a.sta_abs(0x4016), a.lda_imm(0), a.sta_abs(0x4016)
            a.ldx_imm(0)
            a.label("next")
            a.lda_abs(0x4016), a.emit(0x95, 0x20), a.lda_abs(0x4017), a.emit(0x95, 0x30)
            a.inx(), a.emit(0xE0, 10), a.bne("next")
        got = self.peek(vs_image(body), 2, list(range(0x20, 0x2A)) + list(range(0x30, 0x3A)))
        self.assertEqual(got, [0x80] * 8 + [0x81] * 2 + [0x00] * 8 + [0x01] * 2)

    def colours(self, want, ppu, mask=0x0A, **more):
        """What the PNG has for these 16 colour numbers; each palette's first is the backdrop."""
        path = os.path.join(self.dir.name, "out.png")
        body = sixteen_stripes(want, mask, 0x2001 if ppu in IDENTIFIERS else 0x2000)
        image = vs_image(body, ppu=ppu, chr_rom=SOLID, **more)
        done = ratnes("run", self.write("t.nes", image), "--frames", 6, "--png", path)
        self.assertEqual(done.returncode, 0, done.stderr)
        with open(path, "rb") as f:
            _, _, rows = decode_png(f.read())
        return [rows[100][8 * i + 4] for i in range(16)]

    def test_palettes(self):
        """All 64 entries of each table, as https://www.nesdev.org/wiki/PPU_palettes#RGB draws them in octal."""
        for ppu, row in PALETTES.items():
            table = [tuple(int(d) for d in entry) for entry in "".join(row).split()]
            self.assertEqual(len(table), 64)
            for first in range(0, 64, 12):
                numbers = [(first + i) % 64 for i in range(12)]
                screen = []
                for palette in range(4):
                    screen += [0x0F] + numbers[3 * palette:3 * palette + 3]
                got = self.colours(screen, ppu)
                self.assertEqual(got, [tuple(round(d * 255 / 7) for d in table[n]) for n in screen], (ppu, first))

    def test_emphasis_and_grey(self):
        """An emphasis bit drives its own channel to the full; the grey bit takes the first column of the same row."""
        screen = [0x0F, 0x21, 0x16, 0x2A] * 4
        for mask, channel in ((0x20, 0), (0x40, 1), (0x80, 2)):
            for ppu in (0, 2):
                plain, tinted = self.colours(screen, ppu), self.colours(screen, ppu, 0x0A | mask)
                for before, after in zip(plain, tinted):
                    self.assertEqual(after, tuple(255 if i == channel else before[i] for i in range(3)))
        for ppu in (0, 5):
            self.assertEqual(self.colours(screen, ppu, 0x0B), self.colours([0x00, 0x20, 0x10, 0x20] * 4, ppu))

    def test_exchanged_registers(self):
        """A 2C05 has PPUCTRL at $2001 and PPUMASK at $2000, and the colours of a 2C03."""
        screen = [0x0F, 0x21, 0x16, 0x2A] * 4
        for ppu in IDENTIFIERS:
            self.assertEqual(self.colours(screen, ppu), self.colours(screen, 0))

        def step(control):
            """Bit 2 of PPUCTRL makes $2007 step by 32. The mirrors at $3FF8 and $3FF9 do the same as $2000 and $2001."""
            def body(a):
                a.lda_imm(0), a.sta_abs(0x2000), a.sta_abs(0x2001)
                for turn in range(2):
                    a.label("wait%d" % turn), a.bit_abs(0x2002), a.bpl("wait%d" % turn)
                a.lda_imm(4), a.sta_abs(control)
                a.lda_imm(0x20), a.sta_abs(0x2006), a.lda_imm(0), a.sta_abs(0x2006)
                a.lda_imm(0x55), a.sta_abs(0x2007), a.lda_imm(0x66), a.sta_abs(0x2007)
                a.lda_imm(0x20), a.sta_abs(0x2006), a.lda_imm(0x20), a.sta_abs(0x2006)
                a.lda_abs(0x2007), a.lda_abs(0x2007), a.sta_abs(0x0010)
            return body
        for ppu, control, want in ((0, 0x2000, 0x66), (0, 0x2001, 0), (9, 0x2001, 0x66), (9, 0x2000, 0),
                                   (0, 0x3FF8, 0x66), (0, 0x3FF9, 0), (9, 0x3FF9, 0x66), (9, 0x3FF8, 0)):
            self.assertEqual(self.peek(vs_image(step(control), ppu=ppu), 6, (0x10,)), [want], (ppu, hex(control)))

    def test_exchanged_registers_keep_their_instants(self):
        """A write takes effect in the same master clock on a 2C05 as on a 2C03, whichever address the register has.

        PPUCTRL follows the bus two master clocks sooner than PPUMASK lets greyscale through, so in one position of the
        clocks a dot begins between the two. A turn of 38 cycles drifts by a dot for each line, and by the other count of NOPs the
        writes get to the other dots. The same picture from both then needs the same instants. UNPINNED: no netlist of a 2C05 is published.
        https://www.nesdev.org/wiki/Vs._System#Registers
        """
        tiles = bytes(random.Random(5).randrange(256) for _ in range(8192))

        def body(control, nops):
            def write(a):
                sixteen_stripes([0x0F, 0x21, 0x16, 0x2A] * 4, 0x1E, control)(a)
                for _ in range(nops):
                    a.emit(0xEA)
                a.label("turn")
                for value, register in ((0x11, control), (0x1F, control ^ 1), (0x00, control), (0x1E, control ^ 1)):
                    a.lda_imm(value), a.sta_abs(register)
                for _ in range(5):
                    a.emit(0xEA)
                a.jmp("turn")
            return write

        def picture(ppu, control, nops, alignment):
            path = self.write("t.nes", vs_image(body(control, nops), ppu=ppu, chr_rom=tiles))
            movie = self.write("t.rnm", MOVIE.format(alignment).encode())
            done = ratnes("run", path, "--movie", movie, "--force", "--frames", 9, "--hash")
            return re.findall(r"[0-9a-f]{16,}", done.stdout.decode())

        for alignment in range(4):
            for nops in range(3):
                with self.subTest(alignment=alignment, nops=nops):
                    want = picture(0, 0x2000, nops, alignment)
                    self.assertTrue(want)
                    self.assertEqual(picture(9, 0x2001, nops, alignment), want)

    def test_identifier(self):
        """A 2C05 drives all of PPUSTATUS, and what it drives stays on the PPU's own bus."""
        def body(a):
            for turn in range(2):
                a.label("wait%d" % turn), a.bit_abs(0x2002), a.bpl("wait%d" % turn)
            for at, last in ((0x10, 0xFF), (0x12, 0x00)):
                a.lda_imm(last), a.sta_abs(0x2003)                       # On the PPU's bus.
                a.lda_abs(0x2002), a.sta_abs(at)
                a.lda_abs(0x2000), a.sta_abs(at + 1)                     # Not readable: the bus again.
        for ppu in (0, 2):
            self.assertEqual(self.peek(vs_image(body, ppu=ppu), 6, range(0x10, 0x14)), [0x1F, 0x1F, 0, 0])
        for ppu, identifier in IDENTIFIERS.items():
            self.assertEqual(self.peek(vs_image(body, ppu=ppu), 6, range(0x10, 0x14)), [identifier] * 4)

    def test_no_dot_is_left_out(self):
        """60 frames with the picture on: an RGB PPU's are all 341 x 262 dots, and a 2C02 leaves one out of every other.

        They end before the watchdog bites, for the program doesn't read $4017.
        """
        def dots(frames, **more):
            path = self.write("t.nes", vs_image(sixteen_stripes([0] * 16, 0x0A, 0x2001 if more.get("ppu") == 9 else 0x2000), **more))
            done = ratnes("run", path, "--frames", frames, "--time")
            return int(re.search(r"master: (\d+)", done.stdout.decode())[1]) // 4
        for ppu in (0, 2, 5, 9):
            self.assertAlmostEqual(dots(70, ppu=ppu) - dots(10, ppu=ppu), 60 * 341 * 262, delta=3)
        self.assertAlmostEqual(dots(70, console=0) - dots(10, console=0), 60 * 341 * 262 - 30, delta=3)

    def test_memories_that_cannot_be_read(self):
        """`$2004` is the PPU's bus and the palette's place is the memory outside, unless `--ppu` names a later chip.

        https://www.nesdev.org/wiki/PPU_variants
        """
        def body(a):
            for turn in range(2):
                a.label("wait%d" % turn), a.bit_abs(0x2002), a.bpl("wait%d" % turn)
            a.lda_imm(5), a.sta_abs(0x2003), a.lda_imm(0xA9), a.sta_abs(0x2004)
            for high, low, value in ((0x2F, 1, 0xB1), (0x3F, 1, 0x16)):
                a.lda_imm(high), a.sta_abs(0x2006), a.lda_imm(low), a.sta_abs(0x2006)
                a.lda_imm(value), a.sta_abs(0x2007)
            a.lda_imm(0x3F), a.sta_abs(0x2006), a.lda_imm(1), a.sta_abs(0x2006)
            a.lda_abs(0x2007), a.sta_zp(0x10), a.lda_abs(0x2007), a.sta_zp(0x11)
            a.lda_imm(5), a.sta_abs(0x2003), a.lda_abs(0x2004), a.sta_zp(0x12)
        where = (0x10, 0x11, 0x12)
        on_the_bus, readable = [0x00, 0xB1, 0x05], [0x16, 0x00, 0xA9]
        for ppu in (0, 2):
            self.assertEqual(self.peek(vs_image(body, ppu=ppu), 6, where), on_the_bus, ppu)
        self.assertEqual(self.peek(vs_image(body), 6, where, "--ppu", "2c02g"), readable)
        home = vs_image(body, console=0)
        self.assertEqual(self.peek(home, 6, where), readable)
        for name in ("2c02e", "2c03"):
            self.assertEqual(self.peek(home, 6, where, "--ppu", name), on_the_bus, name)
        self.assertEqual(self.peek(home, 6, where, "--panel", "on"), on_the_bus)
        path = self.write("t.nes", home)
        for command, more in (("run", ("--frames", 1)), ("pipe", ())):
            bad = ratnes(command, path, *more, "--ppu", "2c99")
            self.assertNotEqual(bad.returncode, 0)
            self.assertIn(b"unknown --ppu", bad.stderr)
        bad = ratnes("pipe", path, "--ppu", "2c03", "--record", os.path.join(self.dir.name, "r.rnm"))
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn(b"--record cannot be used with --ppu", bad.stderr)

    def test_what_asks_for_a_panel(self):
        """A NES 2.0 header's console type, or bit 0 of byte 7 in a clean iNES header."""
        image = bytearray(vs_image(read_ports))
        image[7], image[13:16] = 0x61, bytes(3)
        self.assertEqual(self.peek(bytes(image), 3, (0x10, 0x11)), [0x80, 0])
        image[15] = 1
        # The mapper's high half is lost with the rest of a header that something wrote over.
        self.assertEqual(ratnes("info", self.write("d.nes", bytes(image))).stdout.decode().splitlines()[1], "mapper: 3")
        self.assertEqual(self.ports(console=0), [0x40, 0x40])
        self.assertEqual(self.panel("on", console=0), [0x80, 0])
        self.assertEqual(self.panel("on", console=2), [0x80, 0])

    def test_info(self):
        def info(**more):
            return ratnes("info", self.write("t.nes", vs_image(read_ports, **more))).stdout.decode().splitlines()[15:]
        self.assertEqual(info(), ["console: vs", "vs_ppu: 2C03", "vs_board: unisystem", "first_stick: right"])
        self.assertEqual(info(ppu=5, device=5), ["console: vs", "vs_ppu: 2C04-0004", "vs_board: unisystem", "first_stick: left"])
        self.assertEqual(info(ppu=9, hardware=5)[1:3], ["vs_ppu: 2C05-02", "vs_board: dualsystem"])
        self.assertEqual(info(console=0), [])

    def test_bad_scripts_are_refused(self):
        path = self.write("t.nes", vs_image(read_ports))
        for script in ("", "dip", "dip=100", "dip=G", "coin", "coin=x", "coin3=1", "service=5", "service=5-4", "up", "on,left"):
            done = ratnes("run", path, "--frames", 1, "--panel", script)
            self.assertNotEqual(done.returncode, 0, script)
            self.assertIn(b"--panel expects", done.stderr, script)
        done = ratnes("run", path, "--frames", 1, "--panel", "on", "--vaus", "1:5")
        self.assertNotEqual(done.returncode, 0)


if __name__ == "__main__":
    unittest.main()
