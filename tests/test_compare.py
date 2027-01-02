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
import mesen_home  # noqa: E402
import mesen_trace  # noqa: E402
import ratnes_trace  # noqa: E402

SWEEP_DIR = os.path.join(COMPARE_DIR, "sweep")
if SWEEP_DIR not in sys.path:
    sys.path.insert(0, SWEEP_DIR)

import beside  # noqa: E402
import compare_multi  # noqa: E402
import published  # noqa: E402

from cart_helpers import info_cmd, nes2, parse_info  # noqa: E402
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
    def test_sweep_uses_seven_device_bits(self):
        # https://www.nesdev.org/wiki/NES_2.0#Default_Expansion_Device
        from sweep import library

        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "keys.nes")
            for device, expected in ((0x23, True), (0xA3, True), (0x63, False), (0xE3, False)):
                header = b"NES\x1A" + bytes([1, 0, 0, 8]) + bytes(7) + bytes([device])
                with open(path, "wb") as f:
                    f.write(header + bytes(16384))
                self.assertEqual(library.has_keyboard({"local_rom": path}), expected, device)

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


def _reset_counter_rom() -> bytes:
    """NROM whose reset handler increments $01 (which a reset leaves alone) and spins."""
    code = bytes([
        0x78, 0xD8,              # SEI; CLD
        0xE6, 0x01,              # INC $01
        0x4C, 0x04, 0x80,        # loop: JMP loop
    ])
    prg = bytearray(code + b"\xEA" * (16384 - len(code)))
    prg[0x3FFA:0x4000] = bytes([0x00, 0x80, 0x00, 0x80, 0x00, 0x80])
    return ines(bytes(prg), mapper=0)


class TestRatnesResetPoint(unittest.TestCase):
    """Where ratnes_trace pulls /RST low for a pad line's reset: at scanline 240 of the
    frame before the line (.fm2, where FCEUX starts a frame) or of the line's own frame
    (.bk2, BizHawk applies it at the next frame), or, as before sweep 3, at the start of
    the line's frame after the VBL flag and NMI edge (`vblank`)."""

    def test_reset_plan(self):
        frames = [common.PadFrame(0, 0)] * 8
        frames[0] = common.PadFrame(0, 0, True)
        frames[4] = common.PadFrame(0, 0, True)
        plan = ratnes_trace._reset_plan
        # A reset on the first line has no frame before it: it falls back to `reset`.
        self.assertEqual(plan(frames, 8, 0, "fm2"), ({0}, {3}))
        self.assertEqual(plan(frames, 8, 0, "bk2"), (set(), {0, 4}))
        self.assertEqual(plan(frames, 8, 0, "vblank"), ({0, 4}, set()))
        self.assertEqual(plan(frames, 8, 2, "fm2"), (set(), {1, 5}))
        pad = common.PadFile(headers={"format": "bk2"}, frames=frames)
        self.assertEqual(ratnes_trace._resolve_reset_point("auto", pad), "bk2")
        self.assertEqual(ratnes_trace._resolve_reset_point("auto", common.PadFile({}, frames)), "fm2")
        with self.assertRaises(ValueError):
            ratnes_trace._resolve_reset_point("famicom", pad)

    def test_late_reset_lands_at_the_requested_dot(self):
        class FakePipe:
            """Answers step_cycles and step_n like `ratnes pipe` on NTSC: 3 dots a cycle,
            frames ending at (241, 1); records where /RST went low."""

            def __init__(self, scanline, dot):
                self.pos = scanline * 341 + dot
                self.start = self.pos
                self.cycles = 1000
                self.resets = []
                self.stdin = self
                self.stdout = self
                self.stderr = None
                self.replies = []

            def where(self):
                return divmod(self.pos % (262 * 341), 341)

            def write(self, data):
                parts = data.decode().split()
                if parts[0] == "step_cycles":
                    if parts[-1] == "reset":
                        self.resets.append(self.where())
                    self.pos += 3 * int(parts[1])
                    self.cycles += int(parts[1])
                    sl, dot = self.where()
                    self.replies.append(f"ok cycles {parts[1]} 0 {self.cycles} {sl} {dot}\n")
                elif parts[0] == "ppu":
                    sl, dot = self.where()
                    self.replies.append(f"ok ppu {sl} {dot} 0 {self.cycles}\n")
                else:
                    while self.where() != (241, 1):
                        self.pos += 1
                    self.replies.append("ok stepped 1 0 0\n")

            def flush(self):
                pass

            def readline(self):
                return self.replies.pop(0).encode()

        for start, target in (((241, 4), (240, 0)), ((241, 4), (239, 305)), ((0, 2), (240, 0))):
            pipe = FakePipe(*start)
            cycle = ratnes_trace._frame_with_late_reset(pipe, 0, 0, "ntsc", target)
            self.assertEqual(len(pipe.resets), 1)
            sl, dot = pipe.resets[0]
            self.assertEqual((pipe.start + 3 * (cycle - 1000)) % (262 * 341), sl * 341 + dot)
            # The first cycle that ends at or after the target dot.
            self.assertEqual(sl, target[0])
            self.assertTrue(target[1] <= dot < target[1] + 3, (start, target, pipe.resets))
            self.assertEqual(pipe.where(), (241, 1))
        # The same place again, but in the half of an APU cycle that was asked for.
        cycles = [ratnes_trace._frame_with_late_reset(FakePipe(241, 4), 0, 0, "ntsc", (240, 0), half)
                  for half in (0, 1)]
        self.assertEqual([c % 2 for c in cycles], [0, 1])
        self.assertEqual(abs(cycles[0] - cycles[1]), 1)
        self.assertEqual(ratnes_trace.parse_reset_at("239,305"), (239, 305))
        with self.assertRaises(ValueError):
            ratnes_trace.parse_reset_at("239")

    def test_power_on_phase_reaches_the_movie_header(self):
        plain = ratnes_trace._make_rnm_power_on("ntsc", "fill", 0, 0, 0xEE, 0xFF)
        self.assertNotIn("get-first", plain)
        self.assertNotIn("dot-offset", plain)
        phased = ratnes_trace._make_rnm_power_on("ntsc", "fill", 0, 0, 0xEE, 0xFF, 1, 2)
        self.assertIn("power-on.get-first 1\n", phased)
        self.assertIn("power-on.dot-offset 2\n", phased)
        with tempfile.TemporaryDirectory() as tmp:
            rom_path, pad_path = _demo_rom_and_pad(tmp)
            with self.assertRaises(ValueError):
                ratnes_trace.run_trace("/nonexistent", rom_path, pad_path, os.path.join(tmp, "x"), get_first=2)

    def test_reset_point_moves_the_handler(self):
        if not os.path.exists(RATNES):
            self.skipTest(f"missing ratnes binary at {RATNES}")
        with tempfile.TemporaryDirectory() as tmp:
            rom_path = os.path.join(tmp, "reset.nes")
            with open(rom_path, "wb") as f:
                f.write(_reset_counter_rom())
            frames = [common.PadFrame(0, 0)] * 8
            frames[4] = common.PadFrame(0, 0, True)
            pad_path = os.path.join(tmp, "reset.pad")
            common.write_pad_file(pad_path, common.PadFile(headers={}, frames=frames))
            first = {}
            for point in ("fm2", "bk2", "vblank"):
                prefix = os.path.join(tmp, point)
                ratnes_trace.run_trace(RATNES, rom_path, pad_path, prefix, reset_point=point)
                raw, meta = common.read_ramtrace(prefix)
                self.assertEqual(meta["power_on"]["reset_point"], point)
                counts = [raw[k * common.RAM_SIZE + 1] for k in range(8)]
                self.assertEqual(counts[0], 1)
                self.assertEqual(counts[-1], 2)
                first[point] = counts.index(2)
            # fm2: /RST at scanline 240 of frame 3, so the handler has run when frame 3's
            # sample is taken at the next start of vblank; bk2 and vblank: in frame 4.
            self.assertEqual(first, {"fm2": 3, "bk2": 4, "vblank": 4})


