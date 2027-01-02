"""A CPU stopped by JAM still samples its lines while the console clocks.

https://www.nesdev.org/wiki/CPU_unofficial_opcodes
https://www.nesdev.org/wiki/DMA#DMC_DMA
https://www.nesdev.org/wiki/MMC5#Scanline_Detection_and_Scanline_IRQ
"""
from pathlib import Path
import tempfile
import unittest

from harness import ines, ratnes
from test_reset import sections


def halted_rom(opcode, mapper, busy):
    # Last 8 KiB fixed at $E000. Count starts in $10 so the reset is
    # observable. Give the last byte of ROM a different value from $FFFE.
    code = [0x78, 0xE6, 0x10]
    if busy:
        for addr, value in ((0x2000, 0x90), (0x2001, 0x1E), (0x4010, 0x4F),
                            (0x4012, 0x01), (0x4013, 0x03), (0x4015, 0x10)):
            code.extend([0xA9, value, 0x8D, addr & 255, addr >> 8])
    code.append(opcode)
    bank = bytearray([0xEA] * 8192)
    bank[:len(code)] = bytes(code)
    # A write enabling NMI during blank may immediately trigger it. Keep
    # that interrupt out of the reset counter.
    bank[0x100] = 0x40  # RTI
    bank[-6:] = bytes([0, 0xE1, 0, 0xE0, 0x36, 0xD5])
    return ines(bank * 4, bytes(8192), mapper=mapper)


class Halted(unittest.TestCase):
    def compare(self, opcode, mapper=0, region="ntsc", busy=False):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            rom = folder / "halt.nes"
            rom.write_bytes(halted_rom(opcode, mapper, busy))
            args = ["run", rom, "--time", "--region", region, "--ppu-warmup", "off"]
            frames = 3
            if busy:
                frames = 9
                movie = folder / "reset.fm2"
                lines = ["version 3", "emuVersion 22020", "rerecordCount 0",
                         f"palFlag {int(region != 'ntsc')}", "romFilename halt",
                         "romChecksum base64:AAAAAAAAAAAAAAAAAAAAAA==",
                         "guid 00000000-0000-0000-0000-000000000000",
                         "fourscore 0", "port0 1", "port1 1", "port2 0"]
                lines.extend(f"|{int(i == 4)}|........|........||" for i in range(frames + 1))
                movie.write_text("\n".join(lines) + "\n", encoding="ascii")
                args.extend(["--movie", movie, "--force"])
            state = folder / "end.state"
            sound = folder / "sound.wav"
            draw = ["--hash-every", 1, "--wav", sound] if busy else []
            runs = []
            for extra in (["--coverage", folder / "coverage", *draw], draw, []):
                run = ratnes(*args, "--frames", frames, "--save-state", state, *extra)
                self.assertEqual(run.returncode, 0, run.stderr)
                runs.append((state.read_bytes(), run.stdout.splitlines(),
                             sound.read_bytes() if "--wav" in extra else None))
            self.assertEqual(runs[0], runs[1])
            saved, output, _ = runs[0]
            self.assertEqual((saved, [s for s in output if b"sha256=" not in s], None), runs[2])
            parts = sections(state)
            self.assertEqual(parts["CPU"][9:11], bytes([3, opcode]))
            self.assertEqual(parts["CPU"][13], 5)
            self.assertEqual(parts["CONS"][41 + 0x10], 2 if busy else 1)
            if not busy:
                self.assertEqual(parts["CONS"][41 + 2048:41 + 2050], b"\xD5\xD5")

    def test_all_jams_and_final_bus(self):
        for opcode in (2, 0x12, 0x22, 0x32, 0x42, 0x52, 0x62, 0x72, 0x92, 0xB2, 0xD2, 0xF2):
            with self.subTest(opcode=opcode):
                self.compare(opcode)

    def test_dma_interrupts_reset_and_watched_vectors(self):
        for mapper in (0, 4, 5):
            for region in ("ntsc", "pal", "dendy"):
                with self.subTest(mapper=mapper, region=region):
                    self.compare(0x42, mapper, region, busy=True)
