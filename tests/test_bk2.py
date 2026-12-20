"""Tests for BizHawk `.bk2` -> native `.rnm` converter (`tools/movie/bk2_to_rnm.py`)
and end-to-end replay through `ratnes` using synthetic ROMs and movies.
"""
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile

from harness import ines, ratnes

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL_PATH = os.path.join(ROOT, "tools", "movie", "bk2_to_rnm.py")
TOOL_DIR = os.path.dirname(TOOL_PATH)
if TOOL_DIR not in sys.path:
    sys.path.insert(0, TOOL_DIR)

import bk2_to_rnm  # noqa: E402

TWO_PAD_LOGKEY = (
    "LogKey:#Reset|Power|"
    "#P1 Up|P1 Down|P1 Left|P1 Right|P1 Start|P1 Select|P1 B|P1 A|"
    "#P2 Up|P2 Down|P2 Left|P2 Right|P2 Start|P2 Select|P2 B|P2 A|"
)
ONE_PAD_LOGKEY = (
    "LogKey:#Reset|Power|"
    "#P1 Up|P1 Down|P1 Left|P1 Right|P1 Start|P1 Select|P1 B|P1 A|"
)


def make_bk2_bytes(
    *,
    headers=None,
    logkey=TWO_PAD_LOGKEY,
    frames=None,
    sync_settings=None,
    extra_files=None,
    include_input_log=True,
    input_log_override=None,
):
    buf = io.BytesIO()
    hdr = {
        "MovieVersion": "BizHawk v2.9.1",
        "Platform": "NES",
        "Core": "NesHawk",
        "GameName": "Synthetic Test (USA)",
        "Author": "tester",
    }
    if headers:
        hdr.update(headers)
    if frames is None:
        frames = [
            "|..|........|........|",
            "|..|...R...A|..L...B.|",
        ]
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "Header.txt",
            "\n".join(f"{k} {v}" for k, v in hdr.items()) + "\n",
        )
        if include_input_log:
            if input_log_override is not None:
                log_text = input_log_override
            else:
                lines = ["[Input]"]
                if logkey is not None:
                    lines.append(logkey)
                lines.extend(frames)
                lines.append("[/Input]")
                log_text = "\n".join(lines) + "\n"
            zf.writestr("Input Log.txt", log_text)
        if sync_settings is not None:
            if isinstance(sync_settings, (bytes, bytearray)):
                zf.writestr("SyncSettings.json", sync_settings)
            elif isinstance(sync_settings, str):
                zf.writestr("SyncSettings.json", sync_settings)
            else:
                zf.writestr("SyncSettings.json", json.dumps(sync_settings))
        if extra_files:
            for name, content in extra_files.items():
                zf.writestr(name, content)
    return buf.getvalue()


def build_two_pad_probe_rom(pal=False):
    """NROM ROM that polls both $4016 and $4017 each NMI and preserves RAM across reset.

    RAM map:
      $00: number of NMIs run since power-on (wraps mod 256)
      $01: last pad 1 byte read in RLDUTSBA bit order (bit 7=Right, bit 0=A)
      $02: last pad 2 byte read in RLDUTSBA bit order
      $03: bitwise OR of all pad 1 bytes seen
      $04: bitwise OR of all pad 2 bytes seen
      $05: number of times reset vector ran (incremented without clearing)
    """
    prg = bytearray([0xEA] * 16384)

    reset = bytearray([
        0x78,             # SEI
        0xD8,             # CLD
        0xA2, 0xFF,       # LDX #$FF
        0x9A,             # TXS
        0xE6, 0x05,       # INC $05 (reset count; cleared only on power-on)
        # Warm up past PPU power-on ignore window.
        0xA0, 0x40,       # LDY #$40
        0xA2, 0x00,       # inner: LDX #$00
        0xCA,             # loop_x: DEX
        0xD0, 0xFD,       # BNE loop_x
        0x88,             # DEY
        0xD0, 0xF8,       # BNE inner
        0xAD, 0x02, 0x20, # LDA $2002
        0xA9, 0x80,       # LDA #$80
        0x8D, 0x00, 0x20, # STA $2000
    ])
    spin_addr = 0xC000 + len(reset)
    reset.extend([0x4C, spin_addr & 0xFF, (spin_addr >> 8) & 0xFF])
    prg[0x0000:len(reset)] = reset

    nmi = bytes([
        0x48, 0x8A, 0x48,             # PHA; TXA; PHA
        0xE6, 0x00,                   # INC $00
        # Strobe both controllers.
        0xA9, 0x01, 0x8D, 0x16, 0x40, # LDA #$01; STA $4016
        0xA9, 0x00, 0x8D, 0x16, 0x40, # LDA #$00; STA $4016
        # Read 8 bits from $4016 into $01 and $4017 into $02.
        0xA2, 0x08,                   # LDX #$08
        0xAD, 0x16, 0x40,             # loop: LDA $4016
        0x4A,                         # LSR A
        0x66, 0x01,                   # ROR $01
        0xAD, 0x17, 0x40,             # LDA $4017
        0x4A,                         # LSR A
        0x66, 0x02,                   # ROR $02
        0xCA,                         # DEX
        0xD0, 0xF1,                   # BNE loop
        # Accumulate OR masks in $03 / $04.
        0xA5, 0x01, 0x05, 0x03, 0x85, 0x03,
        0xA5, 0x02, 0x05, 0x04, 0x85, 0x04,
        0x68, 0xAA, 0x68, 0x40,       # PLA; TAX; PLA; RTI
    ])
    prg[0x0100:0x0100 + len(nmi)] = nmi
    prg[0x3FFA:0x4000] = bytes([0x00, 0xC1, 0x00, 0xC0, 0x00, 0xC0])

    img = bytearray(ines(prg))
    if pal:
        img[9] = 0x01
    return bytes(img)