class TestBeside(unittest.TestCase):
    """beside.py holds a RAM trace against ratnes at the frame's last CPU cycle and one before it."""

    def test_judge(self):
        end, before = bytes(2048), b"\x01" + bytes(2047)
        self.assertEqual(beside.judge(before, end, end), "equal")
        self.assertEqual(beside.judge(before, end, before), "earlier")
        self.assertEqual(beside.judge(before, end, bytes(0x1F0) + b"\x05" + bytes(2048 - 0x1F1)), "stack")
        self.assertEqual(beside.judge(before, end, b"\x02" + bytes(2047)), "differ")

    def _play(self, tmp, name, change=None, resets=(), frames=12, start={}, **more):
        """Records a trace of a program that counts in $10 without a pause, and plays it beside itself."""
        code = bytes([0x78, 0xD8, 0xE6, 0x10, 0x4C, 0x02, 0x80])  # SEI; CLD; loop: INC $10; JMP loop
        prg = bytearray(code + b"\xEA" * (16384 - len(code)))
        prg[0x3FFA:0x4000] = bytes([0x00, 0x80] * 3)
        with open(os.path.join(tmp, "count.nes"), "wb") as f:
            f.write(ines(bytes(prg), mapper=0))
        frames = [common.PadFrame(0, 0, k in resets) for k in range(frames)]
        common.write_pad_file(os.path.join(tmp, "a.pad"), common.PadFile(headers={"format": "bk2"}, frames=frames))
        trace = os.path.join(tmp, name)
        ratnes_trace.run_trace(RATNES, os.path.join(tmp, "count.nes"), os.path.join(tmp, "a.pad"), trace, **start)
        if change:
            raw, meta = common.read_ramtrace(trace)
            common.write_ramtrace(trace, change(bytearray(raw)), meta)
        run = {"id": name, "rom": os.path.join(tmp, "count.nes"), "pad": "a.pad", "trace": name, **more}
        return beside.play((RATNES, run, tmp))

    def test_a_trace_beside_the_machine_that_made_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            for resets in ((), (4,)):
                r = self._play(tmp, "same", resets=resets)
                self.assertEqual((r["frames"], r["equal"], r["ranges"]), (12, 12, []))
                self.assertEqual(r["resets"], list(resets))

    def test_a_trace_from_another_start(self):
        """The clocks' place at power-on: with the trace's own no frame differs, with the usual one some do."""
        for start in ({"alignment": 3}, {"dot_offset": 2}):
            with self.subTest(start=start), tempfile.TemporaryDirectory() as tmp:
                r = self._play(tmp, "phased", frames=40, start=start, **start)
                self.assertEqual((r["equal"], r["ranges"]), (40, []))
                r = self._play(tmp, "phased", frames=40, start=start)
                self.assertLess(r["equal"], 40)

    def test_changed_frames_are_listed(self):
        def change(raw):
            for f in (3, 4, 9):
                raw[f * 2048 + 0x700] ^= 0xFF
            raw[6 * 2048 + 0x120] ^= 0xFF
            return bytes(raw)
        with tempfile.TemporaryDirectory() as tmp:
            r = self._play(tmp, "changed", change)
            self.assertEqual((r["equal"], r["stack"], r["ranges"]), (8, 1, [[3, 4], [9, 9]]))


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
        frames = [_ram_with({0x0770: 1, 0x075F: 0, 0x075C: 0}) for _ in range(5)]
        frames.append(_ram_with({0x0770: 2, 0x075F: 7, 0x075C: 3}))
        raw, _ = _make_trace(frames)
        end = compare_multi.check_smb_ending(raw)
        self.assertTrue(end["reached_ending"])
        self.assertEqual(end["ending_frame"], 5)
        self.assertEqual(end["max_world_level"], "8-4")
        self.assertTrue(compare_multi.ram_changes_after_frame2(raw))
        flat, _ = _make_trace([_ram_with({0x00: 1})] * 10)
        self.assertFalse(compare_multi.ram_changes_after_frame2(flat))


