"""Unit tests for tools/compare/tracediff (synthetic logs, no ROMs or builder needed)."""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tools.compare import common
from tools.compare.tracediff import (
    align_streams,
    compare_streams,
    iter_trace,
    parse_trace_line,
    ppu_total_dots,
)
from tools.compare.tracediff.align import alignment_covers_dot_offset, ppu_dot_diff
from tools.compare.tracediff.opcodes import classify_bus_region, effective_addr, format_insn
from tools.compare.tracediff import blocks
from tools.compare.tracediff.parser import TraceRecord
from tools.compare.tracediff import runner as td_runner
from tools.compare.tracediff.runner import make_rnm_movie, read_rom_vectors


def _fmt(
    pc: int,
    a: int = 0,
    x: int = 0,
    y: int = 0,
    p: int = 0x24,
    sp: int = 0xFD,
    sl: int = 0,
    dot: int = 21,
    cyc: int = 7,
    extra: str = "",
) -> str:
    line = (
        f"{pc:04X}  A:{a:02X} X:{x:02X} Y:{y:02X} P:{p:02X} "
        f"SP:{sp:02X} PPU:{sl:3d},{dot:3d} CYC:{cyc}"
    )
    if extra:
        line += f"  {extra}"
    return line


def _advance_ppu(sl: int, dot: int, dots: int, region: str = "ntsc") -> tuple[int, int]:
    total = ppu_total_dots(region)
    pos = (sl * 341 + dot + dots) % total
    return pos // 341, pos % 341


class ParserTests(unittest.TestCase):
    def test_parse_basic_and_metadata(self):
        rec = parse_trace_line(
            "C000  A:0A X:FF Y:01 P:24 SP:FD PPU:  0, 21 CYC:7  OP:AD,02,20  RD:2002=80  INT:NMI  FRM:3"
        )
        assert rec is not None
        self.assertEqual(rec.pc, 0xC000)
        self.assertEqual((rec.a, rec.x, rec.y, rec.p, rec.sp), (0x0A, 0xFF, 0x01, 0x24, 0xFD))
        self.assertEqual((rec.scanline, rec.dot, rec.cyc), (0, 21, 7))
        self.assertEqual(rec.ops, (0xAD, 0x02, 0x20))
        self.assertEqual(rec.reads, ((0x2002, 0x80),))
        self.assertEqual(rec.interrupt, "NMI")
        self.assertEqual(rec.frame, 3)

    def test_ignores_non_trace_lines(self):
        self.assertIsNone(parse_trace_line(""))
        self.assertIsNone(parse_trace_line("hash frame=1 cycles=29781 sha256=abc"))


class AlignerTests(unittest.TestCase):
    def test_ppu_dot_diff_wraparound(self):
        self.assertEqual(ppu_dot_diff(261, 340, 0, 2, "ntsc"), 3)
        self.assertEqual(ppu_dot_diff(0, 2, 261, 340, "ntsc"), -3)
        self.assertEqual(ppu_dot_diff(311, 340, 0, 1, "pal"), 2)

    def test_align_constant_offsets_and_p_unused_bit(self):
        a = [parse_trace_line(_fmt(0x8000 + i, p=0x24, sl=0, dot=21 + i * 6, cyc=7 + i * 2)) for i in range(10)]
        b = [parse_trace_line(_fmt(0x8000 + i, p=0x04, sl=0, dot=25 + i * 6, cyc=10 + i * 2)) for i in range(10)]
        al = align_streams(a, b, region="ntsc", window=10)
        self.assertEqual(al.cyc_offset, 3)
        self.assertEqual(al.dot_offset, 4)
        self.assertTrue(al.cyc_offset_consistent)
        self.assertTrue(al.dot_offset_consistent)
        self.assertEqual(al.p_bits_differ_mask, 0x20)

    def test_alignment_covers_note(self):
        ok, _ = alignment_covers_dot_offset(0, "ntsc")
        self.assertTrue(ok)
        ok, msg = alignment_covers_dot_offset(4, "ntsc")
        self.assertFalse(ok)
        self.assertIn("master clocks", msg)


