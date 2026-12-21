"""Commercial-game playback test for Super Mario Bros. (World) using TASVideos
publication 1715 (`smb-warps-happylee.fm2`).

Not named `test_*.py` so it never runs in the ordinary test suite or CI.
Run manually inside the builder sandbox with:
    tools/builder.sh dev
    tools/builder.sh run env RATNES=/work/build/ratnes-dev \\
        python3 -B -m unittest discover -s /ratnes/tests -p 'games_*.py'
"""
import hashlib
import os
import re
import tempfile
import unittest

from harness import ratnes

ROM_NAME = "Super Mario Bros. (World).nes"
FM2_NAME = "smb-warps-happylee.fm2"
EXPECTED_FRAMES = 17867
EXPECTED_TIME = "0:04:57.292"


def _game_files():
    games_dir = os.environ.get("RATNES_GAMES", "")
    if not games_dir:
        return None, None
    return os.path.join(games_dir, ROM_NAME), os.path.join(games_dir, FM2_NAME)


def _prg_chr_md5(rom_path):
    with open(rom_path, "rb") as f:
        data = f.read()
    # Skip 16-byte iNES header (and 512-byte trainer if flags6 bit 2 is set).
    flags6 = data[6]
    prg_banks = data[4]
    chr_banks = data[5]
    offset = 16 + (512 if (flags6 & 0x04) else 0)
    size = prg_banks * 16384 + chr_banks * 8192
    return hashlib.md5(data[offset:offset + size]).hexdigest()


def _parse_kv_and_peeks(stdout_bytes):
    kv = {}
    peeks = {}
    hash_line = None
    for line in stdout_bytes.decode("utf-8").splitlines():
        if line.startswith("peek "):
            addr, val = line[5:].split("=", 1)
            peeks[addr] = val
        elif line.startswith("hash "):
            hash_line = line
        elif ": " in line:
            k, v = line.split(": ", 1)
            kv[k] = v
    return kv, peeks, hash_line


class SmbMovie(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.movie_run = None
        cls.recorded_path = os.path.join(cls.tmp.name, "smb.rnm")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def need_games(self):
        rom, fm2 = _game_files()
        if not rom or not os.path.exists(rom):
            self.skipTest(f"missing {ROM_NAME} in RATNES_GAMES")
        if not fm2 or not os.path.exists(fm2):
            self.skipTest(f"missing {FM2_NAME} in RATNES_GAMES")
        return rom, fm2

    def _ensure_movie_run(self, rom, fm2):
        if self.__class__.movie_run is None:
            done = ratnes(
                "run", rom,
                "--movie", fm2,
                "--hash",
                "--record", self.__class__.recorded_path,
                "--time",
                timeout=600,
            )
            self.assertEqual(done.returncode, 0, done.stderr.decode(errors="replace"))
            self.__class__.movie_run = done
        return self.__class__.movie_run

    def test_movie_info_and_rom_checksum(self):
        rom, fm2 = self.need_games()
        done = ratnes("movie", "info", fm2)
        self.assertEqual(done.returncode, 0, done.stderr)
        kv, _, _ = _parse_kv_and_peeks(done.stdout)
        self.assertEqual(int(kv["frames"]), EXPECTED_FRAMES)
        self.assertEqual(kv["rom-md5"], _prg_chr_md5(rom))

    def test_reaches_ending(self):
        rom, fm2 = self.need_games()
        done = ratnes(
            "run", rom,
            "--movie", fm2,
            "--frames", 18400,
            "--peek", "0770,075F,075C",
            "--time",
            timeout=600,
        )
        self.assertEqual(done.returncode, 0, done.stderr.decode(errors="replace"))
        kv, peeks, _ = _parse_kv_and_peeks(done.stdout)
        self.assertEqual(int(kv["frames"]), 18400)
        self.assertEqual(peeks.get("0770"), "02")
        self.assertEqual(peeks.get("075F"), "07")
        self.assertEqual(peeks.get("075C"), "03")

    def test_movie_alone_stops_at_17867_frames_and_time(self):
        rom, fm2 = self.need_games()
        done = self._ensure_movie_run(rom, fm2)
        kv, _, _ = _parse_kv_and_peeks(done.stdout)
        self.assertEqual(int(kv["frames"]), EXPECTED_FRAMES)
        self.assertEqual(kv["time"], EXPECTED_TIME)

    def test_record_and_replay_round_trip(self):
        rom, fm2 = self.need_games()
        first = self._ensure_movie_run(rom, fm2)
        _, _, h1 = _parse_kv_and_peeks(first.stdout)
        self.assertIsNotNone(h1)
        self.assertRegex(h1, r"^hash frame=17867 cycles=\d+ sha256=[0-9a-f]{64}$")

        replay = ratnes(
            "run", rom,
            "--movie", self.__class__.recorded_path,
            "--hash",
            timeout=600,
        )
        self.assertEqual(replay.returncode, 0, replay.stderr.decode(errors="replace"))
        _, _, h2 = _parse_kv_and_peeks(replay.stdout)
        self.assertEqual(h1, h2)


if __name__ == "__main__":
    unittest.main()