def _match_arm_mappers(path, function):
    """Mapper numbers of the top-level arms of the `match` in a function of crates/cart/src."""
    import re
    with open(os.path.join(ROOT, "crates", "cart", "src", path), encoding="utf-8") as f:
        src = f.read()
    body = src[src.index("fn " + function + "("):]
    body = body[:body.index("\n}\n")]
    out = set()
    for m in re.finditer(r"^        (\d+(?: \| \d+)*) =>", body, re.M):
        out.update(int(x) for x in m.group(1).split(" | "))
    return out


def _cart_crate_mappers():
    """Every mapper number that `build_board` in crates/cart/src/lib.rt accepts."""
    return (_match_arm_mappers("lib.rt", "build_board")
            | _match_arm_mappers("board/latch.rt", "latch_kind")
            | _match_arm_mappers("board/paged.rt", "paged_kind")
            | _match_arm_mappers("board/ntbank.rt", "ntbank_kind")
            | _match_arm_mappers("board/fcg.rt", "fcg_kind")
            | _match_arm_mappers("board/mmc3x.rt", "mmc3x_kind")
            | _match_arm_mappers("board/mmc3x.rt", "kind_with_chr_ram")
            | _match_arm_mappers("board/multi.rt", "multi_kind")
            | _match_arm_mappers("board/disk.rt", "disk_kind")
            | _match_arm_mappers("board/disk.rt", "kind_above_255")
            | _match_arm_mappers("board/menu.rt", "menu_kind")
            | _match_arm_mappers("board/outer.rt", "outer_kind")
            | _match_arm_mappers("board/mmc3multi.rt", "mmc3multi_kind")
            | _match_arm_mappers("board/mmc3multi.rt", "kind_below_373")
            | _match_arm_mappers("board/mmc3port.rt", "mmc3port_kind")
            | _match_arm_mappers("board/mmc3clone.rt", "mmc3clone_kind")
            | _match_arm_mappers("board/jy.rt", "jy_kind")
            | _match_arm_mappers("board/vrcclone.rt", "vrcclone_kind")
            | _match_arm_mappers("board/mmc3ext.rt", "mmc3ext_kind")
            | _match_arm_mappers("board/counted.rt", "counted_kind")
            | _match_arm_mappers("board/autochr.rt", "autochr_kind")
            | _match_arm_mappers("board/mmc1multi.rt", "mmc1multi_kind")
            | _match_arm_mappers("board/lone.rt", "lone_kind")
            | _match_arm_mappers("board/multichip.rt", "multichip_kind")
            | _match_arm_mappers("board/mmc3vram.rt", "mmc3vram_kind")
            | _match_arm_mappers("board/mmc3chip.rt", "mmc3chip_kind")
            | _match_arm_mappers("lib.rt", "build_vrc5")
            | _match_arm_mappers("board/tilebank.rt", "tilebank_kind")
            | _match_arm_mappers("lib.rt", "build_pic")
            | {342} | _match_arm_mappers("board/copier.rt", "copier_kind")
            | _match_arm_mappers("board/exp_latch.rt", "first_kind")
            | _match_arm_mappers("board/exp_latch.rt", "exp_latch_kind")
            | _match_arm_mappers("board/exp_mmc3.rt", "low_kind")
            | _match_arm_mappers("board/exp_mmc3.rt", "exp_mmc3_kind")
            | _match_arm_mappers("board/exp_regs.rt", "exp_regs_kind")
            | _match_arm_mappers("board/exp_mmc1.rt", "exp_mmc1_kind")
            | _match_arm_mappers("board/exp_vrc.rt", "exp_vrc_kind")
            | _match_arm_mappers("board/exp_lone.rt", "exp_lone_kind")
            | _match_arm_mappers("board/exp_host.rt", "exp_host_kind")
            | _match_arm_mappers("board/exp_onebus.rt", "exp_onebus_kind"))


