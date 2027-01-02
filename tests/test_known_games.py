"""Games whose iNES 1.0 header can't name their board are told by a checksum (src/known.rt).

No image of a game is needed: the last four bytes of a synthetic one are chosen so that it has the
CRC-32 of the game. https://www.nesdev.org/wiki/NES_2.0_submappers
"""
import hashlib
import os
import re
import subprocess
import sys
import tempfile
import unittest
import zlib

from harness import RATNES, ines, ratnes

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tools", "boards"), os.path.join(ROOT, "tools", "play")]
import headers  # noqa: E402
import serve_client  # noqa: E402

HOLY_DIVER = 0xBA51AC6F
COSMO_CARRIER = 0x3D1C3137
FRIDAY_THE_13TH = 0xBEB15855
MAGIC_JOHN = 0xD8748E0A
FIRE_HAWK = 0x1BC686A8
# Games that read where their cartridge has no RAM. An old header promises 8 KiB.
READ_OPEN_BUS = {int(crc, 16) for crc in headers.seen_reading()}


def table():
    """{crc: (header bytes 6, 7, 8, 10, 11 and 12, mapper, submapper, title)}"""
    with open(os.path.join(ROOT, "src", "known.rt"), encoding="utf-8") as source:
        rows = re.findall(r"^    0x(\w{8}), 0x(\w{8}), 0x(\w{4}), // (\d+)\.(\d+) (.*)$", source.read(), re.M)
    return {int(c, 16): (bytes.fromhex(a + b), int(m), int(s), t) for c, a, b, m, s, t in rows}


def forged(body, crc):
    """`body` with four bytes at its end changed so that its CRC-32 is `crc`."""
    step = [0] * 256
    for n in range(256):
        c = n
        for _ in range(8):
            c = c >> 1 ^ (0xEDB88320 if c & 1 else 0)
        step[n] = c
    by_top = {value >> 24: n for n, value in enumerate(step)}
    want = crc ^ 0xFFFFFFFF
    for _ in range(4):
        n = by_top[want >> 24]
        want = (want ^ step[n]) << 8 & 0xFFFFFFFF | n
    start = zlib.crc32(body[:-4]) ^ 0xFFFFFFFF
    out = body[:-4] + (start ^ want).to_bytes(4, "little")
    assert zlib.crc32(out) == crc
    return out


def image(crc, mapper, prg=2, chr_units=1, flags6=0, seven=0):
    whole = ines(bytes(prg * 16384), bytes(chr_units * 8192), mapper, flags6)
    head = bytearray(whole[:16])
    head[7] |= seven
    return bytes(head) + forged(whole[16:], crc)