class OpcodeTests(unittest.TestCase):
    def test_format_and_effective_addr(self):
        self.assertEqual(format_insn((0xAD, 0x02, 0x20), 0x8000), "LDA $2002")
        self.assertEqual(effective_addr((0xAD, 0x02, 0x20), 0, 0), 0x2002)
        self.assertEqual(effective_addr((0xBD, 0xF0, 0x20), 0x10, 0), 0x2100)
        self.assertEqual(format_insn((0xD0, 0xFA), 0x8004), "BNE $8000")
        self.assertEqual(classify_bus_region(0x2002), "PPUSTATUS($2002)")
        self.assertEqual(classify_bus_region(0x4016), "JOY1($4016)")
        self.assertIn("open-bus", classify_bus_region(0x5000))


class ClassifierTests(unittest.TestCase):
    def test_identical_zero_offset(self):
        lines = [_fmt(0x8000 + i, p=0x24, sl=0, dot=21 + i * 6, cyc=7 + i * 2) for i in range(20)]
        res = compare_streams(iter_trace(lines), iter_trace(lines))
        self.assertEqual(res.classification, "identical")
        self.assertIsNone(res.index)

    def test_constant_offset_with_wraparound(self):
        la, lb = [], []
        cyc_a, sl_a, dot_a = 7, 261, 330
        for i in range(30):
            sl_b, dot_b = _advance_ppu(sl_a, dot_a, 4)
            la.append(_fmt(0x8000 + i, p=0x24, sl=sl_a, dot=dot_a, cyc=cyc_a))
            lb.append(_fmt(0x8000 + i, p=0x04, sl=sl_b, dot=dot_b, cyc=cyc_a + 1))
            cyc_a += 2
            sl_a, dot_a = _advance_ppu(sl_a, dot_a, 6)
        res = compare_streams(iter_trace(la), iter_trace(lb), region="ntsc", align_window=10)
        self.assertEqual(res.classification, "constant_offset")
        self.assertEqual(res.details["cyc_offset"], 1)
        self.assertEqual(res.details["dot_offset"], 4)
        self.assertFalse(res.details["ratnes_alignment_covers"])

    def test_bus_read_ppustatus(self):
        la = [
            _fmt(0x8000, a=0x00, sl=240, dot=330, cyc=100, extra="OP:AD,02,20"),
            _fmt(0x8003, a=0x80, p=0xA4, sl=241, dot=1, cyc=104),
            _fmt(0x8005, a=0x80, p=0xA4, sl=241, dot=7, cyc=106),
        ]
        lb = [
            _fmt(0x8000, a=0x00, p=0x04, sl=240, dot=334, cyc=100, extra="OP:AD,02,20  RD:2002=00"),
            _fmt(0x8003, a=0x00, p=0x06, sl=241, dot=5, cyc=104),
            _fmt(0x8005, a=0x00, p=0x06, sl=241, dot=11, cyc=106),
        ]
        res = compare_streams(iter_trace(la), iter_trace(lb), align_window=1)
        self.assertEqual(res.classification, "bus_read")
        self.assertEqual(res.index, 1)
        br = res.details["bus_read"]
        self.assertEqual(br["addr"], "$2002")
        self.assertEqual(br["bus_region"], "PPUSTATUS($2002)")
        self.assertEqual(br["val_a"], "$80")
        self.assertEqual(br["val_b"], "$00")

    def test_bus_read_ppudata_without_rd_hint(self):
        la = [
            _fmt(0x8000, a=0x00, sl=10, dot=10, cyc=100, extra="OP:AD,07,20"),
            _fmt(0x8003, a=0xAA, p=0xA4, sl=10, dot=22, cyc=104),
        ]
        lb = [
            _fmt(0x8000, a=0x00, p=0x04, sl=10, dot=10, cyc=100, extra="OP:AD,07,20"),
            _fmt(0x8003, a=0xBB, p=0x84, sl=10, dot=22, cyc=104),
        ]
        res = compare_streams(iter_trace(la), iter_trace(lb), align_window=1)
        self.assertEqual(res.classification, "bus_read")
        self.assertEqual(res.details["bus_read"]["addr"], "$2007")
        self.assertEqual(res.details["bus_read"]["val_a"], "$AA")
        self.assertEqual(res.details["bus_read"]["val_b"], "$BB")

    def test_interrupt_nmi_arrives_first_on_a(self):
        la = [
            _fmt(0x8000, sp=0xFD, sl=241, dot=0, cyc=100),
            _fmt(0x9000, sp=0xFA, sl=241, dot=21, cyc=107),
            _fmt(0x9001, sp=0xFA, sl=241, dot=27, cyc=109),
        ]
        lb = [
            _fmt(0x8000, sp=0xFD, sl=241, dot=0, cyc=100),
            _fmt(0x8002, sp=0xFD, sl=241, dot=6, cyc=102),
            _fmt(0x9000, sp=0xFA, sl=241, dot=27, cyc=109),
            _fmt(0x9001, sp=0xFA, sl=241, dot=33, cyc=111),
        ]
        res = compare_streams(iter_trace(la), iter_trace(lb), align_window=1, nmi_vec=0x9000)
        self.assertEqual(res.classification, "interrupt")
        self.assertEqual(res.details["interrupt"], "NMI")
        self.assertEqual(res.details["first_side"], "A")
        self.assertEqual(res.details["delta_cycles"], 2)
        self.assertEqual(res.details["delta_dots"], 6)

    def test_interrupt_irq_arrives_first_on_b(self):
        la = [
            _fmt(0x8000, sp=0xFD, sl=100, dot=10, cyc=500),
            _fmt(0x8002, sp=0xFD, sl=100, dot=16, cyc=502),
            _fmt(0xC000, sp=0xFA, sl=100, dot=37, cyc=509),
        ]
        lb = [
            _fmt(0x8000, sp=0xFD, sl=100, dot=10, cyc=500),
            _fmt(0xC000, sp=0xFA, sl=100, dot=31, cyc=507),
        ]
        res = compare_streams(iter_trace(la), iter_trace(lb), align_window=1, irq_vec=0xC000)
        self.assertEqual(res.classification, "interrupt")
        self.assertEqual(res.details["interrupt"], "IRQ")
        self.assertEqual(res.details["first_side"], "B")
        self.assertEqual(res.details["delta_cycles"], -2)

    def test_timing_drift_dma_and_odd_frame_dot(self):
        la = [
            _fmt(0x8000, sl=5, dot=10, cyc=100, extra="OP:8D,14,40"),
            _fmt(0x8003, sl=9, dot=192, cyc=617),
            _fmt(0x8005, sl=9, dot=198, cyc=619),
        ]
        lb = [
            _fmt(0x8000, sl=5, dot=10, cyc=100, extra="OP:8D,14,40"),
            _fmt(0x8003, sl=9, dot=195, cyc=618),
            _fmt(0x8005, sl=9, dot=201, cyc=620),
        ]
        res = compare_streams(iter_trace(la), iter_trace(lb), align_window=1)
        self.assertEqual(res.classification, "timing_drift")
        self.assertEqual(res.details["cyc_delta"], 1)
        self.assertEqual(res.details["dot_delta"], 3)

        # Pure 1-dot PPU drift with matching CPU cycle count.
        la2 = [
            _fmt(0x8000, sl=261, dot=338, cyc=100),
            _fmt(0x8002, sl=0, dot=3, cyc=102),
        ]
        lb2 = [
            _fmt(0x8000, sl=261, dot=338, cyc=100),
            _fmt(0x8002, sl=0, dot=4, cyc=102),
        ]
        res2 = compare_streams(iter_trace(la2), iter_trace(lb2), align_window=1)
        self.assertEqual(res2.classification, "timing_drift")
        self.assertEqual(res2.details["cyc_delta"], 0)
        self.assertEqual(res2.details["dot_delta"], 1)
        self.assertIn("odd-frame", res2.details["hint"])

    def test_length_mismatch(self):
        la = [_fmt(0x8000 + i, cyc=7 + i * 2, dot=21 + i * 6) for i in range(5)]
        lb = la[:3]
        res = compare_streams(iter_trace(la), iter_trace(lb), align_window=3)
        self.assertEqual(res.classification, "length_mismatch")
        self.assertEqual(res.details["ended_first"], "B")

    def test_collapse_dma_stalls(self):
        la = [
            _fmt(0x8000, sl=5, dot=10, cyc=100, extra="OP:8D,14,40"),
            _fmt(0x8003, sl=5, dot=22, cyc=104),
            _fmt(0x8003, sl=5, dot=25, cyc=105),
            _fmt(0x8003, sl=5, dot=28, cyc=106),
            _fmt(0x8004, a=0x01, sl=9, dot=200, cyc=619),
        ]
        lb = [
            _fmt(0x8000, sl=5, dot=10, cyc=100, extra="OP:8D,14,40"),
            _fmt(0x8003, sl=5, dot=22, cyc=104),
            _fmt(0x8004, a=0x01, sl=9, dot=203, cyc=620),
        ]
        res = compare_streams(
            iter_trace(la, collapse_dma_stalls=True),
            iter_trace(lb, collapse_dma_stalls=True),
            align_window=1,
        )
        self.assertEqual(res.classification, "timing_drift")
        self.assertEqual(res.details["cyc_delta"], 1)
        self.assertEqual(res.details["dot_delta"], 3)


