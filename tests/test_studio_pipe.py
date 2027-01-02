"""Host-facing live controls agree with scripted replay on synthetic cartridges."""
from pathlib import Path
import re
import tempfile
import unittest

from harness import ratnes
import test_devices as devices
import test_four_pads as four
from test_pipe import PipeSession, pad_color_rom


class StudioPipe(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.cart = Path(directory.name) / "test game.nes"
        self.cart.write_bytes(pad_color_rom())

    def start(self, *options):
        pipe = PipeSession(str(self.cart), list(map(str, options)))
        self.addCleanup(pipe.close)
        return pipe

    def advance(self, p, message):
        p.send(message)
        return p._read_frame()

    def test_bookmark_restores_movie_picture_and_sound(self):
        movie = self.cart.with_suffix(".rnm")
        writer = self.start("--record", movie)
        for key in range(24):
            writer.step(key)
        self.assertTrue(writer.cmd("mark 0").startswith("err "))
        self.assertEqual(writer.quit(), "ok bye")
        p = self.start("--movie", movie)
        self.assertTrue(p.cmd("resume 0").startswith("err "))
        self.assertTrue(p.cmd("mark 128").startswith("err "))
        for _ in range(9):
            saved = p.step_movie()
        self.assertEqual(p.cmd("mark 127"), "ok marked")
        trace = [p.step_movie() for _ in range(15)]
        restored = self.advance(p, "resume 127")
        self.assertEqual(saved[:3], restored[:3])
        self.assertFalse(restored[3])
        self.assertEqual(p.cmd("movie"), "ok movie 9 24")
        self.assertEqual([p.step_movie() for _ in range(15)], trace)

    def test_invalid_inputs_leave_state_and_device_unchanged(self):
        p = self.start()
        state = p.binary("snapshot 0")
        for wrong in ["ff", "00 00 02 pads none", "00 00 04 pads none", "00 zz 00 pads none",
                      "00 00 00 four-score 001", "00 00 00 keyboard bogus", "00 00 00 vaus1 512",
                      "01 02 00 zapper2 256/3", "00 01 00 power-pad1 77", "00 00 00 hello none"]:
            self.assertTrue(p.cmd("input " + wrong).startswith("err "), wrong)
            self.assertEqual(p.binary("snapshot 1"), state)
        self.assertEqual(self.advance(p, "input 93 17 00 pads none"), self.start().step(0x93, 0x17))
        self.assertEqual(p.binary("sram"), b"")
        self.advance(p, "input 00 00 00 zapper2 32/41+")
        for disabled in ["mark 0", "save wrong", "load wrong", "step 00 00", "input 00 00 00 vaus1 12"]:
            self.assertTrue(p.cmd(disabled).startswith("err "))

    @staticmethod
    def peek(p, address, count):
        return bytes.fromhex(p.cmd(f"peek {address:04X} {count}").split()[-1])

    def test_four_players_live_movie_and_script(self):
        self.cart.write_bytes(four.program())
        movie = self.cart.with_suffix(".fm2")
        movie.write_bytes(four.FourPads().fm2())
        p = self.start("--movie", movie, "--movie-ports")
        live = self.start()
        for _ in range(6):
            self.assertEqual(p.step_movie(), self.advance(live, "input 81 42 00 four-score 2418"))
        for base, first, third in [(0x300, 0x81, 0x24), (0x320, 0x42, 0x18)]:
            self.assertEqual(self.peek(live, base, 26), self.peek(p, base, 26))
            self.assertEqual([x & 1 for x in self.peek(live, base, 16)], four.reads(first) + four.reads(third))

    def test_live_changes_follow_cli_schedules(self):
        poll = devices.latch() + devices.read(devices.P1, 12) + devices.read(devices.P2, 20)
        self.cart.write_bytes(devices.rom(poll))
        peek = ",".join(f"{i:04X}" for i in range(0x300, 0x320))
        for mode, flag, port, a, b in (
                ("zapper2", "--zapper", "2:", "away", "123/45+"),
                ("vaus2", "--vaus", "2:", "44", "311+"),
                ("power-pad2", "--device", "power-pad2:", "1+2", "3+5"),
                ("snes1", "--device", "snes1:", "B+Y", "A+R"),
                ("family-trainer", "--device", "family-trainer:", "2+8", "9+10"),
                ("hyper-shot", "--device", "hyper-shot:", "RUN1", "JUMP1+RUN2"),
                ("keyboard", "--keyboard", "", "F1+A", "SPACE")):
            with self.subTest(mode=mode):
                p = self.start()
                for value in (a, a, b, b):
                    self.advance(p, "input 00 00 00 " + mode + " " + value)
                ref = ratnes("run", self.cart, "--frames", 4, flag, port + a + ",2=" + b, "--peek", peek)
                self.assertEqual(ref.returncode, 0, ref.stderr)
                want = bytes(int(v, 16) for v in re.findall(rb"peek [0-9A-F]{4}=([0-9A-F]{2})", ref.stdout))
                self.assertEqual(len(want), 32)
                self.assertEqual(self.peek(p, 0x300, 32), want)