class TestSupportedMappers(unittest.TestCase):
    """The sweeps must cover every board the cartridge crate builds."""

    def test_shared_list_matches_the_cart_crate(self):
        crate = _cart_crate_mappers()
        self.assertLessEqual({0, 180, 38, 206}, crate)
        self.assertEqual(set(common.SUPPORTED_MAPPERS), crate)

    def test_sweep_and_corpus_tools_use_the_shared_list(self):
        import boot_sweep
        import commercial
        corpus_dir = os.path.join(COMPARE_DIR, "corpus")
        if corpus_dir not in sys.path:
            sys.path.insert(0, corpus_dir)
        import build_manifests
        expected = set(common.SUPPORTED_MAPPERS)
        self.assertEqual(published.SUPPORTED_MAPPERS, expected)
        self.assertEqual(build_manifests.SUPPORTED_MAPPERS, expected)
        self.assertEqual(commercial.SUPPORTED_MAPPERS, {str(m) for m in expected})
        self.assertTrue(boot_sweep.NEW_MAPPERS <= expected)

    def test_every_supported_board_has_a_name(self):
        """`ratnes info` names each board that the crate builds."""
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "board.nes")
            for mapper in sorted(common.SUPPORTED_MAPPERS):
                with open(path, "wb") as f:
                    f.write(nes2(bytes(32768), bytes(8192), mapper=mapper))
                with self.subTest(mapper=mapper):
                    self.assertNotEqual(dict(parse_info(info_cmd(path).stdout))["board"], "unknown")

    def test_boot_sweep_mapper_filter(self):
        import boot_sweep
        self.assertIsNone(boot_sweep.parse_mappers(""))
        self.assertEqual(boot_sweep.parse_mappers("5, 118,180"), {5, 118, 180})
        with self.assertRaises(ValueError):
            boot_sweep.parse_mappers("5,98")

    def test_load_supported_roms_includes_zip_member(self):
        import commercial
        with tempfile.TemporaryDirectory() as folder:
            zip_path = os.path.join(folder, "pack.zip")
            with open(zip_path, "wb") as f:
                f.write(b"PK")
            index_path = os.path.join(folder, "index.tsv")
            with open(index_path, "w", encoding="utf-8") as f:
                f.write("zip\tfile\tmapper\tprg_kib\tchr_kib\theader\tbattery\tmd5_body\tsha1_body\tsha1_file\n")
                f.write("pack.zip\ta.nes\t0\t16\t8\tines\t\t0\t0\t11111111aaaa\n")
                f.write("pack.zip\tb.nes\t78\t128\t128\tines\t\t0\t0\t22222222bbbb\n")
            rows = commercial.load_supported_roms(index_path, folder)
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0]["local_rom"], zip_path + ":a.nes")
            self.assertEqual(rows[0]["builder_rom"], "/games/nes-zips/pack.zip:a.nes")
            self.assertEqual(rows[1]["builder_rom"], "/games/nes-zips/pack.zip:b.nes")


