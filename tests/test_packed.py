"""RLFT packed storage is untrusted. Exercise the same public claim checker."""
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools.liftcheck.pack import pack
import test_liftcheck as lift
from test_witness import expected_lower, gated_cert, gated_game


def invoke(rom, meta, pages, *opts):
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "records.rblk"
        path.write_bytes(pages)
        return lift.run_liftcheck(rom, meta, ["--blocks", str(path), *opts])


def change(data, n, fmt, v):
    copy = bytearray(data)
    struct.pack_into(fmt, copy, n, v)
    return bytes(copy)


def counter(records, value=0):
    # The first member sees zero at all these addresses on power-up.
    root = lift.power_on_member(h=3, targets=[1])
    if records > 2:
        root["ram"].extend((i, 0, 0x3F) for i in range(2, records - 1))
        root["ram"].append((records - 1, value, 0x3F))
    members = [
        root,
        lift.nmi_entry_member(h=2, count_val=0, targets=[2]),
        lift.nmi_entry_member(h=1, count_val=1, targets=[3]),
        lift.all_states_member(),
    ]
    return lift.pack_cert(3, [(1, 1, 255)], members)


class PackedTests(unittest.TestCase):
    def refuse(self, meta, pages, *opts):
        r = invoke(gated_game(), meta, pages, *opts)
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertNotIn("accepted ", r.stdout)
        self.assertIn("rejected:", r.stderr)

    def test_identical_claim_and_binding(self):
        rom, raw = gated_game(), gated_cert()
        meta, pages = pack(raw)
        opts = ["--expect-bound", "2", "--expect-flags", "3",
                "--expect-prg-len", "16384", "--expect-goals", "0001&FF=01"]
        a = lift.run_liftcheck(rom, raw, opts)
        b = invoke(rom, meta, pages, *opts)
        self.assertEqual(a.returncode, 0, a.stderr)
        self.assertEqual(b.returncode, 0, b.stderr)
        self.assertEqual(a.stdout, b.stdout)
        self.assertEqual(b.stdout.strip(), expected_lower())
        n, k = struct.unpack_from("<II", pages, 8)
        self.assertLess(k, n)
        self.assertEqual(struct.unpack_from("<I", meta, 32)[0], 0)
        self.assertNotEqual(lift.run_liftcheck(rom, meta).returncode, 0)
        self.refuse(meta, pages, "--expect-bound", "3")
        self.refuse(meta, pages, "--expect-goals", "0001&FF=00")
        self.refuse(meta, pages, "--blocks", "duplicate")
        self.refuse(raw, pages)
        self.refuse(change(meta, 8, "<I", 3), pages)
        self.refuse(change(meta, 66, "B", 0), pages)

    def test_boundaries_and_last_record(self):
        rom = lift.counter_rom(n=3)
        for n in (2, 31, 32, 33, 63, 64, 65, 2048):
            with self.subTest(n=n):
                raw = counter(n)
                a = lift.run_liftcheck(rom, raw)
                b = invoke(rom, *pack(raw))
                self.assertEqual(a.returncode, 0, a.stderr)
                self.assertEqual((b.returncode, b.stdout), (0, a.stdout), b.stderr)
                if n > 2:
                    bad = counter(n, 1)
                    self.assertNotEqual(lift.run_liftcheck(rom, bad).returncode, 0)
                    self.assertNotEqual(invoke(rom, *pack(bad)).returncode, 0)

    def test_sidecar_validation(self):
        meta, pages = pack(gated_cert())
        n, k = struct.unpack_from("<II", pages, 8)
        for wrong in (b"", pages[:15], pages[:-1], pages + b"\0", pages[1:]):
            self.refuse(meta, wrong)
        for p, v in [(0, 0), (4, 2), (6, 4), (7, 1)]:
            self.refuse(meta, change(pages, p, "B", v))
        for p, v in [(8, 0), (8, 0xffffffff), (12, 0), (12, n+1),
                     (16, k), (16 + 4*(n-1), 0xffffffff)]:
            self.refuse(meta, change(pages, p, "<I", v))
        # Change a validated block without changing any directory IDs.
        a = 16 + 4*n
        first = a + 128*struct.unpack_from("<I", pages, 16)[0]
        for fmt, offset, v in [("<H", 0, 2048), ("B", 2, 1), ("B", 3, 0),
                               ("<I", 0, 0), ("<I", 4, 0xff000000),
                               ("<I", 124, 0x01020000)]:
            self.refuse(meta, change(pages, first+offset, fmt, v))
        # A valid address range may still refer to padding, or
        # the same records in the wrong order.
        member = 64 + 4
        for offset in (2, 31, n*32-1, 0xffffffff):
            self.refuse(change(meta, member+36, "<I", offset), pages)

    def test_virtual_offsets_need_not_be_aligned(self):
        # Place each slice across a block boundary starting at slot 31.
        # Share one virtual slice for every repeated set of records.
        raw = gated_cert()
        meta, pages = pack(raw)
        n, k = struct.unpack_from("<II", pages, 8)
        data = pages[16+4*n:]
        blocks = bytearray()
        for j in range(k):
            blocks += bytes(124) + data[128*j:128*j+20] + bytes(112)
        new = struct.pack("<4sHBBII", b"RBLK", 1, 5, 0, k*2, k*2)
        new += b"".join(struct.pack("<I", i) for i in range(k*2)) + blocks
        for j in range(4):
            p = 68 + j*56 + 36
            start, width = struct.unpack_from("<IH", meta, p)
            if width:
                self.assertIn(width, (2, 5))
                key = struct.unpack_from("<I", pages, 16+4*(start//32))[0]
                struct.pack_into("<I", meta, p, key*64+31)
            else:
                struct.pack_into("<I", meta, p, 0)
        r = invoke(gated_game(), meta, new)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), expected_lower())
        self.refuse(meta, change(new, 16, "<I", 1))

    def test_packer_errors_and_exclusive_outputs(self):
        raw = gated_cert()
        for bad in (b"", raw[:63], raw[:-1], raw+b"\0",
                    change(raw, 68+36, "<I", 0xffffffff)):
            with self.assertRaises(ValueError):
                pack(bad)
        with tempfile.TemporaryDirectory() as td:
            src, meta, blocks = [Path(td) / f for f in ("input", "header", "pages")]
            src.write_bytes(raw)
            exe = Path(__file__).resolve().parents[1] / "tools/liftcheck/pack.py"
            cmd = [sys.executable, "-B", exe, src, meta, blocks]
            blocks.write_bytes(b"do not overwrite")
            r = subprocess.run(cmd, capture_output=True, timeout=10)
            self.assertNotEqual(r.returncode, 0)
            self.assertEqual(blocks.read_bytes(), b"do not overwrite")
            self.assertFalse(meta.exists())
            blocks.unlink()
            subprocess.run(cmd, check=True, capture_output=True, timeout=10)
            self.assertEqual((meta.read_bytes(), blocks.read_bytes()), pack(raw))
            self.assertEqual(src.read_bytes(), raw)
