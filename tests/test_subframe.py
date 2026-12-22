"""Tests for SubNESHawk converter (`tools/compare/subframe/bk2.py`) and
subframe `ratnes pipe` commands (`step_cycles`, `step_subframe`, `ppu`).
"""
import io
import json
import os
import sys
import tempfile
import unittest
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from harness import ines
from test_pipe import PipeSession, make_rom, wait_vbl
from tools.compare.subframe import bk2


def midframe_reset_rom():
    """Synthetic ROM to verify mid-frame reset preserves RAM and restarts at reset vector.

    At reset ($8000):
      INC $00          ; boot/reset count (1 on power-on, 2 after first reset)
      LDA $00
      CMP #$01
      BNE after_reset
      LDA #$5A
      STA $10          ; sentinel written only on first boot
      JMP spin
    after_reset:
      LDA $01          ; snapshot pre-reset loop counter
      STA $02
    spin:
      INC $01
      JMP spin
    """
    code = bytearray()
    code.extend((0x78, 0xD8))              # SEI; CLD
    code.extend((0xE6, 0x00))              # INC $00
    code.extend((0xA5, 0x00))              # LDA $00
    code.extend((0xC9, 0x01))              # CMP #$01
    code.extend((0xD0, 0x07))              # BNE after_reset (+7 bytes)
    code.extend((0xA9, 0x5A))              # LDA #$5A
    code.extend((0x85, 0x10))              # STA $10
    spin_jmp_pos = len(code)
    code.extend((0x4C, 0x00, 0x00))        # JMP spin (patched below)
    # after_reset:
    code.extend((0xA5, 0x01))              # LDA $01
    code.extend((0x85, 0x02))              # STA $02
    # spin:
    spin_addr = 0x8000 + len(code)
    code[spin_jmp_pos + 1] = spin_addr & 0xFF
    code[spin_jmp_pos + 2] = (spin_addr >> 8) & 0xFF
    code.extend((0xE6, 0x01))              # INC $01
    code.extend((0x4C, spin_addr & 0xFF, (spin_addr >> 8) & 0xFF))  # JMP spin
    return make_rom(code)


def multi_strobe_rom():
    """Synthetic ROM that reads controller 1 four times in a single frame
    into $0020..$0023 (LSB-first: A=bit0 .. Right=bit7) and then spins."""
    code = bytearray()
    code.extend((0x78, 0xD8))              # SEI; CLD
    code.extend((0x2C, 0x02, 0x20))        # BIT $2002
    wait_vbl(code)

    # Read 4 distinct controller bytes into $20, $21, $22, $23 inside one frame.
    code.extend((0xA0, 0x00))              # LDY #$00
    outer = 0x8000 + len(code)
    code.extend((0xA9, 0x01, 0x8D, 0x16, 0x40))  # LDA #$01; STA $4016
    code.extend((0xA9, 0x00, 0x8D, 0x16, 0x40))  # LDA #$00; STA $4016
    code.extend((0x85, 0x10))                    # STA $10 (0)
    code.extend((0xA2, 0x08))                    # LDX #$08
    bit_loop = 0x8000 + len(code)
    code.extend((0xAD, 0x16, 0x40))              # LDA $4016
    code.extend((0x4A,))                         # LSR A
    code.extend((0x66, 0x10))                    # ROR $10
    code.extend((0xCA,))                         # DEX
    rel = bit_loop - (0x8000 + len(code) + 2)
    code.extend((0xD0, rel & 0xFF))              # BNE bit_loop
    code.extend((0xA5, 0x10))                    # LDA $10
    code.extend((0x99, 0x20, 0x00))              # STA $0020, Y
    code.extend((0xC8,))                         # INY
    code.extend((0xC0, 0x04))                    # CPY #$04
    rel2 = outer - (0x8000 + len(code) + 2)
    code.extend((0xD0, rel2 & 0xFF))             # BNE outer

    spin = 0x8000 + len(code)
    code.extend((0x4C, spin & 0xFF, (spin >> 8) & 0xFF))
    return make_rom(code)