class OddFrameSkipTests(unittest.TestCase):
    """A pair that straddles the pre-render line's skipped dot is not a one-dot drift."""

    @staticmethod
    def _stream(lag, skip=True, n=40):
        # 3 dots a cycle, 2 cycles an instruction; NTSC pre-render is 261 (written -1 by
        # Mesen). Positions run across the end of an odd frame with rendering on.
        # A reaches (0, 0) through the skip while B, two dots behind, is at (-1, 338).
        recs, cyc, pos = [], 100, 261 * 341 + 298 - lag
        for i in range(n):
            sl, dot = divmod(pos, 341)
            if sl >= 262:
                sl, dot = divmod(pos - 262 * 341, 341)
            recs.append(TraceRecord(pc=0x8000 + (i % 5), a=i & 0xFF, x=1, y=2, p=0x24, sp=0xFD,
                                    scanline=-1 if sl == 261 else sl, dot=dot, cyc=cyc))
            before = pos
            pos += 6
            # The skip: dot 340 of the pre-render line does not happen.
            if skip and before < 261 * 341 + 340 <= pos:
                pos += 1
            cyc += 2
        return recs

    def test_both_skipping_is_not_a_drift(self):
        res = compare_streams(iter(self._stream(0)), iter(self._stream(2)), region="ntsc", align_window=5)
        self.assertEqual(res.classification, "constant_offset", res.summary)

    def test_one_side_not_skipping_is_still_found(self):
        res = compare_streams(iter(self._stream(0)), iter(self._stream(2, skip=False)), region="ntsc",
                              align_window=5)
        self.assertEqual(res.classification, "timing_drift", res.summary)
        self.assertEqual(res.details["dot_delta"], -1)


