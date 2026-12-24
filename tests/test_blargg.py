"""Blargg cartridge-RAM test runner: synthetic CLI checks and the ratcheted
nes-test-roms expectation table in tests/expected/blargg.txt."""
from concurrent.futures import ThreadPoolExecutor
import os
import re
import tempfile
import unittest

import blargg_matrix
from harness import ines, need, ratnes

VALID_OUTCOME = re.compile(r"^(pass|fail [0-9A-F]{2}|timeout|unsupported|crash|unreadable)$")


def _write_bytes(buf, addr, data):
    for offset, byte in enumerate(data):
        target = addr + offset
        buf.extend((0xA9, byte, 0x8D, target & 0xFF, (target >> 8) & 0xFF))


def _stub_rom(code):
    prg = bytearray(b"\xEA" * 16384)
    prg[:len(code)] = code
    prg[0x3FFC] = 0x00
    prg[0x3FFD] = 0x80
    return ines(prg)


def _status_rom(status, text=b""):
    code = bytearray()
    # Set status to $80 before writing the signature so the harness does not
    # observe the power-on $00 as a completed pass.
    _write_bytes(code, 0x6000, [0x80])
    _write_bytes(code, 0x6001, [0xDE, 0xB0, 0x61])
    if text:
        _write_bytes(code, 0x6004, list(text) + [0x00])
    _write_bytes(code, 0x6000, [status])
    loop_addr = 0x8000 + len(code)
    code.extend((0x4C, loop_addr & 0xFF, (loop_addr >> 8) & 0xFF))
    return _stub_rom(code)


def _reset_81_rom():
    """Writes signature and $81 on first boot, then passes with 'OK' after reset."""
    code = bytearray()
    _write_bytes(code, 0x6000, [0x80])
    _write_bytes(code, 0x6001, [0xDE, 0xB0, 0x61])
    code.extend((0xA5, 0x00))        # LDA $00
    code.extend((0xC9, 0xA5))        # CMP #$A5
    beq_pos = len(code)
    code.extend((0xF0, 0x00))        # BEQ after_reset (patched below)
    # First boot: mark zero-page $00 = $A5, request reset ($81), spin.
    code.extend((0xA9, 0xA5, 0x85, 0x00))
    _write_bytes(code, 0x6000, [0x81])
    spin1 = 0x8000 + len(code)
    code.extend((0x4C, spin1 & 0xFF, (spin1 >> 8) & 0xFF))
    # After reset: write "OK\0" and status $00, spin.
    after_reset = len(code)
    code[beq_pos + 1] = after_reset - (beq_pos + 2)
    _write_bytes(code, 0x6004, list(b"OK\x00"))
    _write_bytes(code, 0x6000, [0x00])
    spin2 = 0x8000 + len(code)
    code.extend((0x4C, spin2 & 0xFF, (spin2 >> 8) & 0xFF))
    return _stub_rom(code)


def _late_result_rom():
    """Passes after some frames, and has another text a few cycles after its result."""
    code = bytearray()
    _write_bytes(code, 0x6000, [0x80])
    _write_bytes(code, 0x6001, [0xDE, 0xB0, 0x61])
    _write_bytes(code, 0x6004, b"before\x00")
    code.extend((0xA2, 0x60, 0xA0, 0x00))              # LDX #$60, LDY #0
    code.extend((0x88, 0xD0, 0xFD, 0xCA, 0xD0, 0xFA))  # DEY, BNE, DEX, BNE: about four frames
    _write_bytes(code, 0x6000, [0x00])
    _write_bytes(code, 0x6004, b"after\x00")
    spin = 0x8000 + len(code)
    code.extend((0x4C, spin & 0xFF, spin >> 8))
    return _stub_rom(code)


def _counting_reset_rom():
    """Asks for a reset, and counts turns of 8 cycles until it comes. The text is the count in four
    characters, each 40h and four bits."""
    code = bytearray()
    _write_bytes(code, 0x6000, [0x80])
    _write_bytes(code, 0x6001, [0xDE, 0xB0, 0x61])
    code.extend((0xA5, 0x00, 0xC9, 0xA5, 0xF0, 0x00))  # LDA $00, CMP #$A5, BEQ after_reset
    branch = len(code)
    _write_bytes(code, 0x0002, [0x00, 0x00])
    _write_bytes(code, 0x0000, [0xA5])
    _write_bytes(code, 0x6000, [0x81])
    count = 0x8000 + len(code)
    code.extend((0xE6, 0x02, 0xD0, 0xFC, 0xE6, 0x03))  # INC $02, BNE count, INC $03
    code.extend((0x4C, count & 0xFF, count >> 8))
    code[branch - 1] = len(code) - branch
    for place, (cell, high) in enumerate(((3, True), (3, False), (2, True), (2, False))):
        code.extend((0xA5, cell))
        code.extend((0x4A,) * 4 if high else (0x29, 0x0F))  # LSR A four times, or AND #$0F
        code.extend((0x09, 0x40, 0x8D, 0x04 + place, 0x60))  # ORA #$40, STA $6004 and on
    _write_bytes(code, 0x6008, [0x00])
    _write_bytes(code, 0x6000, [0x00])
    spin = 0x8000 + len(code)
    code.extend((0x4C, spin & 0xFF, spin >> 8))
    return _stub_rom(code)