def parse_peek(stdout_bytes):
    out = {}
    for line in stdout_bytes.decode("utf-8").splitlines():
        if line.startswith("peek "):
            k, v = line[5:].split("=", 1)
            out[int(k, 16)] = int(v, 16)
    return out


class Bk2ConverterTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def _save(self, name, data):
        path = os.path.join(self.dir.name, name)
        mode = "wb" if isinstance(data, (bytes, bytearray)) else "w"
        with open(path, mode) as f:
            f.write(data)
        return path

    def _run_cli(self, *args):
        return subprocess.run(
            [sys.executable, TOOL_PATH, *map(str, args)],
            capture_output=True,
            text=True,
            timeout=30,
        )

    def test_two_pads_reset_power_and_metadata(self):
        rom_bytes = build_two_pad_probe_rom(pal=False)
        bk2_data = make_bk2_bytes(
            headers={
                "rerecordCount": "42",
                "guid": "11111111-2222-3333-4444-555555555555",
                "SHA1": "0123456789abcdef0123456789abcdef01234567",
            },
            frames=[
                "|..|........|........|",
                "|..|...R...A|..L...B.|",
                "|r.|U...S...|.D...s..|",
                "|.P|........|........|",
                "|rP|UDLRTSBA|........|",
            ],
        )
        rnm_text = bk2_to_rnm.convert_bk2_bytes(bk2_data, rom_bytes=rom_bytes)
        lines = rnm_text.splitlines()
        self.assertEqual(lines[0], "rnm 1")
        self.assertIn(f"rom-sha256 {hashlib.sha256(rom_bytes).hexdigest()}", lines)
        self.assertIn("region ntsc", lines)
        self.assertIn("power-on.ram fill:00", lines)
        self.assertIn("power-on.alignment 0", lines)
        self.assertIn("port0 gamepad", lines)
        self.assertIn("port1 gamepad", lines)
        self.assertIn("port2 none", lines)
        self.assertIn("rerecord-count 42", lines)
        self.assertIn("guid 11111111-2222-3333-4444-555555555555", lines)
        # BizHawk image hashes are kept as comments, never rom-md5.
        self.assertIn("comment bk2 SHA1 0123456789abcdef0123456789abcdef01234567", lines)
        self.assertFalse(any(l.startswith("rom-md5 ") for l in lines))
        frame_lines = [l for l in lines if l.startswith("f ")]
        self.assertEqual(
            frame_lines,
            [
                "f . ........ ........",
                "f . R......A .L....B.",
                "f r ...UT... ..D..S..",
                "f p ........ ........",
                "f rp RLDUTSBA ........",
            ],
        )

    def test_one_pad_and_arbitrary_logkey_order(self):
        # Reverse button order and put Power before Reset in separate groups.
        logkey = "LogKey:#Power|#Reset|#P1 A|P1 B|P1 Select|P1 Start|P1 Right|P1 Left|P1 Down|P1 Up|"
        bk2_data = make_bk2_bytes(
            logkey=logkey,
            frames=[
                "|.|.|........|",
                "|P|r|A...R...|",
            ],
        )
        rnm_text = bk2_to_rnm.convert_bk2_bytes(bk2_data)
        lines = rnm_text.splitlines()
        self.assertIn("port0 gamepad", lines)
        self.assertIn("port1 none", lines)
        self.assertEqual(
            [l for l in lines if l.startswith("f ")],
            [
                "f . ........ -",
                "f rp R......A -",
            ],
        )

    def test_region_and_ram_resolution(self):
        # PAL from Header.txt.
        r_pal = bk2_to_rnm.convert_bk2_bytes(make_bk2_bytes(headers={"PAL": "1"}))
        self.assertIn("region pal\n", r_pal)

        # Dendy from SyncSettings.json (integer enum 3).
        r_dendy = bk2_to_rnm.convert_bk2_bytes(
            make_bk2_bytes(sync_settings={"RegionOverride": 3})
        )
        self.assertIn("region dendy\n", r_dendy)

        # PAL from SyncSettings.json wrapped under {"o": ...}.
        r_wrap = bk2_to_rnm.convert_bk2_bytes(
            make_bk2_bytes(sync_settings={"o": {"RegionOverride": "PAL"}})
        )
        self.assertIn("region pal\n", r_wrap)

        # Conflicting Header.txt (PAL) and SyncSettings.json (NTSC) refused unless overridden.
        conflict = make_bk2_bytes(
            headers={"PAL": "true"},
            sync_settings={"RegionOverride": "NTSC"},
        )
        with self.assertRaises(bk2_to_rnm.Bk2Error):
            bk2_to_rnm.convert_bk2_bytes(conflict)
        self.assertIn("region pal\n", bk2_to_rnm.convert_bk2_bytes(conflict, region="pal"))

        # InitialWRamStatePattern: uniform fill and stripes.
        r_fill = bk2_to_rnm.convert_bk2_bytes(
            make_bk2_bytes(sync_settings={"InitialWRamStatePattern": [0xAA] * 16})
        )
        self.assertIn("power-on.ram fill:aa\n", r_fill)

        r_stripes = bk2_to_rnm.convert_bk2_bytes(
            make_bk2_bytes(
                sync_settings={"InitialWRamStatePattern": [0, 0, 0, 0, 255, 255, 255, 255] * 2}
            )
        )
        self.assertIn("power-on.ram stripes\n", r_stripes)

        # CLI override for --ram and --alignment.
        r_ov = bk2_to_rnm.convert_bk2_bytes(
            make_bk2_bytes(), ram="stripes", alignment=7
        )
        self.assertIn("power-on.ram stripes\n", r_ov)
        self.assertIn("power-on.alignment 7\n", r_ov)

    def test_empty_logkey_inferred_from_sync_settings(self):
        # Matches BizHawk Bk2Controller.cs (falls back to default NesHawk
        # ControllerDefinition when LogKey is empty): Power, Reset, P1, P2.
        bk2_data = make_bk2_bytes(
            logkey="LogKey:",
            sync_settings={
                "o": {
                    "Controls": {
                        "Famicom": False,
                        "NesLeftPort": "ControllerNES",
                        "NesRightPort": "ControllerNES",
                        "FamicomExpPort": "UnpluggedFam",
                    }
                }
            },
            frames=[
                "|..|........|........|",
                "|P.|...R...A|..L...B.|",
                "|.r|U...S...|.....s..|",
            ],
        )
        rnm_text = bk2_to_rnm.convert_bk2_bytes(bk2_data)
        lines = rnm_text.splitlines()
        self.assertIn("port0 gamepad", lines)
        self.assertIn("port1 gamepad", lines)
        self.assertIn(
            "comment bk2 note empty LogKey; inferred default NesHawk layout", lines
        )
        self.assertEqual(
            [l for l in lines if l.startswith("f ")],
            [
                "f . ........ ........",
                "f p R......A .L....B.",
                "f r ...UT... .....S..",
            ],
        )

    def test_trailing_empty_pipe_segment_allowed(self):
        # Matches BizHawk Bk2Controller.SetFromMnemonic skipping extra trailing '|'.
        bk2_data = make_bk2_bytes(
            logkey="LogKey:#Power|Reset|#P1 Up|P1 Down|P1 Left|P1 Right|P1 Start|P1 Select|P1 B|P1 A|",
            frames=[
                "|..|........|",
                "|..|...R...A||",
                "|..|........|||",
            ],
        )
        rnm_text = bk2_to_rnm.convert_bk2_bytes(bk2_data)
        self.assertEqual(
            [l for l in rnm_text.splitlines() if l.startswith("f ")],
            [
                "f . ........ -",
                "f . R......A -",
                "f . ........ -",
            ],
        )

    def test_roundtrip_replay_pads_reset_and_power(self):
        rom_bytes = build_two_pad_probe_rom(pal=False)
        rom_path = self._save("probe.nes", rom_bytes)

        # Warmup takes ~3 frames on NTSC; hold P1=R+A and P2=L+B across frames 0..8
        # so NMIs definitely capture both pads.
        frames = ["|..|...R...A|..L...B.|"] * 9
        bk2_path = self._save("pads.bk2", make_bk2_bytes(frames=frames))
        rnm_path = os.path.join(self.dir.name, "pads.rnm")

        conv = self._run_cli(bk2_path, "-o", rnm_path, "--rom", rom_path)
        self.assertEqual(conv.returncode, 0, conv.stderr)

        info = ratnes("movie", "info", rnm_path)
        self.assertEqual(info.returncode, 0, info.stderr.decode(errors="replace"))
        self.assertIn(b"replayable: yes", info.stdout)

        # Replay WITHOUT --force to prove rom-sha256 matches.
        run = ratnes("run", rom_path, "--movie", rnm_path, "--peek", "0000,0003,0004,0005")
        self.assertEqual(run.returncode, 0, run.stderr.decode(errors="replace"))
        peek = parse_peek(run.stdout)
        self.assertGreaterEqual(peek[0x00], 1)
        self.assertEqual(peek[0x03], 0x81)  # P1 Right|A
        self.assertEqual(peek[0x04], 0x42)  # P2 Left|B
        self.assertEqual(peek[0x05], 1)     # reset vector ran once

        # Now add a soft reset (preserves RAM, increments $05 to 2).
        rst_frames = (
            ["|..|...R...A|..L...B.|"] * 6
            + ["|r.|........|........|"]
            + ["|..|........|........|"] * 5
        )
        rst_bk2 = self._save("rst.bk2", make_bk2_bytes(frames=rst_frames))
        rst_rnm = os.path.join(self.dir.name, "rst.rnm")
        self.assertEqual(self._run_cli(rst_bk2, "-o", rst_rnm, "--rom", rom_path).returncode, 0)
        run_rst = ratnes("run", rom_path, "--movie", rst_rnm, "--peek", "0003,0004,0005")
        self.assertEqual(run_rst.returncode, 0, run_rst.stderr.decode(errors="replace"))
        pr = parse_peek(run_rst.stdout)
        self.assertEqual(pr[0x03], 0x81)
        self.assertEqual(pr[0x04], 0x42)
        self.assertEqual(pr[0x05], 2)

        # Now add a power cycle (re-initializes RAM, resets $05 back to 1 and clears $03/$04).
        pwr_frames = (
            ["|..|...R...A|..L...B.|"] * 6
            + ["|.P|........|........|"]
            + ["|..|........|........|"] * 5
        )
        pwr_bk2 = self._save("pwr.bk2", make_bk2_bytes(frames=pwr_frames))
        pwr_rnm = os.path.join(self.dir.name, "pwr.rnm")
        self.assertEqual(self._run_cli(pwr_bk2, "-o", pwr_rnm, "--rom", rom_path).returncode, 0)
        run_pwr = ratnes("run", rom_path, "--movie", pwr_rnm, "--peek", "0003,0004,0005")
        self.assertEqual(run_pwr.returncode, 0, run_pwr.stderr.decode(errors="replace"))
        pp = parse_peek(run_pwr.stdout)
        self.assertEqual(pp[0x03], 0x00)
        self.assertEqual(pp[0x04], 0x00)
        self.assertEqual(pp[0x05], 1)

    def test_roundtrip_pal_region_header(self):
        rom_bytes = build_two_pad_probe_rom(pal=True)
        rom_path = self._save("pal.nes", rom_bytes)
        bk2_path = self._save(
            "pal.bk2",
            make_bk2_bytes(
                headers={"PAL": "1"},
                frames=["|..|...R....|........|"] * 6,
            ),
        )
        rnm_path = os.path.join(self.dir.name, "pal.rnm")
        conv = self._run_cli(bk2_path, "-o", rnm_path, "--rom", rom_path)
        self.assertEqual(conv.returncode, 0, conv.stderr)
        run = ratnes("run", rom_path, "--movie", rnm_path, "--time")
        self.assertEqual(run.returncode, 0, run.stderr.decode(errors="replace"))
        # 6 PAL frames (~120 ms) > 6 NTSC frames (~100 ms); verify PAL master clocks/frame.
        for line in run.stdout.decode().splitlines():
            if line.startswith("master: "):
                master = int(line.split(": ", 1)[1])
                self.assertGreater(master, 3_000_000)

    def test_refusals(self):
        cases = {
            "platform_snes": make_bk2_bytes(headers={"Platform": "SNES"}),
            "platform_fds": make_bk2_bytes(headers={"Platform": "FDS"}),
            "core_subneshawk": make_bk2_bytes(headers={"Core": "SubNESHawk"}),
            "core_snes9x": make_bk2_bytes(headers={"Core": "Snes9x"}),
            "starts_from_savestate": make_bk2_bytes(headers={"StartsFromSavestate": "true"}),
            "member_corestate": make_bk2_bytes(extra_files={"CoreState": b"\x00"}),
            "member_core_bin": make_bk2_bytes(extra_files={"Core.bin": b"\x00"}),
            "member_greenzone": make_bk2_bytes(extra_files={"Greenzone": b"\x00"}),
            "starts_from_saveram": make_bk2_bytes(headers={"StartsFromSaveRam": "true"}),
            "member_saveram": make_bk2_bytes(extra_files={"SaveRam": b"\x00"}),
            "fourscore_sync": make_bk2_bytes(sync_settings={"FourScore": True}),
            "nested_zapper_sync": make_bk2_bytes(sync_settings={"Controls": {"P1": "Zapper"}}),
            "bad_json_sync": make_bk2_bytes(sync_settings="{bad"),
            "bad_ram_pattern": make_bk2_bytes(sync_settings={"InitialWRamStatePattern": [1, 2, 3]}),
            "missing_input_log": make_bk2_bytes(include_input_log=False),
            "missing_logkey": make_bk2_bytes(logkey=None, frames=["|..|........|"]),
            "p3_column": make_bk2_bytes(
                logkey="LogKey:#Reset|Power|#P1 A|#P2 A|#P3 A|",
                frames=["|..|.|.|.|"],
            ),
            "zapper_column": make_bk2_bytes(
                logkey="LogKey:#Reset|Power|#P1 Zapper X|P1 Zapper Y|P1 Fire|",
                frames=["|..|  100,   50,1|"],
            ),
            "reset_cycle_column": make_bk2_bytes(
                logkey="LogKey:#Reset Cycle|Power|Reset|#P1 A|",
                frames=["|    0,..|.|"],
            ),
            "localized_power_column": make_bk2_bytes(
                logkey="LogKey:#电源|重设|#P1 A|",
                frames=["|..|.|"],
            ),
            "empty_logkey_no_syncsettings": make_bk2_bytes(
                logkey="LogKey:",
                frames=["|..|........|........|"],
            ),
            "empty_logkey_quicknes": make_bk2_bytes(
                headers={"Core": "QuickNES"},
                logkey="LogKey:",
                sync_settings={
                    "Controls": {
                        "Famicom": False,
                        "NesLeftPort": "ControllerNES",
                        "NesRightPort": "ControllerNES",
                        "FamicomExpPort": "UnpluggedFam",
                    }
                },
                frames=["|..|........|........|"],
            ),
            "extra_nonempty_group": make_bk2_bytes(
                logkey="LogKey:#Power|Reset|#P1 Up|P1 Down|P1 Left|P1 Right|P1 Start|P1 Select|P1 B|P1 A|",
                frames=["|..|........|.|"],
            ),
            "fds_column": make_bk2_bytes(
                logkey="LogKey:#Reset|Power|#FDS Eject|",
                frames=["|..|.|"],
            ),
            "snes_button": make_bk2_bytes(
                logkey="LogKey:#Reset|Power|#P1 X|P1 A|",
                frames=["|..|..|"],
            ),
            "duplicate_column": make_bk2_bytes(
                logkey="LogKey:#Reset|Power|#P1 A|P1 A|",
                frames=["|..|..|"],
            ),
            "analog_comma": make_bk2_bytes(frames=["|..|1,2,3,4|........|"]),
            "bad_group_count": make_bk2_bytes(frames=["|..|........|"]),
            "bad_group_len": make_bk2_bytes(frames=["|..|.......|........|"]),
            "missing_trailing_pipe": make_bk2_bytes(frames=["|..|........|........"]),
            "corrupt_zip": b"not a zip archive",
        }
        for name, data in cases.items():
            with self.subTest(case=name):
                path = self._save(f"{name}.bk2", data)
                res = self._run_cli(path)
                self.assertNotEqual(res.returncode, 0, f"expected refusal for {name}")
                self.assertIn("bk2_to_rnm:", res.stderr)


if __name__ == "__main__":
    unittest.main()