class LeadSkewTests(unittest.TestCase):
    """Windows cut at each emulator's own frame boundary may start an instruction apart."""

    @staticmethod
    def _stream(n=60, cyc0=1000, split_at=None):
        recs, cyc = [], cyc0
        for i in range(n):
            pc = 0x8000 + (i % 9) * 2
            if split_at is not None and i >= split_at:
                pc = 0x9000
            recs.append(TraceRecord(pc=pc, a=i & 0xFF, x=1, y=2, p=0x24, sp=0xFD,
                                    scanline=241, dot=(cyc * 3) % 341, cyc=cyc))
            cyc += 2
        return recs

    def test_a_window_one_instruction_early_is_lined_up(self):
        a = self._stream()
        b = [TraceRecord(pc=r.pc, a=r.a, x=r.x, y=r.y, p=r.p, sp=r.sp, scanline=r.scanline,
                         dot=r.dot, cyc=r.cyc + 1) for r in a[1:]]
        res = compare_streams(iter(a), iter(b), region="ntsc", align_window=20)
        self.assertEqual(res.classification, "constant_offset", res.summary)
        self.assertEqual((res.alignment.skip_a, res.alignment.skip_b), (1, 0))
        self.assertEqual(res.alignment.cyc_offset, 1)
        self.assertEqual(res.to_dict()["alignment"]["skip_a"], 1)

    def test_a_split_after_the_skew_is_still_found(self):
        a = self._stream(split_at=40)
        b = self._stream(cyc0=999)
        res = compare_streams(iter(a), iter(b[1:]), region="ntsc", align_window=20)
        self.assertEqual((res.alignment.skip_a, res.alignment.skip_b), (1, 0))
        self.assertNotIn(res.classification, ("identical", "constant_offset"))
        self.assertEqual(res.index, 39)

    def test_windows_on_the_same_instruction_are_not_skewed(self):
        a = self._stream()
        res = compare_streams(iter(a), iter(list(a)), region="ntsc", align_window=20)
        self.assertEqual(res.classification, "identical", res.summary)
        self.assertEqual((res.alignment.skip_a, res.alignment.skip_b), (0, 0))