class BlarggCli(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def rom(self, image, name="test.nes"):
        path = os.path.join(self.dir.name, name)
        with open(path, "wb") as out:
            out.write(image)
        return path

    def test_pass_prints_status_00_and_text_exit_0(self):
        done = ratnes("run", self.rom(_status_rom(0x00, b"Passed")), "--blargg", "--cycles", 50000)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.decode(), "status: 00\nPassed\n")

    def test_fail_prints_status_nn_and_text_exit_1(self):
        done = ratnes("run", self.rom(_status_rom(0x0A, b"Failed #10")), "--blargg", "--cycles", 50000)
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertEqual(done.stdout.decode(), "status: 0A\nFailed #10\n")

    def test_reset_request_81_resets_console_and_continues(self):
        done = ratnes("run", self.rom(_reset_81_rom()), "--blargg", "--cycles", 1_000_000)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.decode(), "status: 00\nOK\n")

    def test_timeout_with_signature_exits_2(self):
        done = ratnes("run", self.rom(_status_rom(0x80, b"Running...")), "--blargg", "--cycles", 5000)
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertEqual(done.stdout.decode(), "status: timeout\nRunning...\n")

    def test_no_signature_exits_2(self):
        done = ratnes("run", self.rom(ines(b"")), "--blargg", "--cycles", 5000)
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertEqual(done.stdout.decode(), "status: no-signature\n")

    def test_a_result_counts_from_the_cycle_that_writes_it(self):
        done = ratnes("run", self.rom(_late_result_rom()), "--blargg")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.decode(), "status: 00\nbefore\n")

    def test_the_reset_comes_a_fixed_time_after_the_wish(self):
        # 150 ms are 268,466 cycles: 82A5h turns of 8 cycles, and 7 more in each 256th of them.
        done = ratnes("run", self.rom(_counting_reset_rom()), "--blargg")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.decode(), "status: 00\nHBJE\n")

    def test_unsupported_board_exits_3(self):
        done = ratnes("run", self.rom(ines(b"", mapper=98)), "--blargg", "--cycles", 5000)
        self.assertEqual(done.returncode, 3, done.stderr)
        self.assertEqual(done.stdout.decode(), "status: unsupported\n")

    def test_default_cycle_limit_works_without_cycles_flag(self):
        done = ratnes("run", self.rom(_status_rom(0x00, b"OK")), "--blargg")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.decode(), "status: 00\nOK\n")

    def test_markdown_table_counts_expected_and_screen(self):
        table = blargg_matrix.format_markdown(
            [("a/one.nes", "pass"), ("a/two.nes", "fail 02"), ("b/three.nes", "timeout"), ("c/four.nes", "unsupported")],
            ["a/screen.nes"],
        )
        self.assertIn("| `a` | 3 | 1 | 1 | 0 | 1 | 0 |", table)
        self.assertIn("| `b` | 1 | 0 | 0 | 1 | 0 | 0 |", table)
        self.assertIn("| `c` | 1 | 0 | 0 | 0 | 0 | 1 |", table)
        self.assertIn("| **Total** | **5** | **1** | **1** | **1** | **1** | **1** |", table)


class BlarggMatrix(unittest.TestCase):
    def test_expected_file_is_sorted_and_well_formed(self):
        entries = blargg_matrix.load_expected()
        self.assertTrue(entries, "tests/expected/blargg.txt is empty")
        rels = [rel for rel, _ in entries]
        self.assertEqual(rels, sorted(rels), "tests/expected/blargg.txt must be sorted")
        for rel, outcome in entries:
            with self.subTest(rom=rel):
                self.assertRegex(outcome, VALID_OUTCOME)

    def test_screen_file_is_sorted(self):
        screen = blargg_matrix.load_screen()
        self.assertEqual(screen, sorted(screen), "tests/expected/screen.txt must be sorted")

    def test_rom_outcomes_match_expected(self):
        entries = blargg_matrix.load_expected()
        # RATNES_BLARGG_ONLY=apu_test,cpu_reset runs only the ROMs whose paths
        # start with one of those, for a quick check while working on one part.
        only = [part for part in os.environ.get("RATNES_BLARGG_ONLY", "").split(",") if part]
        if only:
            entries = [entry for entry in entries if any(entry[0].startswith(part) for part in only)]
        jobs = []
        for rel, want in entries:
            path = need(self, "nes-test-roms", *rel.split("/"))
            cycles = (
                blargg_matrix.DEFAULT_TIMEOUT_CYCLES
                if want == "timeout"
                else blargg_matrix.DEFAULT_CYCLES
            )
            jobs.append((rel, path, want, cycles))

        workers = min(2, os.cpu_count() or 1)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(
                pool.map(
                    lambda job: (
                        job[0],
                        job[2],
                        blargg_matrix.run_rom(
                            job[1],
                            job[3],
                            extra_args=blargg_matrix.args_for(job[0]),
                        ),
                    ),
                    jobs,
                )
            )

        for rel, want, res in results:
            with self.subTest(rom=rel):
                got = res["outcome"]
                detail = res["body"] or res["stderr"]
                self.assertEqual(got, want, f"{rel}: expected {want!r}, got {got!r}\n{detail}")


if __name__ == "__main__":
    unittest.main()
