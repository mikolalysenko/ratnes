"""Games whose iNES 1.0 header can't name their board are told by a checksum (src/known.rt).

No image of a game is needed: the last four bytes of a synthetic one are chosen so that it has the
CRC-32 of the game. https://www.nesdev.org/wiki/NES_2.0_submappers
"""
import os
import re
import sys
import tempfile
import unittest
import zlib

from harness import ines, ratnes

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools", "boards"))
import headers  # noqa: E402

HOLY_DIVER = 0xBA51AC6F
COSMO_CARRIER = 0x3D1C3137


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

    def test_every_row(self):
        rows = table()
        self.assertGreater(len(rows), 200)
        for crc, (head, mapper, submapper, title) in rows.items():
            with self.subTest(title=title):
                self.assertEqual(head[0] >> 4 | head[1] & 0xF0 | (head[2] & 15) << 8, mapper)
                self.assertEqual((head[1] & 0x0F, head[2] >> 4, head[0] & 4), (8, submapper, 0))
                # Each is there because a plain header leaves something out.
                ram = sum(64 << n for n in (head[3] & 15, head[3] >> 4) if n)
                self.assertTrue(mapper > 255 or ram > 8192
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