class BlockDigestTests(unittest.TestCase):
    """tracediff/blocks.py: digests that two emulators' traces of one execution share."""

    @staticmethod
    def _records(n, cyc0=7, p=0x24, stretch_at=None):
        recs, cyc = [], cyc0
        for i in range(n):
            recs.append(TraceRecord(pc=0x8000 + (i % 7), a=i & 0xFF, x=1, y=2, p=p, sp=0xFD,
                                    scanline=0, dot=0, cyc=cyc))
            cyc += 3 if i == stretch_at else 2
        return recs

    def test_digest_ignores_cycle_numbering_and_unused_p_bits(self):
        a = blocks.digest_records(self._records(40), 8)
        self.assertEqual(len(a), 5)
        b = blocks.digest_records(self._records(40, cyc0=8, p=0x04), 8)
        self.assertEqual(a, b)
        self.assertIsNone(blocks.first_differing_block(a, b))
        text = blocks.format_blocks(a)
        self.assertEqual(blocks.parse_blocks(text), a)

    def test_first_differing_block_finds_one_cycle_drift(self):
        a = blocks.digest_records(self._records(40), 8)
        b = blocks.digest_records(self._records(40, stretch_at=20), 8)
        # Instruction 21 starts one cycle late: block 21 // 8 = 2.
        self.assertEqual(blocks.first_differing_block(a, b), (2, 0, 0))

    def test_pc_only_digest_sees_control_flow_not_registers(self):
        a = blocks.digest_records(self._records(40), 8, fields="pc")
        b = blocks.digest_records(self._records(40, stretch_at=20, p=0x05), 8, fields="pc")
        self.assertIsNone(blocks.first_differing_block(a, b))
        moved = self._records(40)
        moved[20] = moved[20]._replace(pc=0x9000)
        self.assertEqual(blocks.first_differing_block(a, blocks.digest_records(moved, 8, fields="pc")), (2, 0, 0))
        with self.assertRaises(ValueError):
            blocks.BlockDigest(8, fields="regs")

    def test_run_mesen_exec_passes_block_output(self):
        hdr = b"NES\x1a\x01\x00\x00\x00" + b"\x00" * 8
        with tempfile.TemporaryDirectory() as tmp:
            rom_path = os.path.join(tmp, "demo.nes")
            with open(rom_path, "wb") as f:
                f.write(hdr + bytes(16384))
            fake_bin = os.path.join(tmp, "install", "Mesen")
            os.makedirs(os.path.dirname(fake_bin))
            with open(fake_bin, "wb") as f:
                f.write(b"not really Mesen\n")
            captured = {}

            def fake_run(cmd, env=None, capture_output=False, text=False, timeout=None):
                captured["out"] = env.get("RATNES_TRACE_BLOCKS_OUT")
                captured["n"] = env.get("RATNES_TRACE_BLOCK_INSNS")
                captured["fields"] = env.get("RATNES_TRACE_BLOCK_FIELDS")
                return mock.Mock(returncode=0, stdout="", stderr="")

            with mock.patch.object(td_runner.subprocess, "run", side_effect=fake_run):
                td_runner.run_mesen_exec(mesen_bin=fake_bin, rom_spec=rom_path, pad_path=None,
                                         frames=5, out_path=os.path.join(tmp, "o.trace"),
                                         blocks_out=os.path.join(tmp, "o.blocks"), block_insns=512)
            self.assertEqual(captured, {"out": os.path.join(tmp, "o.blocks"), "n": "512", "fields": "full"})
            with mock.patch.object(td_runner.subprocess, "run", side_effect=fake_run):
                td_runner.run_mesen_exec(mesen_bin=fake_bin, rom_spec=rom_path, pad_path=None,
                                         frames=5, out_path=os.path.join(tmp, "o.trace"),
                                         blocks_out=os.path.join(tmp, "o.blocks"), block_fields="pc")
            self.assertEqual(captured["fields"], "pc")


