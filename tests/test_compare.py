"""Unit tests for tools/compare (no Mesen or external ROMs required)."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from unittest import mock
import zipfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
COMPARE_DIR = os.path.join(ROOT, "tools", "compare")
if COMPARE_DIR not in sys.path:
    sys.path.insert(0, COMPARE_DIR)

import common  # noqa: E402
import diff as trace_diff  # noqa: E402
import mesen_trace  # noqa: E402
import ratnes_trace  # noqa: E402

SWEEP_DIR = os.path.join(COMPARE_DIR, "sweep")
if SWEEP_DIR not in sys.path:
    sys.path.insert(0, SWEEP_DIR)

import compare_multi  # noqa: E402
import published  # noqa: E402

from harness import RATNES, ines  # noqa: E402


def _make_counter_and_pad_rom():
    """Synthetic NROM ROM that waits past PPU warmup, enables NMI, increments
    $0001 each NMI, and reads controller 1 buttons into $0000."""
    prg = bytearray([0xEA] * 16384)
    # Wait two vblanks for warmup (PPU ignores writes to $2000 during frame 0).
    reset = bytes([
        0x78, 0xD8,                   # SEI; CLD
        0xA2, 0xFF, 0x9A,             # LDX #$FF; TXS
        0xA9, 0x00, 0x8D, 0x00, 0x20, # LDA #0; STA $2000
        0x8D, 0x01, 0x20,             # STA $2001
        0x85, 0x00, 0x85, 0x01,       # STA $00; STA $01
        0x2C, 0x02, 0x20, 0x10, 0xFB, # vbl1: BIT $2002; BPL vbl1
        0x2C, 0x02, 0x20, 0x10, 0xFB, # vbl2: BIT $2002; BPL vbl2
        0xA9, 0x80, 0x8D, 0x00, 0x20, # LDA #$80; STA $2000 (enable NMI)
        0x4C, 0x20, 0x80,             # loop: JMP $8020
    ])
    nmi = bytes([
        0xE6, 0x01,                   # INC $01
        0xA9, 0x01, 0x8D, 0x16, 0x40, # strobe on
        0xA9, 0x00, 0x8D, 0x16, 0x40, # strobe off
        0xA2, 0x08,                   # 8 buttons
        0xA9, 0x00, 0x85, 0x02,       # clear shift target
        0xAD, 0x16, 0x40,             # LDA $4016
        0x4A,                         # LSR A
        0x26, 0x02,                   # ROL $02 (first bit read -> bit 7)
        0xCA,                         # DEX
        0xD0, 0xF7,                   # BNE -9
        0xA5, 0x02, 0x85, 0x00,       # store controller byte in $00
        0x40,                         # RTI
    ])
    prg[0 : len(reset)] = reset
    prg[0x100 : 0x100 + len(nmi)] = nmi
    prg[0x3FFA:0x4000] = bytes([0x00, 0x81, 0x00, 0x80, 0x00, 0x81])
    return ines(prg)


def _make_trace(frames: list[bytes], emulator: str = "test") -> tuple[bytes, dict]:
    raw = bytearray()
    for fr in frames:
        assert len(fr) == common.RAM_SIZE
        raw.extend(fr)
    return bytes(raw), {"emulator": emulator}


def _ram_with(pairs: dict[int, int], fill: int = 0) -> bytes:
    buf = bytearray([fill] * common.RAM_SIZE)
    for addr, val in pairs.items():
        buf[addr] = val
    return bytes(buf)


class TestPadFormat(unittest.TestCase):
    def test_parse_and_roundtrip(self):
        text = (
            "# source: unit test\n"
            "# region: ntsc\n"
            "........\n"
            "R...T..A\n"
            ".LD..SB.|.......A\n"
            ".......A reset\n"
        )
        pad = common.parse_pad_text(text)
        self.assertEqual(pad.headers["source"], "unit test")
        self.assertEqual(pad.headers["region"], "ntsc")
        self.assertEqual(len(pad.frames), 4)
        self.assertEqual(pad.frames[0], common.PadFrame(0x00, 0x00, False))
        self.assertEqual(pad.frames[1], common.PadFrame(0x80 | 0x08 | 0x01, 0x00, False))
        self.assertEqual(pad.frames[2], common.PadFrame(0x40 | 0x20 | 0x04 | 0x02, 0x01, False))
        self.assertEqual(pad.frames[3], common.PadFrame(0x01, 0x00, True))

        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "t.pad")
            sha1 = common.write_pad_file(p, pad)
            pad2, sha2 = common.read_pad_file(p)
            self.assertEqual(sha1, sha2)
            self.assertEqual(pad.frames, pad2.frames)
            self.assertEqual(pad.headers, pad2.headers)

    def test_rejects_bad_pad_lines(self):
        with self.assertRaises(ValueError):
            common.parse_pad_text(".......\n")  # 7 chars
        with self.assertRaises(ValueError):
            common.parse_pad_text("X.......\n")  # invalid char
        with self.assertRaises(ValueError):
            common.parse_pad_text("........\n# late header: 1\n")

    def test_fm2_to_pad_drops_lead_frame(self):
        fm2 = (
            "version 3\n"
            "palFlag 0\n"
            "|0|........|........||\n"
            "|0|R......A|........||\n"
            "|1|....T...|........||\n"
        )
        pad = common.fm2_to_pad(fm2, source="test")
        self.assertEqual(len(pad.frames), 2)
        self.assertEqual(pad.frames[0], common.PadFrame(0x81, 0x00, False))
        self.assertEqual(pad.frames[1], common.PadFrame(0x08, 0x00, True))


class TestRomSpec(unittest.TestCase):
    def test_nes_and_zip_specs(self):
        rom = ines(b"\xEA")
        with tempfile.TemporaryDirectory() as tmp:
            nes_path = os.path.join(tmp, "demo.nes")
            with open(nes_path, "wb") as f:
                f.write(rom)
            zip_path = os.path.join(tmp, "demo.zip")
            with zipfile.ZipFile(zip_path, "w") as zf:
                zf.writestr("inner/demo.nes", rom)
            b1, n1, s1 = common.load_rom_spec(nes_path)
            b2, n2, s2 = common.load_rom_spec(zip_path)
            b3, n3, s3 = common.load_rom_spec(zip_path + ":inner/demo.nes")
            self.assertEqual((b1, s1), (b2, s2))
            self.assertEqual((b1, s1), (b3, s3))
            self.assertEqual(n1, "demo.nes")
            self.assertEqual(n2, "inner/demo.nes")
            self.assertEqual(n3, "inner/demo.nes")


class TestDiff(unittest.TestCase):
    def test_equal_traces(self):
        frames = [_ram_with({0: i & 0xFF}) for i in range(20)]
        ra, ma = _make_trace(frames, "ratnes")
        rb, mb = _make_trace(frames, "mesen")
        res = trace_diff.compare_two(ra, ma, "a", rb, mb, "b")
        self.assertEqual(res["verdict"], "identical")
        self.assertEqual(res["shift"], 0)
        self.assertEqual(res["frames_compared"], 20)
        self.assertIsNone(res["first_diff"])
        self.assertIsNone(res["first_lasting_diff"])

    def test_shifted_by_one(self):
        base = [_ram_with({0: i}) for i in range(30)]
        ra, ma = _make_trace(base, "ratnes")
        rb, mb = _make_trace([_ram_with({0: 0xAA})] + base, "mesen")
        res = trace_diff.compare_two(ra, ma, "a", rb, mb, "b")
        self.assertEqual(res["verdict"], "identical")
        self.assertEqual(res["shift"], 1)
        self.assertEqual(res["frames_compared"], 30)

        # Opposite direction.
        res2 = trace_diff.compare_two(rb, mb, "b", ra, ma, "a")
        self.assertEqual(res2["verdict"], "identical")
        self.assertEqual(res2["shift"], -1)
        self.assertEqual(res2["frames_compared"], 30)

    def test_one_frame_blip_is_not_lasting(self):
        frames_a = [_ram_with({1: i}) for i in range(20)]
        frames_b = list(frames_a)
        frames_b[7] = _ram_with({1: 7, 0x10: 0xFF})
        ra, ma = _make_trace(frames_a, "ratnes")
        rb, mb = _make_trace(frames_b, "mesen")
        res = trace_diff.compare_two(ra, ma, "a", rb, mb, "b")
        self.assertEqual(res["verdict"], "blip_only")
        self.assertEqual(res["first_diff"], 7)
        self.assertEqual(res["diffs_next_600"], 1)
        self.assertIsNone(res["first_lasting_diff"])

    def test_lasting_difference_skips_earlier_blip(self):
        frames_a = [_ram_with({1: i}) for i in range(30)]
        frames_b = list(frames_a)
        frames_b[3] = _ram_with({1: 3, 0x20: 0x01})  # 1-frame blip
        for i in range(12, 30):
            frames_b[i] = _ram_with({1: i, 0x42: 0x99})
        ra, ma = _make_trace(frames_a, "ratnes")
        rb, mb = _make_trace(frames_b, "mesen")
        res = trace_diff.compare_two(ra, ma, "a", rb, mb, "b")
        self.assertEqual(res["verdict"], "diverges")
        self.assertEqual(res["first_diff"], 3)
        self.assertEqual(res["first_lasting_diff"], 12)
        self.assertEqual(res["lasting_diff_byte_count"], 1)
        self.assertEqual(
            res["lasting_diff_addrs"],
            [{"addr": "0x0042", "a": "0x00", "b": "0x99"}],
        )

    def test_three_way_stands_alone(self):
        f_common = [_ram_with({0: i}) for i in range(15)]
        f_odd = list(f_common)
        f_odd[10] = _ram_with({0: 10, 5: 0xEE})
        ra, ma = _make_trace(f_common, "ratnes")
        rb, mb = _make_trace(f_common, "mesen")
        rc, mc = _make_trace(f_odd, "mame")
        res = trace_diff.compare_three([(ra, ma, "a"), (rb, mb, "b"), (rc, mc, "c")])
        self.assertEqual(res["first_split"], 10)
        self.assertEqual(res["stands_alone"], "mame")
        self.assertEqual(res["stands_alone_frame_counts"]["mame"], 1)


class TestRatnesTrace(unittest.TestCase):
    def test_trace_via_ratnes_pipe(self):
        if not os.path.exists(RATNES):
            self.skipTest(f"missing ratnes binary at {RATNES}")
        with tempfile.TemporaryDirectory() as tmp:
            rom_path = os.path.join(tmp, "counter.nes")
            with open(rom_path, "wb") as f:
                f.write(_make_counter_and_pad_rom())
            pad_path = os.path.join(tmp, "pad.pad")
            # Frame 4 holds Start (T=0x08) + A (A=0x01).
            frames = [common.PadFrame(0, 0) for _ in range(10)]
            frames[4] = common.PadFrame(0x09, 0)
            common.write_pad_file(pad_path, common.PadFile(headers={"frames": "10"}, frames=frames))

            out_prefix = os.path.join(tmp, "counter.ratnes")
            meta = ratnes_trace.run_trace(
                ratnes_bin=RATNES,
                rom_spec=rom_path,
                pad_path=pad_path,
                out_prefix=out_prefix,
            )
            gz_path, json_path = common.trace_paths(out_prefix)
            self.assertTrue(os.path.exists(gz_path))
            self.assertTrue(os.path.exists(json_path))
            with open(json_path, "r", encoding="utf-8") as f:
                doc = json.load(f)
            self.assertEqual(doc["format"], "ramtrace-1")
            self.assertEqual(doc["emulator"], "ratnes")
            self.assertEqual(doc["frames"], 10)
            self.assertEqual(doc["rom_sha1_file"], meta["rom_sha1_file"])

            raw, _ = common.read_ramtrace(out_prefix)
            self.assertEqual(len(raw), 10 * common.RAM_SIZE)
            # NMI counter at $0001 strictly increases once NMI is enabled after warmup.
            counts = [raw[i * common.RAM_SIZE + 1] for i in range(10)]
            self.assertGreater(counts[-1], 0)
            self.assertEqual(counts, sorted(counts))
            # Controller byte at $0000 captures Start+A (LSB-first into ROL -> 0x90) once read.
            pad_reads = [raw[i * common.RAM_SIZE + 0] for i in range(10)]
            self.assertIn(0x90, pad_reads)

    def test_power_on_ram_fill_and_stripes(self):
        if not os.path.exists(RATNES):
            self.skipTest(f"missing ratnes binary at {RATNES}")
        with tempfile.TemporaryDirectory() as tmp:
            rom_path = os.path.join(tmp, "idle.nes")
            prg = bytearray([0x4C, 0x00, 0x80] + [0xEA] * (16384 - 9))
            prg += bytes([0x00, 0x80, 0x00, 0x80, 0x00, 0x80])
            with open(rom_path, "wb") as f:
                f.write(ines(prg))
            pad_path = os.path.join(tmp, "z.pad")
            common.write_pad_file(pad_path, common.PadFile(headers={}, frames=[common.PadFrame(0, 0)] * 2))

            p_fill = os.path.join(tmp, "fill")
            ratnes_trace.run_trace(RATNES, rom_path, pad_path, p_fill, ram_spec="fill:a5")
            raw_fill, meta_fill = common.read_ramtrace(p_fill)
            self.assertEqual(meta_fill["power_on"]["ram"], "fill:a5")
            self.assertEqual(raw_fill[:common.RAM_SIZE], b"\xA5" * common.RAM_SIZE)

            p_stripes = os.path.join(tmp, "stripes")
            ratnes_trace.run_trace(RATNES, rom_path, pad_path, p_stripes, ram_spec="stripes", alignment=2)
            raw_s, meta_s = common.read_ramtrace(p_stripes)
            self.assertEqual(meta_s["power_on"]["ram"], "stripes")
            self.assertEqual(meta_s["power_on"]["alignment"], 2)
            self.assertEqual(raw_s[:8], b"\x00\x00\x00\x00\xFF\xFF\xFF\xFF")


class TestCompareMulti(unittest.TestCase):
    def test_stack_only_vs_nonstack(self):
        base = [_ram_with({0x10: i}) for i in range(20)]
        stack_diff = [_ram_with({0x10: i, 0x01FC: 0xAA}) if i >= 5 else _ram_with({0x10: i}) for i in range(20)]
        ra, _ = _make_trace(base, "ratnes")
        rb, _ = _make_trace(stack_diff, "mesen")
        res = compare_multi.compare_pair_compact(ra, rb, "ratnes", "mesen")
        self.assertEqual(res["verdict"], "stack_only")
        self.assertEqual(res["raw_first_lasting_diff"], 5)
        self.assertIsNone(res["nonstack_first_lasting_diff"])

    def test_majority_lead_ignores_stack_and_finds_ratnes_alone(self):
        ref_a = [_ram_with({0x20: i, 0x01FE: 0x01}) for i in range(20)]
        ref_b = [_ram_with({0x20: i, 0x01FE: 0x02}) for i in range(20)]
        rat = list(ref_a)
        for i in range(10, 20):
            rat[i] = _ram_with({0x20: i, 0x01FE: 0x01, 0x0040: 0x77})
        ra, _ = _make_trace(rat)
        rb, _ = _make_trace(ref_a)
        rc, _ = _make_trace(ref_b)
        res = compare_multi.compare_majority_lead(
            {"ratnes": ra, "mesen": rb, "fceumm": rc, "nestopia": rb},
            primary="ratnes",
            refs=("mesen", "fceumm", "nestopia"),
        )
        self.assertEqual(res["refs_all_agree_nonstack_frames"], 20)
        self.assertIsNotNone(res["primary_lead"])
        self.assertEqual(res["primary_lead"]["frame"], 10)
        self.assertEqual(res["primary_lead"]["byte_count"], 1)
        self.assertEqual(res["primary_lead"]["addrs"][0]["addr"], "0x0040")
        self.assertEqual(len(res["primary_lead"]["window"]), 5)

    def test_smb_ending_and_ram_changes(self):
        frames = [_ram_with({0x0770: 1, 0x075F: 0, 0x0760: 0}) for _ in range(5)]
        frames.append(_ram_with({0x0770: 2, 0x075F: 7, 0x0760: 3}))
        raw, _ = _make_trace(frames)
        end = compare_multi.check_smb_ending(raw)
        self.assertTrue(end["reached_ending"])
        self.assertEqual(end["ending_frame"], 5)
        self.assertEqual(end["max_world_level"], "8-4")
        self.assertTrue(compare_multi.ram_changes_after_frame2(raw))
        flat, _ = _make_trace([_ram_with({0x00: 1})] * 10)
        self.assertFalse(compare_multi.ram_changes_after_frame2(flat))


class TestRomHeaderRegion(unittest.TestCase):
    def _hdr(self, b7=0, b9=0, b10=0, b12=0, b13=0, b14=0, b15=0):
        buf = bytearray(16)
        buf[0:4] = b"NES\x1a"
        buf[4] = 1
        buf[7] = b7
        buf[9] = b9
        buf[10] = b10
        buf[12] = b12
        buf[13] = b13
        buf[14] = b14
        buf[15] = b15
        return bytes(buf)

    def test_matches_cart_ines_parser(self):
        # Short / non-iNES headers default to ntsc.
        self.assertEqual(common.rom_header_region(b""), "ntsc")
        self.assertEqual(common.rom_header_region(b"NES\x1a" + b"\x00" * 11), "ntsc")
        self.assertEqual(common.rom_header_region(b"UNIF" + b"\x00" * 12), "ntsc")

        # Clean iNES 1.0: byte 9 bit 0 selects ntsc/pal; byte 10 is ignored.
        self.assertEqual(common.rom_header_region(self._hdr(b9=0)), "ntsc")
        self.assertEqual(common.rom_header_region(self._hdr(b9=1)), "pal")
        self.assertEqual(common.rom_header_region(self._hdr(b9=3)), "pal")
        self.assertEqual(common.rom_header_region(self._hdr(b9=2)), "ntsc")
        self.assertEqual(common.rom_header_region(self._hdr(b9=0, b10=2)), "ntsc")

        # Dirty/archaic iNES 1.0 ignores bytes 7..15 (even if byte 9 bit 0 is set).
        diskdude = bytearray(b"NES\x1a\x01\x00\x00DiskDude!")
        diskdude[9] = 0x01
        self.assertEqual(common.rom_header_region(bytes(diskdude)), "ntsc")
        for b7 in (0x04, 0x0C):
            self.assertEqual(common.rom_header_region(self._hdr(b7=b7, b9=1)), "ntsc")
        for idx in (12, 13, 14, 15):
            kwargs = {"b9": 1, f"b{idx}": 1}
            self.assertEqual(common.rom_header_region(self._hdr(**kwargs)), "ntsc")

        # NES 2.0: byte 12 bits 1..0 (0=ntsc, 1=pal, 2=multi->ntsc, 3=dendy).
        self.assertEqual(common.rom_header_region(self._hdr(b7=0x08, b12=0)), "ntsc")
        self.assertEqual(common.rom_header_region(self._hdr(b7=0x08, b12=1)), "pal")
        self.assertEqual(common.rom_header_region(self._hdr(b7=0x08, b12=2)), "ntsc")
        self.assertEqual(common.rom_header_region(self._hdr(b7=0x08, b12=3)), "dendy")
        self.assertEqual(common.rom_header_region(self._hdr(b7=0x08, b12=0xFD)), "pal")
        self.assertEqual(common.rom_header_region(self._hdr(b7=0x08, b12=0xFF)), "dendy")
        # NES 2.0 ignores iNES 1.0 byte 9.
        self.assertEqual(common.rom_header_region(self._hdr(b7=0x08, b9=1, b12=0)), "ntsc")


class TestCopiedVerdicts(unittest.TestCase):
    """The comparison tables copy ratnes's own verdict from tests/expected.

    The Compare workflow regenerates the tables and fails on any difference.
    So a change to a ratnes verdict in blargg.txt, onscreen.txt, pictures.txt
    or accuracycoin.txt must also change column 2 of compare-public.txt and
    the ratnes= column of compare-mesen2.txt. This test catches a stale copy
    in the main suite, without ROMs or emulators. The other emulators' columns
    are independent measurements, and this test leaves them alone.
    """

    FALLBACK = {"probes": "probe", "synthetic": "synthetic"}

    def _rows(self, name):
        path = os.path.join(ROOT, "tests", "expected", name)
        with open(path, encoding="utf-8") as f:
            for number, raw in enumerate(f.read().splitlines(), 1):
                line = raw.strip()
                if line and not line.startswith("#"):
                    yield number, line.split("\t")

    def _expected(self, verdicts, rom):
        fallback = self.FALLBACK.get(rom.split("/")[0], "unjudged")
        return verdicts.get(rom, fallback)

    def test_ratnes_columns_match_expectations(self):
        # Imported here: tools/compare/public/run.py imports this module.
        if ROOT not in sys.path:
            sys.path.insert(0, ROOT)
        from tools.compare.public import run as pub_run
        verdicts = pub_run._load_expected_verdicts()
        stale = []
        for name, column, prefix in (("compare-public.txt", 1, ""),
                                     ("compare-mesen2.txt", 2, "ratnes=")):
            for number, cols in self._rows(name):
                seen = cols[column]
                want = prefix + self._expected(verdicts, cols[0])
                if seen != want:
                    stale.append(f"{name}:{number} {cols[0]}: {seen} != {want}")
        self.assertEqual(stale, [])

class TestMesenTraceTimeout(unittest.TestCase):
    def test_run_trace_passes_mesen_timeout_flag(self):
        rom = ines(b"\xEA")
        with tempfile.TemporaryDirectory() as tmp:
            rom_path = os.path.join(tmp, "demo.nes")
            with open(rom_path, "wb") as f:
                f.write(rom)
            pad_path = os.path.join(tmp, "demo.pad")
            common.write_pad_file(
                pad_path,
                common.PadFile(headers={}, frames=[common.PadFrame(0, 0)] * 3),
            )
            out_prefix = os.path.join(tmp, "demo.mesen")
            captured = {}

            def fake_run(cmd, env=None, capture_output=False, text=False, timeout=None):
                captured["cmd"] = list(cmd)
                captured["timeout"] = timeout
                with open(env["RATNES_TRACE_OUT"], "wb") as f:
                    f.write(b"\x00" * (3 * common.RAM_SIZE))
                with open(env["RATNES_TRACE_LOG"], "w", encoding="utf-8") as f:
                    f.write("region=Ntsc\nfirst_sample_scanline=241\nfirst_sample_dot=0\n")
                return mock.Mock(returncode=0, stdout="", stderr="")

            with mock.patch.object(mesen_trace.subprocess, "run", side_effect=fake_run):
                mesen_trace.run_trace(
                    mesen_bin="/fake/Mesen",
                    rom_spec=rom_path,
                    pad_path=pad_path,
                    out_prefix=out_prefix,
                    timeout=600,
                )

            self.assertEqual(captured["cmd"][:3], ["/fake/Mesen", "--testrunner", "--timeout=600"])
            self.assertEqual(captured["timeout"], 630)


class TestPublishedPlan(unittest.TestCase):
    def test_build_group_plan_resolves_hard_cases_by_game_name_and_new_mappers(self):
        with tempfile.TemporaryDirectory() as tmp:
            corpus_dir = os.path.join(tmp, "corpus")
            zips_dir = os.path.join(tmp, "zips")
            pad_dir = os.path.join(corpus_dir, "pads", "hard_cases")
            os.makedirs(pad_dir)
            os.makedirs(zips_dir)

            zip_path = os.path.join(zips_dir, "demo.zip")
            with open(zip_path, "wb") as f:
                f.write(b"PK\x05\x06" + b"\x00" * 18)

            common.write_pad_file(
                os.path.join(pad_dir, "9999.pad"),
                common.PadFile(headers={"region": "ntsc"}, frames=[common.PadFrame(0, 0)] * 5),
            )
            with open(os.path.join(corpus_dir, "matches.json"), "w", encoding="utf-8") as f:
                json.dump({"hard_cases:Demo Game": {"zip": "demo.zip", "mapper": 69}}, f)
            with open(os.path.join(corpus_dir, "hard_cases_runs.json"), "w", encoding="utf-8") as f:
                json.dump({"runs": [{"id": 9999, "game_name": "Demo Game", "title": "Demo"}]}, f)

            with mock.patch.dict(os.environ, {"RATNES_CORPUS": corpus_dir}):
                plan = published.build_group_plan("hard_cases", corpus_dir, zips_dir)

            self.assertEqual(len(plan), 1)
            self.assertNotIn("skip_reason", plan[0])
            self.assertEqual(plan[0]["mapper"], 69)
            self.assertEqual(plan[0]["local_rom"], zip_path)


if __name__ == "__main__":
    unittest.main()