class SubframeConverterTests(unittest.TestCase):
    def test_parse_synthetic_1p_and_2p_logs(self):
        log_1p = [
            "[Input]",
            "LogKey:#Reset Cycle|Power|Reset|#P1 Up|P1 Down|P1 Left|P1 Right|P1 Start|P1 Select|P1 B|P1 A|",
            "|    0,..|........|",
            "|    0,..|....S..A|",
            "| 1234,.r|..LR....|",
            "|    0,P.|UD...sB.|",
            "[/Input]",
        ]
        p1, p2, recs = bk2.parse_bk2_text_log(log_1p)
        self.assertEqual(len(p1), 8)
        self.assertEqual(len(p2), 0)
        self.assertEqual(len(recs), 4)
        self.assertEqual(recs[0], bk2.SubframeRecord(0, False, False, 0x00, 0x00))
        self.assertEqual(recs[1], bk2.SubframeRecord(0, False, False, 0x09, 0x00))
        self.assertEqual(recs[2], bk2.SubframeRecord(1234, False, True, 0xC0, 0x00))
        self.assertEqual(recs[3], bk2.SubframeRecord(0, True, False, 0x36, 0x00))

        cmds = bk2.records_to_pipe_commands(recs[:3])
        self.assertEqual(
            cmds,
            [
                "step_subframe 00000900",
                "step_cycles 411 c0 00",
                "step_cycles 1 c0 00 reset",
            ],
        )

        log_2p = [
            "[Input]",
            "LogKey:#Reset Cycle|Power|Reset|#P1 Up|P1 Down|P1 Left|P1 Right|P1 Start|P1 Select|P1 B|P1 A|#P2 Up|P2 Down|P2 Left|P2 Right|P2 Start|P2 Select|P2 B|P2 A|",
            "|    0,..|U......A|.D....B.|",
            "[/Input]",
        ]
        _, p2_m, recs2 = bk2.parse_bk2_text_log(log_2p)
        self.assertEqual(len(p2_m), 8)
        self.assertEqual(recs2[0].pad0, 0x11)
        self.assertEqual(recs2[0].pad1, 0x22)

    def test_convert_bk2_zip_to_rnsf_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            bk2_path = os.path.join(tmp, "sample.bk2")
            rnsf_path = os.path.join(tmp, "sample.rnsf.gz")
            with zipfile.ZipFile(bk2_path, "w") as z:
                z.writestr("Header.txt", "Core SubNESHawk\nvblankCount 3\nCycleCount 1000\n")
                z.writestr(
                    "SyncSettings.json",
                    json.dumps({"o": {"InitialWRamStatePattern": None}}),
                )
                z.writestr(
                    "Input Log.txt",
                    "\n".join(
                        [
                            "[Input]",
                            "LogKey:#Reset Cycle|Power|Reset|#P1 Up|P1 Down|P1 Left|P1 Right|P1 Start|P1 Select|P1 B|P1 A|",
                            "|    0,..|........|",
                            "|    0,..|....S..A|",
                            "|    0,..|..LR....|",
                            "[/Input]",
                            "",
                        ]
                    ),
                )
            info = bk2.convert_bk2_to_rnsf(bk2_path, rnsf_path)
            self.assertEqual(info["records"], 3)
            self.assertEqual(info["vblank_count"], 3)
            self.assertFalse(info["has_events"])
            self.assertEqual(info["initial_ram_mode"], "stripes")

            flags, vbl, init_ram, has_ev, payload = bk2.read_rnsf(rnsf_path)
            self.assertEqual(vbl, 3)
            self.assertIsNone(init_ram)
            self.assertFalse(has_ev)
            self.assertTrue(bool(flags & bk2.RNSF_FLAG_RAM_STRIPES))
            self.assertEqual(payload, bytes([0x00, 0x00, 0x09, 0x00, 0xC0, 0x00]))


class SubframePipeTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def rom(self, image, name="test.nes"):
        path = os.path.join(self.dir.name, name)
        with open(path, "wb") as f:
            f.write(image)
        return path

    def open_pipe(self, rom_path, extra_args=()):
        s = PipeSession(rom_path, extra_args)
        self.addCleanup(s.close)
        return s

    def test_midframe_reset_preserves_ram_and_restarts_at_reset_vector(self):
        # A front loader's reset also takes the PPU back to the top of the picture.
        # https://www.nesdev.org/wiki/PPU_power_up_state
        for wiring in ("front-loader", "ignored"):
            with self.subTest(wiring=wiring):
                self.check_midframe_reset(wiring)

    def check_midframe_reset(self, wiring):
        rom_path = self.rom(midframe_reset_rom(), "midreset.nes")
        s = self.open_pipe(rom_path, ("--reset-wiring", wiring))

        self.assertEqual(s.cmd("ppu"), "ok ppu 0 6 0 0 0000")

        # Run 5000 CPU cycles into frame 0 (well before first VBlank at ~27,384 cycles).
        r1 = s.cmd("step_cycles 5000 00 00").split(" ")
        self.assertEqual(r1[:4], ["ok", "cycles", "5000", "0"])
        self.assertEqual(int(r1[4]), 5000)
        sl_before = int(r1[5])
        self.assertGreater(sl_before, 0)
        self.assertLess(sl_before, 241)

        # Verify boot count is 1, sentinel $10 == $5A, spin counter $01 > 0, snapshot $02 == 0.
        ram_before = bytes.fromhex(s.cmd("peek 0000 17").split(" ")[3])
        self.assertEqual(ram_before[0x00], 0x01)
        self.assertEqual(ram_before[0x10], 0x5A)
        self.assertGreater(ram_before[0x01], 0x00)
        self.assertEqual(ram_before[0x02], 0x00)
        spin_before = ram_before[0x01]

        # Assert Reset line mid-frame for 2 CPU cycles, then release for 200 cycles.
        r_rst = s.cmd("step_cycles 2 00 00 reset").split(" ")
        self.assertEqual(r_rst[:4], ["ok", "cycles", "2", "0"])
        self.assertEqual(int(r_rst[4]), 5002)

        r_after = s.cmd("step_cycles 200 00 00").split(" ")
        self.assertEqual(r_after[:4], ["ok", "cycles", "200", "0"])
        self.assertEqual(int(r_after[4]), 5202)
        if wiring == "ignored":
            self.assertGreater(int(r_after[5]), sl_before)
        else:
            self.assertEqual(int(r_after[5]), 201 * 3 // 341)

        # After mid-frame reset: boot count $00 == 2, sentinel $10 still $5A,
        # and $02 captured $01's pre-reset value (proving RAM survived reset
        # and execution restarted at the reset vector $8000).
        ram_after = bytes.fromhex(s.cmd("peek 0000 17").split(" ")[3])
        self.assertEqual(ram_after[0x00], 0x02)
        self.assertEqual(ram_after[0x10], 0x5A)
        self.assertEqual(ram_after[0x02], spin_before)
        self.assertEqual(s.quit(), "ok bye")

    def test_step_subframe_delivers_multiple_inputs_in_one_frame(self):
        rom_path = self.rom(multi_strobe_rom(), "multistrobe.nes")
        s = self.open_pipe(rom_path)

        # Record 0 finishes frame 0 (first VBlank); records 1..4 feed the 4 strobes
        # inside frame 1; record 5 finishes frame 1 (second VBlank).
        r0 = s.cmd("step_subframe 0000a5003c00c00030000000").split(" ")
        self.assertEqual(r0[:4], ["ok", "subframe", "1", "1"])  # frame 0 vblank
        self.assertEqual(int(r0[5]), 1)

        # Now feed the 4 subframe inputs + trailing record for VBlank of frame 1.
        r1 = s.cmd("step_subframe a5003c00c00030000000").split(" ")
        self.assertEqual(r1[:4], ["ok", "subframe", "5", "1"])  # 4 strobes + 1 vblank
        self.assertEqual(int(r1[5]), 2)

        # All four distinct bytes (including L+R=0xC0 and U+D=0x30) were read in frame 1.
        got = s.cmd("peek 0020 4")
        self.assertEqual(got, "ok peek 0020 A53CC030")
        self.assertEqual(s.quit(), "ok bye")

    def test_patch_ratnes_savestate_ram(self):
        rom_path = self.rom(midframe_reset_rom(), "patchram.nes")
        state_path = os.path.join(self.dir.name, "init.state")
        s = self.open_pipe(rom_path)
        self.assertTrue(s.cmd(f"save {state_path}").startswith("ok saved "))
        with open(state_path, "rb") as f:
            raw = f.read()
        ram = bytearray(2048)
        ram[0x07FD] = 0x16
        ram[0x07FF] = 0xA5
        patched = bk2.patch_ratnes_savestate_ram(raw, bytes(ram))
        with open(state_path, "wb") as f:
            f.write(patched)
        self.assertTrue(s.cmd(f"load {state_path}").startswith("ok loaded 0 0"))
        self.assertEqual(s.cmd("peek 07fd 3"), "ok peek 07FD 1600A5")
        self.assertEqual(s.quit(), "ok bye")


if __name__ == "__main__":
    unittest.main()