class TestSmbEndCondition(unittest.TestCase):
    """The verdict is the strict end condition of docs/optimality.md:
    $0770 == 2, $075F == 7 and $075C == 3. The old mode-and-world pair is
    reported on its own and never decides."""

    def test_mode_two_in_world_eight_level_one_is_not_a_finish(self):
        frames = [_ram_with({0x0770: 1, 0x075F: 6, 0x075C: 3}) for _ in range(3)]
        frames += [_ram_with({0x0770: 2, 0x075F: 7, 0x075C: 0}) for _ in range(3)]
        raw, _ = _make_trace(frames)
        end = compare_multi.check_smb_ending(raw)
        self.assertFalse(end["reached_ending"])
        self.assertIsNone(end["ending_frame"])
        self.assertTrue(end["legacy_pair"]["reached"])
        self.assertEqual(end["legacy_pair"]["frame"], 3)
        self.assertEqual(end["final_state"], {"0770": "0x02", "075F": "0x07", "075C": "0x00"})

    def test_mode_two_in_world_eight_level_four_finishes_under_both(self):
        frames = [_ram_with({0x0770: 1, 0x075F: 7, 0x075C: 3}) for _ in range(4)]
        frames += [_ram_with({0x0770: 2, 0x075F: 7, 0x075C: 3}) for _ in range(2)]
        raw, _ = _make_trace(frames)
        end = compare_multi.check_smb_ending(raw)
        self.assertTrue(end["reached_ending"])
        self.assertEqual(end["ending_frame"], 4)
        self.assertTrue(end["legacy_pair"]["reached"])
        self.assertEqual(end["legacy_pair"]["frame"], 4)

    def test_legacy_pair_is_reported_separately(self):
        raw, _ = _make_trace([_ram_with({0x0770: 1}) for _ in range(3)])
        end = compare_multi.check_smb_ending(raw)
        self.assertEqual(end["endpoint"], "$0770 == 2, $075F == 7, $075C == 3")
        self.assertEqual(end["legacy_pair"], {"test": "$0770 == 2, $075F == 7", "reached": False, "frame": None})
        self.assertFalse(end["reached_ending"])

    # The next four cases set only the three end-condition bytes and fill the
    # rest of the 2 KiB sample with one value, so no other byte, whatever it
    # holds, can make or block a finish.
    @staticmethod
    def _sample(mode, world, level, fill):
        return _ram_with({0x0770: mode, 0x075F: world, 0x075C: level}, fill=fill)

    def test_level_is_required(self):
        raw = self._sample(2, 7, 0, fill=3)
        end = compare_multi.check_smb_ending(raw)
        self.assertFalse(end["reached_ending"])
        self.assertIsNone(end["ending_frame"])

    def test_all_three_bytes_must_hold_in_the_same_sample(self):
        # Each of the first three records misses one byte; nothing is combined
        # across records, so the first finish is the fourth record.
        raw = (self._sample(2, 7, 0, fill=3) + self._sample(1, 7, 3, fill=3)
               + self._sample(2, 6, 3, fill=3) + self._sample(2, 7, 3, fill=0))
        self.assertEqual(compare_multi.check_smb_ending(raw)["ending_frame"], 3)

    def test_level_byte_alone_decides_the_level(self):
        # Every other byte is 0: the level still reads as the fourth.
        end = compare_multi.check_smb_ending(self._sample(2, 7, 3, fill=0))
        self.assertEqual(end["ending_frame"], 0)
        self.assertEqual(end["max_world_level"], "8-4")
        self.assertEqual(end["transitions"], [(0, 2, 8, 4)])

    def test_other_bytes_do_not_advance_the_displayed_level(self):
        # Other RAM changes between the samples; the displayed level does not.
        raw = self._sample(1, 0, 1, fill=1) + self._sample(1, 0, 1, fill=2)
        self.assertEqual(compare_multi.check_smb_ending(raw)["transitions"], [(0, 1, 1, 2)])

    def test_only_the_end_condition_bytes_are_named(self):
        # Content rule: the check may name only the three bytes of the end
        # condition, and no other game RAM address.
        import re
        path = os.path.join(SWEEP_DIR, "compare_multi.py")
        with open(path, encoding="utf-8") as f:
            text = f.read()
        named = {int(h, 16) for h in re.findall(r"(?:0x|\$)0?(7[0-9A-Fa-f]{2})\b", text)}
        self.assertEqual(named, {0x0770, 0x075F, 0x075C})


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

def _fake_mesen_install(tmp: str) -> str:
    """A stand-in Mesen executable in its own folder (never run: subprocess is mocked)."""
    install = os.path.join(tmp, "install")
    os.makedirs(install)
    exe = os.path.join(install, "Mesen")
    with open(exe, "wb") as f:
        f.write(b"not really Mesen\n")
    return exe


def _demo_rom_and_pad(tmp: str, frames: int = 3):
    rom_path = os.path.join(tmp, "demo.nes")
    with open(rom_path, "wb") as f:
        f.write(ines(b"\xEA"))
    pad_path = os.path.join(tmp, "demo.pad")
    common.write_pad_file(
        pad_path,
        common.PadFile(headers={}, frames=[common.PadFrame(0, 0)] * frames),
    )
    return rom_path, pad_path


class TestMesenTraceTimeout(unittest.TestCase):
    def test_run_trace_passes_mesen_timeout_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_bin = _fake_mesen_install(tmp)
            rom_path, pad_path = _demo_rom_and_pad(tmp)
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
                    mesen_bin=fake_bin,
                    rom_spec=rom_path,
                    pad_path=pad_path,
                    out_prefix=out_prefix,
                    timeout=600,
                )

            self.assertEqual(captured["cmd"][1:3], ["--testrunner", "--timeout=600"])
            self.assertEqual(os.path.basename(captured["cmd"][0]), "Mesen")
            self.assertEqual(captured["timeout"], 630)


