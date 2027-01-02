"""Tick charge recovery in one-row idle loops, using a synthetic cartridge."""
from dataclasses import replace
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from tests import compact_book
from tests import test_lift_gate as gate
from tools.liftcheck import idle


PC = 0x8014


def compact(book):
    return compact_book.compact(gate.pack_joint(book))


def transform(data, pc=PC):
    output = io.BytesIO()
    patches, report = idle.changes(data, pc)
    idle.emit(data, output, patches)
    return output.getvalue(), report


def add_idle(book, gate_zero):
    """Add a waiting row and the book's original continuation once a tick arrives."""
    side = book.sides[0]
    root = side.contracts[0]
    wait, due = root.row("wait 1"), root.row("due 1")
    short = gate.joint.Contract(wait, root.writes, [replace(due, g=wait.g)], [wait])
    resumed = replace(root, entry=due, rows=[due] + [r for r in root.rows if r is not due])
    side.contracts += [short, resumed]
    gate_zero.rows += [wait, due]
    book.bonds += [(gate.name(0, 1), [1], [gate.name(0, 2)]), (gate.name(0, 2), [2], [gate.name(1)])]
    return short


class IdleTool(gate.ThreeBooks):
    def setUp(self):
        super().setUp()
        self.book = self.books[0]
        self.idle = add_idle(self.book, self.gates[0])

    def test_only_pending_exit_increases_and_later_deltas_rebase(self):
        self.book.per = 120
        low = self.idle.entry.g
        self.idle.exits.extend([replace(self.idle.entry, g=0),
                                replace(self.idle.exits[0], g=low + 1024)])
        self.book.bonds[1][2].extend([gate.name(0, 1), gate.name(0, 2)])
        result, report = transform(compact(self.book))
        self.idle.exits[0].g = low + 120
        self.assertEqual(result, compact(self.book))
        self.assertEqual(report, dict(changed_contracts=1, raised_exits=1, max_increase=120))
        again, report = transform(result)
        self.assertEqual(again, result)
        self.assertEqual(report["raised_exits"], 0)

    def test_entry_alone_does_not_justify_a_tick(self):
        for change in (dict(enabled=0), dict(pending=1), dict(pending=2),
                       dict(pc=PC + 1), dict(wait=1), dict(call=1), dict(g=1)):
            with self.subTest(change=change):
                self.idle.rows = [replace(self.idle.entry, **change)]
                old = compact(self.book)
                self.assertEqual(transform(old)[0], old)

    def test_multiple_rows_and_unbound_contracts_stay_untouched(self):
        self.idle.rows.append(self.idle.entry)
        old = compact(self.book)
        self.assertEqual(transform(old)[0], old)
        self.idle.rows.pop()
        self.book.bonds.pop(1)
        old = compact(self.book)
        self.assertEqual(transform(old)[0], old)

    def test_regular_member_and_nonpending_exit_stay_untouched(self):
        self.book.bonds[1] = (1, [1], [gate.name(0, 2)])
        old = compact(self.book)
        self.assertEqual(transform(old)[0], old)
        self.book.bonds[1] = (gate.name(0, 1), [1], [gate.name(0, 2)])
        self.idle.exits[0].pending = 0
        old = compact(self.book)
        self.assertEqual(transform(old)[0], old)

    def test_bad_listing_and_overflow_are_rejected(self):
        old = compact(self.book)
        for data in (old[:-1], old + b"x"):
            with self.assertRaises(ValueError):
                transform(data)
        self.idle.entry.g = (1 << 32) - 1
        with self.assertRaisesRegex(ValueError, "out of range"):
            transform(compact(self.book))

    def test_nes2_mapper_and_prg_high_bits(self):
        data = bytearray(self.ROM())
        data[7] = 8
        data[8:10] = bytes(2)
        idle.check_jump(io.BytesIO(data), PC)
        for i in (6, 7, 8, 9):
            wrong = data.copy()
            wrong[i] |= 0x10 if i < 8 else 1
            with self.assertRaisesRegex(ValueError, "NROM"):
                idle.check_jump(io.BytesIO(wrong), PC)
        data[6] |= 4
        with_trainer = data[:16] + bytes(512) + data[16:]
        idle.check_jump(io.BytesIO(with_trainer), PC)

    def test_command_checks_cartridge_digest_and_fresh_destination(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            src, dst, rom = (base / suffix for suffix in ("old.rltj", "new.rltj", "game.nes"))
            data = compact(self.book)
            digest = hashlib.sha256(data).hexdigest()
            src.write_bytes(data)
            rom.write_bytes(self.ROM())

            def invoke(pc=PC, expect=digest):
                return subprocess.run([sys.executable, "-B", idle.__file__, src, dst, "--rom", rom,
                                       "--pc", hex(pc), "--expect", expect], capture_output=True, text=True)

            self.assertIn("JMP", invoke(PC + 1).stderr)
            self.assertIn("digest", invoke(expect="0" * 64).stderr)
            self.assertFalse(dst.exists())
            done = invoke()
            self.assertEqual(done.returncode, 0, done.stderr)
            report = json.loads(done.stdout)
            self.assertTrue(report["requires_replay"])
            self.assertEqual(report["raised_exits"], 1)
            self.assertEqual(dst.read_bytes(), transform(data)[0])
            self.assertEqual(report["candidate_sha256"], hashlib.sha256(dst.read_bytes()).hexdigest())
            self.assertIn("already exists", invoke().stderr)


class IdleReplay(gate.ThreeBooks):
    def test_one_tick_is_available_at_the_pending_exit(self):
        short = add_idle(self.books[0], self.gates[0])
        original = compact(self.books[0])
        candidate, report = transform(original)
        self.assertEqual(report["raised_exits"], 1)
        later = [compact(b) for b in self.books[1:]]
        bad = self.run_gates(self.gates, [original] + later)
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn(gate.PRICE, bad.stderr)
        self.accepts(self.run_gates(self.gates, [candidate] + later))
        short.exits[0].g = short.entry.g + 2
        too_much = self.run_gates(self.gates, [compact(self.books[0])] + later)
        self.assertNotEqual(too_much.returncode, 0)