class KnownGames(unittest.TestCase):
    def info(self, data):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "game.nes")
            with open(path, "wb") as out:
                out.write(data)
            done = ratnes("info", path)
        self.assertEqual(done.returncode, 0, done.stderr)
        return dict(line.split(": ", 1) for line in done.stdout.decode().splitlines())

    def test_the_two_games_of_mapper_78(self):
        """Holy Diver switches H and V, Cosmo Carrier one screen; their old headers are equal.
        https://www.nesdev.org/wiki/INES_Mapper_078"""
        for crc, submapper in ((HOLY_DIVER, "3"), (COSMO_CARRIER, "1")):
            found = self.info(image(crc, 78, 8, 16))
            self.assertEqual((found["mapper"], found["submapper"]), ("78", submapper))
            self.assertEqual(found["named_by"], "checksum")
            self.assertEqual(found["format"], "nes2")

    def test_an_unknown_image_keeps_its_header(self):
        found = self.info(image(HOLY_DIVER ^ 1, 78, 8, 16))
        self.assertEqual((found["format"], found["submapper"], found["prg_ram"]), ("ines", "0", "8192"))
        self.assertNotIn("named_by", found)

    def test_a_nes2_header_is_believed(self):
        """The checksum is only for headers that can't say it."""
        found = self.info(image(HOLY_DIVER, 78, 8, 16, seven=0x08))
        self.assertEqual((found["format"], found["submapper"]), ("nes2", "0"))
        self.assertNotIn("named_by", found)

    def test_a_dirty_old_header_is_not(self):
        """Old tools wrote their names over bytes 7 to 15; what they left says nothing."""
        whole = image(HOLY_DIVER, 78, 8, 16)
        found = self.info(whole[:7] + b"DiskDude!" + whole[16:])
        self.assertEqual((found["mapper"], found["submapper"]), ("78", "3"))

    def test_bit_3_names_a_board_on_70_and_78(self):
        """There it never meant four screens. https://www.nesdev.org/wiki/INES#Nametable_Arrangement"""
        body = bytes(8 * 16384 + 16 * 8192)
        for mapper, board in ((70, ("152", "0")), (78, ("78", "3"))):
            head = b"NES\x1a" + bytes([8, 16, mapper << 4 & 0xF0 | 8, mapper & 0xF0]) + bytes(8)
            found = self.info(head + body)
            self.assertEqual((found["mapper"], found["submapper"]), board)
            self.assertEqual((found["named_by"], found["mirroring"], found["prg_ram"]), ("flag", "horizontal", "8192"))
            plain = self.info(head[:6] + bytes([mapper << 4 & 0xF0]) + head[7:] + body)
            self.assertEqual((plain["mapper"], plain["submapper"]), (str(mapper), "0"))
            self.assertNotIn("named_by", plain)

    def test_bit_3_is_four_screens_elsewhere(self):
        for mapper in (0, 1, 4, 206):
            head = b"NES\x1a" + bytes([2, 1, mapper << 4 & 0xF0 | 8, mapper & 0xF0]) + bytes(8)
            found = self.info(head + bytes(2 * 16384 + 8192))
            self.assertEqual((found["mirroring"], "named_by" in found), ("four-screen", False))

    def test_a_game_without_ram_reads_the_bus(self):
        """Friday the 13th reads $6D8C, where its cartridge has nothing. The last byte on the bus is the address's high one.
        https://www.nesdev.org/wiki/Open_bus_behavior"""
        # lda #$8C; sta $0D; lda #$6D; sta $0E; ldy #0; lda ($0D),y; sta $10; lda $7F01; sta $11; then for ever
        code = bytes.fromhex("A98C850DA96D850EA000B10D8510AD017F8511") + bytes.fromhex("4C1380")
        prg = (code.ljust(0x7FFA, b"\xEA") + bytes.fromhex("008000800080")).ljust(0x8000, b"\0")
        for crc, want in ((FRIDAY_THE_13TH, "6D7F"), (FRIDAY_THE_13TH ^ 1, "0000")):
            whole = ines(prg, bytes(8192), 3)
            with tempfile.TemporaryDirectory() as folder:
                path = os.path.join(folder, "game.nes")
                with open(path, "wb") as out:
                    out.write(whole[:16] + forged(whole[16:], crc))
                said = subprocess.run([RATNES, "pipe", path], input=b"step_n 3 00 00\npeek 10 2\nquit\n", capture_output=True, timeout=60).stdout
            self.assertIn(want.encode(), said.split(), said)

    def test_a_game_for_every_region_takes_the_one_of_its_movie(self):
        """The table's header says that *Fire Hawk* is for NTSC and PAL. The old one can't say it.
        https://www.nesdev.org/wiki/NES_2.0#CPU/PPU_Timing"""
        with tempfile.TemporaryDirectory() as folder:
            movie = os.path.join(folder, "pal.fm2")
            with open(movie, "w") as out:
                out.write("version 3\npalFlag 1\nport0 1\nport1 1\nport2 0\n" + "|0|........|........||\n" * 3)
            for crc, right in ((FIRE_HAWK, True), (HOLY_DIVER, False)):
                path = os.path.join(folder, "%08X.nes" % crc)
                with open(path, "wb") as out:
                    out.write(image(crc, 71 if right else 78, 8, 0 if right else 16))
                done = ratnes("run", path, "--movie", movie)
                self.assertEqual(done.returncode == 0, right, done.stderr)

    def early(self, folder, crc):
        """A program that sets the backdrop's colour at once after power-on, reads it back into $10 and takes the PPU's
        address away from the palette, whose entry would show otherwise."""
        to_3f00 = bytes.fromhex("A93F8D0620A9008D0620")
        code = b"\x78" + to_3f00 + bytes.fromhex("A92A8D0720") + to_3f00 + bytes.fromhex("AD07208510") + bytes.fromhex("A9008D06208D0620" "4C2780")
        self.assertEqual(code[-3:], bytes([0x4C, len(code) - 3, 0x80]))
        prg = (code.ljust(0x7FFA, b"\xEA") + bytes.fromhex("008000800080")).ljust(0x8000, b"\0")
        whole = ines(prg, bytes(8192), 3)
        path = os.path.join(folder, "%08X.nes" % crc)
        with open(path, "wb") as out:
            out.write(whole[:16] + forged(whole[16:], crc))
        return path

    def test_recognition_with_bytes_after_the_cartridge(self):
        # Console detection includes the extra bytes in the checksum.
        # Exercise every final group length with nonuniform input.
        with tempfile.TemporaryDirectory() as folder:
            path = self.early(folder, MAGIC_JOHN)
            with open(path, "rb") as f:
                data = f.read()
            for length in range(4):
                body = data[16:] + bytes(range(256)) + b"xyz"[:length]
                for crc, expected in ((MAGIC_JOHN, b"2A"), (MAGIC_JOHN ^ 1, b"00")):
                    with self.subTest(length=length, known=crc == MAGIC_JOHN):
                        with open(path, "wb") as f:
                            f.write(data[:16] + forged(body, crc))
                        done = ratnes("run", path, "--frames", 2, "--peek", "0010")
                        self.assertEqual(done.returncode, 0, done.stderr)
                        self.assertIn(b"0010=" + expected, done.stdout)

    def test_a_game_that_needs_a_famicom_gets_one(self):
        """Magic John writes to the PPU after 9,217 cycles. An NES ignores that, "so the game will not boot on that system".
        https://www.nesdev.org/wiki/PPU_power_up_state#Famicom"""
        with tempfile.TemporaryDirectory() as folder:
            game, other = self.early(folder, MAGIC_JOHN), self.early(folder, MAGIC_JOHN ^ 1)
            movie = os.path.join(folder, "early.rnm")
            for path, options, want in ((game, (), b"2A"), (game, ("--console", "nes-001"), b"00"), (other, (), b"00"),
                                        (game, ("--ppu-warmup", "on"), b"00"), (other, ("--console", "famicom"), b"2A")):
                done = ratnes("run", path, "--frames", "2", "--peek", "0010", *options)
                self.assertIn(b"0010=" + want, done.stdout, (path, options, done.stderr))
                done = subprocess.run([RATNES, "pipe", path, *options], input=b"step_n 2 00 00\npeek 10 1\nquit\n", capture_output=True, timeout=60)
                self.assertIn(want, done.stdout.split(), (path, options, done.stderr))
            for path, shown in ((game, True), (other, False)):
                client = serve_client.ServeClient(RATNES, path, movie_out=movie)
                self.addCleanup(client.close)
                pictures = [client.step(0, 0).video, client.step(0, 0, power=True).video, client.step(0, 0).video]
                client.quit()
                self.assertEqual(client.wait(), 0)
                self.assertEqual(any(pictures[2]), shown, "a picture of colour 0 has only zeros")
                run = ratnes("run", path, "--movie", movie, "--hash-every", 1)
                self.assertEqual(re.findall(rb"sha256=(\w+)", run.stdout), [hashlib.sha256(p).hexdigest().encode() for p in pictures], run.stderr)

    def test_what_else_the_need_for_a_famicom_changes(self):
        with tempfile.TemporaryDirectory() as folder:
            game, movie = self.early(folder, MAGIC_JOHN), os.path.join(folder, "early.rnm")
            self.assertEqual(self.info(open(game, "rb").read())["console"], "famicom")
            self.assertNotIn("console", self.info(open(self.early(folder, MAGIC_JOHN ^ 1), "rb").read()))
            # A recording plays on a Famicom again, so that one of another console would not be what was played.
            for command in (("run", game, "--frames", "2"), ("pipe", game)):
                for options, allowed in (((), True), (("--console", "nes-001"), False), (("--console", "nes-101"), False)):
                    done = subprocess.run([RATNES, *command, "--record", movie, *options], input=b"step_n 2 00 00\nquit\n",
                                          capture_output=True, timeout=60)
                    self.assertEqual(done.returncode == 0, allowed, (command[0], options, done.stderr))
                again = ratnes("run", game, "--movie", movie, "--peek", "0010")
                self.assertIn(b"0010=2A", again.stdout, again.stderr)
            for command in (("search", game, "--start-movie", movie, "--buttons", "-", "--max-depth", 0, "--goal", "eq:0010:2A"),
                            ("opening", game, "--goal", "eq:0010:2A")):
                done = ratnes(*command)
                self.assertNotEqual(done.returncode, 0)
                self.assertIn(b"games that need a Famicom are not supported", done.stderr)

    def test_beam_uses_the_famicom_of_run_and_pipe(self):
        with tempfile.TemporaryDirectory() as folder:
            game = self.early(folder, MAGIC_JOHN)
            movie = os.path.join(folder, "start.rnm")
            record = ratnes("run", game, "--frames", 2, "--record", movie)
            self.assertEqual(record.returncode, 0, record.stderr)
            for start in (0, 2):
                out = os.path.join(folder, f"winner-{start}.rnm")
                done = ratnes("search", game, "--start-movie", movie, "--start-frames", start,
                              "--buttons", "-,R,L,D,U,B,RB,LB,UB,DB,A,RA,LA,UA,DA,AB",
                              "--goal", "eq:0010:2A", "--beam", 8, "--threads", 2,
                              "--score", "0010", "--max-depth", 2, "--write-movie", out)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertIn(b"found depth 1" if start == 0 else b"found depth 0", done.stdout)
                again = ratnes("run", game, "--movie", out, "--peek", "0010")
                self.assertEqual(again.returncode, 0, again.stderr)
                self.assertIn(b"0010=2A", again.stdout)

    def test_the_games_that_need_a_famicom(self):
        """The list in the source is that of tools/boards/famicom.txt."""
        with open(os.path.join(ROOT, "src", "known.rt"), encoding="utf-8") as source:
            text = source.read()
        table = text[text.index("const FAMICOM"):]
        rows = re.findall(r"^    0x(\w{8}), // (.*)$", table[: table.index("];")], re.M)
        with open(os.path.join(ROOT, "tools", "boards", "famicom.txt"), encoding="utf-8") as listed:
            want = [tuple(line.rstrip("\n").split(" ", 1)) for line in listed if line.strip() and line[0] != "#"]
        self.assertEqual(rows, want)
        self.assertIn("%08X" % MAGIC_JOHN, dict(want))

    def test_every_row(self):
        rows = table()
        self.assertGreater(len(rows), 200)
        for crc, (head, mapper, submapper, title) in rows.items():
            with self.subTest(title=title):
                self.assertEqual(head[0] >> 4 | head[1] & 0xF0 | (head[2] & 15) << 8, mapper)
                self.assertEqual((head[1] & 0x0F, head[2] >> 4, head[0] & 4), (8, submapper, 0))
                # Each is there because a plain header leaves something out.
                ram = sum(64 << n for n in (head[3] & 15, head[3] >> 4) if n)
                self.assertTrue(mapper > 255 or ram > 8192 or crc in READ_OPEN_BUS and not ram or head[5] in (1, 3)
                                or "%08X" % crc in headers.WRONG_MAPPER
                                or submapper and (mapper, submapper) not in headers.SAME)

    def test_a_board_from_each_mapper(self):
        """One game of each mapper and submapper is read, and with the RAM the table gives it."""
        seen = set()
        for crc, (head, mapper, submapper, title) in table().items():
            if (mapper, submapper) in seen:
                continue
            seen.add((mapper, submapper))
            with self.subTest(title=title):
                found = self.info(image(crc, mapper & 255))
                self.assertEqual((int(found["mapper"]), int(found["submapper"])), (mapper, submapper))
                self.assertEqual(int(found["prg_ram"]), 64 << (head[3] & 15) if head[3] & 15 else 0)
                self.assertEqual(int(found["prg_nvram"]), 64 << (head[3] >> 4) if head[3] >> 4 else 0)
                self.assertNotEqual(found["board"], "unknown")


if __name__ == "__main__":
    unittest.main()