class TestMesenIsolation(unittest.TestCase):
    """Mesen 2.1.1 keeps battery saves in its home folder and loads them into the
    next run of a ROM with the same file name. Every Mesen run the tools make
    must start from a new, empty home, and leave nothing behind."""

    def test_each_run_gets_a_new_empty_home_that_is_removed(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_bin = _fake_mesen_install(tmp)
            rom_path, pad_path = _demo_rom_and_pad(tmp)
            seen = []

            def fake_run(cmd, env=None, capture_output=False, text=False, timeout=None):
                home = os.path.dirname(cmd[0])
                with open(os.path.join(home, "settings.json"), encoding="utf-8") as f:
                    settings = json.load(f)
                seen.append({
                    "home": home,
                    "files": sorted(os.listdir(home)),
                    "settings": settings,
                    "start": env["RATNES_MESEN_START"],
                })
                # What Mesen does with a battery cartridge: write its save in its home.
                os.makedirs(os.path.join(home, "Saves"))
                with open(os.path.join(home, "Saves", "demo.sav"), "wb") as f:
                    f.write(b"\x42" * 8192)
                with open(env["RATNES_TRACE_OUT"], "wb") as f:
                    f.write(b"\x00" * (3 * common.RAM_SIZE))
                return mock.Mock(returncode=0, stdout="", stderr="")

            with mock.patch.object(mesen_trace.subprocess, "run", side_effect=fake_run):
                for k in range(2):
                    mesen_trace.run_trace(
                        mesen_bin=fake_bin, rom_spec=rom_path, pad_path=pad_path,
                        out_prefix=os.path.join(tmp, f"run{k}"), timeout=60,
                    )

            self.assertEqual(len(seen), 2)
            self.assertNotEqual(seen[0]["home"], seen[1]["home"])
            for run in seen:
                self.assertNotEqual(run["home"], os.path.dirname(fake_bin))
                self.assertEqual(run["files"], ["Mesen", "settings.json"])
                self.assertTrue(run["settings"]["Debug"]["ScriptWindow"]["AllowIoOsAccess"])
                self.assertEqual(run["start"], "")
                self.assertFalse(os.path.exists(run["home"]))
            self.assertEqual(os.listdir(os.path.dirname(fake_bin)), ["Mesen"])
            meta = json.load(open(os.path.join(tmp, "run1.ramtrace.json"), encoding="utf-8"))
            self.assertEqual(meta["power_on"]["mesen_start"], "mesen default")

    def test_home_copies_nothing_from_a_portable_install(self):
        # A portable install keeps settings and saves beside its executable.
        with tempfile.TemporaryDirectory() as tmp:
            fake_bin = _fake_mesen_install(tmp)
            install = os.path.dirname(fake_bin)
            os.makedirs(os.path.join(install, "Saves"))
            with open(os.path.join(install, "Saves", "demo.sav"), "wb") as f:
                f.write(b"\x42")
            with open(os.path.join(install, "settings.json"), "w", encoding="utf-8") as f:
                f.write('{"Preferences": {"OverrideSaveDataFolder": true}}')
            with mesen_home.isolated_mesen(fake_bin) as exe:
                home = os.path.dirname(exe)
                self.assertEqual(sorted(os.listdir(home)), ["Mesen", "settings.json"])
                with open(exe, "rb") as f:
                    self.assertEqual(f.read(), b"not really Mesen\n")
                with open(os.path.join(home, "settings.json"), encoding="utf-8") as f:
                    self.assertEqual(json.load(f), mesen_home.HOME_SETTINGS)
            self.assertFalse(os.path.exists(home))
            self.assertEqual(sorted(os.listdir(install)), ["Mesen", "Saves", "settings.json"])

    def test_home_is_removed_when_the_run_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_bin = _fake_mesen_install(tmp)
            with self.assertRaises(RuntimeError):
                with mesen_home.isolated_mesen(fake_bin) as exe:
                    home = os.path.dirname(exe)
                    raise RuntimeError("Mesen crashed")
            self.assertFalse(os.path.exists(home))

    def test_missing_executable_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(FileNotFoundError):
                mesen_home.make_home(os.path.join(tmp, "no-such-Mesen"))

    def test_mesen_start_option(self):
        self.assertIsNone(mesen_trace.parse_mesen_start(None))
        self.assertIsNone(mesen_trace.parse_mesen_start(""))
        self.assertIsNone(mesen_trace.parse_mesen_start("mesen"))
        self.assertEqual(mesen_trace.parse_mesen_start("ratnes"), (24, 8, 8, 1016))
        self.assertEqual(mesen_trace.parse_mesen_start("21/7"), (21, 7))
        self.assertEqual(mesen_trace.parse_mesen_start("21/7/8/427"), (21, 7, 8, 427))
        for bad in ("21", "21/x", "400/7", "-1/7", "21/7/8", "21/7/0/427", "21/7/9/427", "21/7/8/x"):
            with self.assertRaises(ValueError):
                mesen_trace.parse_mesen_start(bad)
        self.assertEqual(mesen_trace.mesen_start_env((25, 8, 8, 1016)), "25/8/8/1016")
        self.assertEqual(mesen_trace.mesen_start_env((19, 8)), "19/8")
        self.assertEqual(mesen_trace.mesen_start_env(None), "")

    def test_mesen_start_reaches_the_script(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_bin = _fake_mesen_install(tmp)
            rom_path, pad_path = _demo_rom_and_pad(tmp)
            starts = []

            def fake_run(cmd, env=None, capture_output=False, text=False, timeout=None):
                starts.append(env["RATNES_MESEN_START"])
                with open(env["RATNES_TRACE_OUT"], "wb") as f:
                    f.write(b"\x00" * (3 * common.RAM_SIZE))
                return mock.Mock(returncode=0, stdout="", stderr="")

            with mock.patch.object(mesen_trace.subprocess, "run", side_effect=fake_run):
                meta = mesen_trace.run_trace(
                    mesen_bin=fake_bin, rom_spec=rom_path, pad_path=pad_path,
                    out_prefix=os.path.join(tmp, "s"), timeout=60, mesen_start="ratnes",
                )
            self.assertEqual(starts, ["24/8/8/1016"])
            self.assertEqual(meta["power_on"]["mesen_start"], "24/8/8/1016")

    def test_real_mesen_battery_save_does_not_reach_the_next_run(self):
        """Live check of the round-1 fault (skips without Mesen): a battery
        cartridge copies $6000 to $00 and then writes $42 to $6000. Run twice
        under the same file name, both runs must read $00 from empty save RAM."""
        mesen_bin = common.env_path("RATNES_REF_MESEN", common.DEFAULT_REF_MESEN)
        if not os.path.isfile(mesen_bin):
            self.skipTest("Mesen 2.1.1 not installed (set RATNES_REF_MESEN)")
        code = bytes([
            0x78, 0xD8,              # SEI; CLD
            0xAD, 0x00, 0x60,        # LDA $6000
            0x85, 0x00,              # STA $00
            0xA9, 0x42,              # LDA #$42
            0x8D, 0x00, 0x60,        # STA $6000
            0x4C, 0x0C, 0x80,        # loop: JMP loop
        ])
        prg = bytearray(code + b"\xEA" * (16384 - len(code)))
        prg[0x3FFA:0x4000] = bytes([0x00, 0x80, 0x00, 0x80, 0x00, 0x80])
        with tempfile.TemporaryDirectory() as tmp:
            rom_path = os.path.join(tmp, "battery.nes")
            with open(rom_path, "wb") as f:
                f.write(ines(bytes(prg), mapper=0, flags6=0x02))
            pad_path = os.path.join(tmp, "idle.pad")
            common.write_pad_file(
                pad_path, common.PadFile(headers={}, frames=[common.PadFrame(0, 0)] * 4)
            )
            seen = []
            for k in range(2):
                prefix = os.path.join(tmp, f"run{k}")
                mesen_trace.run_trace(mesen_bin, rom_path, pad_path, prefix, timeout=60)
                raw, _ = common.read_ramtrace(prefix)
                seen.append(raw[-common.RAM_SIZE])
            self.assertEqual(seen, [0x00, 0x00])


class TestMesenResetLead(unittest.TestCase):
    """A pad reset reaches Mesen through emu.reset(). Mesen 2.1.1 latches the request
    at the next input poll and resets at the end of that frame (scanline 240), then
    fires one more input poll at the top of the picture. trace.lua must not count
    that poll as a frame. `reset_lead` requests the reset that many frames early."""

    def test_reset_lead_reaches_the_script(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_bin = _fake_mesen_install(tmp)
            rom_path, pad_path = _demo_rom_and_pad(tmp)
            leads = []

            def fake_run(cmd, env=None, capture_output=False, text=False, timeout=None):
                leads.append(env["RATNES_MESEN_RESET_LEAD"])
                with open(env["RATNES_TRACE_OUT"], "wb") as f:
                    f.write(b"\x00" * (3 * common.RAM_SIZE))
                return mock.Mock(returncode=0, stdout="", stderr="")

            with mock.patch.object(mesen_trace.subprocess, "run", side_effect=fake_run):
                meta = mesen_trace.run_trace(
                    mesen_bin=fake_bin, rom_spec=rom_path, pad_path=pad_path,
                    out_prefix=os.path.join(tmp, "s"), timeout=60,
                )
                mesen_trace.run_trace(
                    mesen_bin=fake_bin, rom_spec=rom_path, pad_path=pad_path,
                    out_prefix=os.path.join(tmp, "s0"), timeout=60, reset_lead=0,
                )
                with self.assertRaises(ValueError):
                    mesen_trace.run_trace(
                        mesen_bin=fake_bin, rom_spec=rom_path, pad_path=pad_path,
                        out_prefix=os.path.join(tmp, "s2"), timeout=60, reset_lead=-1,
                    )
                pad, _ = common.read_pad_file(pad_path)
                bk2_pad = os.path.join(tmp, "bk2.pad")
                common.write_pad_file(bk2_pad, common.PadFile(headers={"format": "bk2"}, frames=pad.frames))
                meta_bk2 = mesen_trace.run_trace(
                    mesen_bin=fake_bin, rom_spec=rom_path, pad_path=bk2_pad,
                    out_prefix=os.path.join(tmp, "s3"), timeout=60,
                )
            # By default Mesen resets where the movie's emulator does: at the end of the
            # frame before an .fm2 reset line (FCEUX), at the end of a .bk2 reset line's own
            # frame (BizHawk).
            self.assertEqual(leads, ["2", "0", "1"])
            self.assertEqual(meta["power_on"]["mesen_reset_lead"], 2)
            self.assertEqual(meta_bk2["power_on"]["mesen_reset_lead"], 1)

    def test_reset_wiring_sets_mesen_ppu_reset(self):
        """front-loader (NES-001) lets Mesen's reset restart the PPU; ignored keeps it
        running, as on a Famicom or an NES-101."""
        with tempfile.TemporaryDirectory() as tmp:
            fake_bin = _fake_mesen_install(tmp)
            rom_path, pad_path = _demo_rom_and_pad(tmp)
            flags = []

            def fake_run(cmd, env=None, capture_output=False, text=False, timeout=None):
                flags.append([c for c in cmd if c.startswith("--nes.disablePpuReset=")])
                with open(env["RATNES_TRACE_OUT"], "wb") as f:
                    f.write(b"\x00" * (3 * common.RAM_SIZE))
                return mock.Mock(returncode=0, stdout="", stderr="")

            with mock.patch.object(mesen_trace.subprocess, "run", side_effect=fake_run):
                metas = [
                    mesen_trace.run_trace(
                        mesen_bin=fake_bin, rom_spec=rom_path, pad_path=pad_path,
                        out_prefix=os.path.join(tmp, f"w{i}"), timeout=60, **kw,
                    )
                    for i, kw in enumerate(({}, {"reset_wiring": "ignored"}))
                ]
                with self.assertRaises(ValueError):
                    mesen_trace.run_trace(
                        mesen_bin=fake_bin, rom_spec=rom_path, pad_path=pad_path,
                        out_prefix=os.path.join(tmp, "bad"), timeout=60, reset_wiring="famicom",
                    )
            self.assertEqual(flags, [["--nes.disablePpuReset=false"], ["--nes.disablePpuReset=true"]])
            self.assertEqual([m["power_on"]["reset_wiring"] for m in metas], ["front-loader", "ignored"])

    def test_real_mesen_applies_a_reset_one_frame_after_the_request(self):
        """Live check (skips without Mesen): the reset handler increments $01, which a
        reset leaves alone. With the reset on pad line 4, the first sample showing the
        second pass through the handler is frame 5 at lead 0, frame 4 at lead 1 and
        frame 3 at lead 2, and the reset adds no sample (before the fix, lead 0 showed
        it at frame 6, because the reset's extra poll was sampled and took a pad line)."""
        mesen_bin = common.env_path("RATNES_REF_MESEN", common.DEFAULT_REF_MESEN)
        if not os.path.isfile(mesen_bin):
            self.skipTest("Mesen 2.1.1 not installed (set RATNES_REF_MESEN)")
        with tempfile.TemporaryDirectory() as tmp:
            rom_path = os.path.join(tmp, "reset.nes")
            with open(rom_path, "wb") as f:
                f.write(_reset_counter_rom())
            frames = [common.PadFrame(0, 0)] * 8
            frames[4] = common.PadFrame(0, 0, True)
            pad_path = os.path.join(tmp, "reset.pad")
            common.write_pad_file(pad_path, common.PadFile(headers={}, frames=frames))
            first = {}
            for lead in (0, 1, 2):
                prefix = os.path.join(tmp, f"lead{lead}")
                mesen_trace.run_trace(mesen_bin, rom_path, pad_path, prefix, timeout=60,
                                      reset_lead=lead)
                raw, _ = common.read_ramtrace(prefix)
                counts = [raw[k * common.RAM_SIZE + 1] for k in range(8)]
                self.assertEqual(counts[0], 1)
                first[lead] = counts.index(2)
            self.assertEqual(first, {0: 5, 1: 4, 2: 3})

            # A reset on line 2 at lead 2 is requested before the first poll; one on
            # line 1 cannot be requested in time and is counted, not dropped silently.
            for line, want_first, want_early in ((2, 1, "0"), (1, None, "1")):
                frames = [common.PadFrame(0, 0)] * 8
                frames[line] = common.PadFrame(0, 0, True)
                common.write_pad_file(pad_path, common.PadFile(headers={}, frames=frames))
                prefix = os.path.join(tmp, f"early{line}")
                meta = mesen_trace.run_trace(mesen_bin, rom_path, pad_path, prefix, timeout=60,
                                             reset_lead=2)
                raw, _ = common.read_ramtrace(prefix)
                counts = [raw[k * common.RAM_SIZE + 1] for k in range(8)]
                self.assertEqual(counts.index(2) if 2 in counts else None, want_first)
                self.assertEqual(meta["mesen_log"]["resets_too_early"], want_early)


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