class BatchRatnesTests(unittest.TestCase):
    def test_batch_passes_the_movie_region(self):
        # A PAL-header ROM traced as NTSC: `ratnes run` refuses the movie unless --region is
        # given, which left the trace empty.
        import subprocess
        import tarfile
        with tempfile.TemporaryDirectory() as tmp:
            rom_path = os.path.join(tmp, "pal.nes")
            with open(rom_path, "wb") as f:
                f.write(b"NES\x1a\x01\x00\x00\x00\x00\x01" + b"\x00" * 6 + bytes(16384))
            argv_path = os.path.join(tmp, "argv.txt")
            fake = os.path.join(tmp, "ratnes")
            with open(fake, "w") as f:
                f.write("#!/bin/sh\n" f"echo \"$@\" > {argv_path}\n")
            os.chmod(fake, 0o755)
            manifest = os.path.join(tmp, "jobs.json")
            with open(manifest, "w") as f:
                json.dump([{"id": "j", "builder_rom": rom_path, "frames": 2, "region": "ntsc"}], f)
            root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            out = subprocess.run([sys.executable, "-m", "tools.compare.tracediff", "batch-ratnes", manifest,
                                  "--ratnes", fake], cwd=root, capture_output=True, timeout=60)
            self.assertEqual(out.returncode, 0, out.stderr)
            with open(argv_path) as f:
                argv = f.read().split()
            self.assertIn("--region", argv)
            self.assertEqual(argv[argv.index("--region") + 1], "ntsc")
            with tarfile.open(fileobj=io.BytesIO(out.stdout), mode="r:gz") as tf:
                self.assertIn("j.ratnes.trace", tf.getnames())


class RunnerHelperTests(unittest.TestCase):
    def test_make_rnm_movie(self):
        pad = common.PadFile(headers={}, frames=[
            common.PadFrame(pad0=0x08, pad1=0x00, reset=False),
            common.PadFrame(pad0=0x00, pad1=0x01, reset=True),
        ])
        text = make_rnm_movie(pad, region="ntsc", ram_spec="fill:00", alignment=2)
        lines = text.strip().splitlines()
        self.assertEqual(lines[0], "rnm 1")
        self.assertIn("power-on.alignment 2", lines)
        self.assertIn("f . ....T... ........", lines)
        self.assertIn("f r ........ .......A", lines)
        # The same reset, on a cycle of the frame before.
        text = make_rnm_movie(pad, reset_frames=set(), reset_cycles=[(20000, 0x08, 0x00)])
        lines = text.strip().splitlines()
        self.assertIn("f . ........ .......A", lines)
        self.assertEqual(lines[-2:], ["e 20000 r ....T... ........", "e 20001 . ....T... ........"])
        # Where the clocks stand at power-on is in the header only when it was asked for.
        self.assertFalse([line for line in lines if "get-first" in line or "dot-offset" in line])
        lines = make_rnm_movie(pad, get_first=1, dot_offset=2).strip().splitlines()
        self.assertLess(lines.index("power-on.get-first 1"), lines.index("port0 gamepad"))
        self.assertLess(lines.index("power-on.dot-offset 2"), lines.index("port0 gamepad"))

    def test_read_rom_vectors(self):
        prg = bytearray(16384)
        prg[-6:] = bytes([0x34, 0x12, 0x78, 0x56, 0xBC, 0x9A])
        hdr = b"NES\x1a\x01\x00\x00\x00" + b"\x00" * 8
        self.assertEqual(read_rom_vectors(hdr + bytes(prg)), (0x1234, 0x5678, 0x9ABC))

    def test_run_mesen_exec_passes_timeout_flag(self):
        hdr = b"NES\x1a\x01\x00\x00\x00" + b"\x00" * 8
        rom_bytes = hdr + bytes(16384)
        with tempfile.TemporaryDirectory() as tmp:
            rom_path = os.path.join(tmp, "demo.nes")
            with open(rom_path, "wb") as f:
                f.write(rom_bytes)
            out_path = os.path.join(tmp, "out.trace")
            install = os.path.join(tmp, "install")
            os.makedirs(install)
            fake_bin = os.path.join(install, "Mesen")
            with open(fake_bin, "wb") as f:
                f.write(b"not really Mesen\n")
            captured = {}

            def fake_run(cmd, env=None, capture_output=False, text=False, timeout=None):
                captured["cmd"] = list(cmd)
                captured["timeout"] = timeout
                captured["home_files"] = sorted(os.listdir(os.path.dirname(cmd[0])))
                captured["start"] = env["RATNES_MESEN_START"]
                captured["reset_lead"] = env["RATNES_MESEN_RESET_LEAD"]
                captured["ppu_reset"] = [c for c in cmd if c.startswith("--nes.disablePpuReset=")]
                return mock.Mock(returncode=0, stdout="", stderr="")

            with mock.patch.object(td_runner.subprocess, "run", side_effect=fake_run):
                td_runner.run_mesen_exec(
                    mesen_bin=fake_bin,
                    rom_spec=rom_path,
                    pad_path=None,
                    frames=5,
                    out_path=out_path,
                    timeout=450,
                    mesen_start="ratnes",
                    reset_wiring="ignored",
                )

            self.assertEqual(captured["cmd"][1:3], ["--testrunner", "--timeout=450"])
            self.assertEqual(captured["ppu_reset"], ["--nes.disablePpuReset=true"])
            self.assertEqual(captured["timeout"], 480)
            # A new, empty Mesen home per run, removed afterwards (mesen_home.py).
            self.assertNotEqual(os.path.dirname(captured["cmd"][0]), install)
            self.assertEqual(captured["home_files"], ["Mesen", "settings.json"])
            self.assertFalse(os.path.exists(os.path.dirname(captured["cmd"][0])))
            # mesen_trace.py's `ratnes`: where Mesen has to start to run beside ratnes's default.
            self.assertEqual(captured["start"], "24/8/8/1016")
            # Without a pad the lead is mesen_trace.DEFAULT_RESET_LEAD.
            self.assertEqual(captured["reset_lead"], "2")


if __name__ == "__main__":
    unittest.main()
