"""AccuracyCoin runner: parser/decoder checks and the ratcheted results table
in tests/expected/accuracycoin.txt."""
import os
import tempfile
import unittest

import accuracycoin_matrix
from harness import need


class AccuracyCoinHelpers(unittest.TestCase):
    def test_decode_result_variants(self):
        self.assertEqual(accuracycoin_matrix.decode_result(0x00), "not-run")
        self.assertEqual(accuracycoin_matrix.decode_result(0x01), "pass")
        self.assertEqual(accuracycoin_matrix.decode_result(0x05), "pass")
        self.assertEqual(accuracycoin_matrix.decode_result(0x41), "pass")
        self.assertEqual(accuracycoin_matrix.decode_result(0x06), "fail 1")
        self.assertEqual(accuracycoin_matrix.decode_result(0x26), "fail 9")
        self.assertEqual(accuracycoin_matrix.decode_result(0x2A), "fail A")
        self.assertEqual(accuracycoin_matrix.decode_result(0x56), "fail L")
        self.assertEqual(accuracycoin_matrix.decode_result(0xFF), "skipped")
        with self.assertRaises(ValueError):
            accuracycoin_matrix.decode_result(0x03)
        with self.assertRaises(ValueError):
            accuracycoin_matrix.decode_result(0x04)
        with self.assertRaises(ValueError):
            accuracycoin_matrix.decode_result(0x92)

    def test_check_finished_rejects_incomplete_runs(self):
        good = {
            accuracycoin_matrix.ADDR_RUNNING_ALL: 0x00,
            accuracycoin_matrix.ADDR_TEST_TALLY: 147,
            accuracycoin_matrix.ADDR_PASS_TALLY: 116,
            accuracycoin_matrix.ADDR_SKIP_TALLY: 0,
            accuracycoin_matrix.ADDR_NMI_JMP: 0x4C,
            accuracycoin_matrix.ADDR_NMI_LO: 0xBF,
            accuracycoin_matrix.ADDR_NMI_HI: 0xDF,
        }
        self.assertIsNone(accuracycoin_matrix.check_finished(good, 147))
        for addr, bad_val in (
            (accuracycoin_matrix.ADDR_RUNNING_ALL, 0x01),
            (accuracycoin_matrix.ADDR_TEST_TALLY, 146),
            (accuracycoin_matrix.ADDR_NMI_JMP, 0x00),
        ):
            bad = dict(good)
            bad[addr] = bad_val
            self.assertIsNotNone(accuracycoin_matrix.check_finished(bad, 147))

    def test_parse_tests_fails_if_fewer_than_readme(self):
        with tempfile.TemporaryDirectory() as tmp:
            asm = os.path.join(tmp, "AccuracyCoin.asm")
            readme = os.path.join(tmp, "README.md")
            with open(asm, "w", encoding="utf-8") as out:
                out.write(
                    "str_Indirect = $F0\n"
                    "result_A = $0400\n"
                    "TableTable:\n"
                    "\t.word Suite_One\n"
                    "EndTableTable:\n"
                    "Suite_One:\n"
                    '\t.byte "One", $FF\n'
                    '\ttable "Test A", $FF, result_A, TEST_A\n'
                    "\t.byte $FF\n"
                    "PrintTextSpecialStrings:\n"
                    '\t.byte " indirect"\n'
                    "PrintTextSpecOffsets:\n"
                    "\t.byte 0\n"
                    "PrintTextSpecLengths:\n"
                    "\t.byte 9\n"
                )
            with open(readme, "w", encoding="utf-8") as out:
                out.write("This ROM currently has 2 tests.\n")
            with self.assertRaises(ValueError):
                accuracycoin_matrix.parse_tests(asm, readme_path=readme)

    def test_markdown_table_counts_suites(self):
        table = accuracycoin_matrix.format_markdown([
            ("A / one", "pass"),
            ("A / two", "fail 2"),
            ("B / three", "skipped"),
            ("B / four", "not-run"),
        ])
        self.assertIn("| A | 2 | 1 | 1 | 0 |", table)
        self.assertIn("| B | 2 | 0 | 0 | 2 |", table)
        self.assertIn("| **Total** | **4** | **1** | **1** | **2** |", table)

    def test_expected_file_is_sorted_and_well_formed(self):
        entries = accuracycoin_matrix.load_expected()
        self.assertTrue(entries, "tests/expected/accuracycoin.txt is empty")
        keys = [key for key, _ in entries]
        self.assertEqual(keys, sorted(keys), "tests/expected/accuracycoin.txt must be sorted")
        for key, outcome in entries:
            with self.subTest(test=key):
                self.assertIn(" / ", key)
                self.assertRegex(outcome, accuracycoin_matrix.OUTCOME_RE)


class AccuracyCoinMatrix(unittest.TestCase):
    def test_outcomes_match_expected(self):
        rom_path = need(self, "AccuracyCoin", "AccuracyCoin.nes")
        asm_path = need(self, "AccuracyCoin", "AccuracyCoin.asm")
        expected = dict(accuracycoin_matrix.load_expected())
        self.assertTrue(expected, "tests/expected/accuracycoin.txt is empty")

        tests, results, _ram, _screen, screen_errors = accuracycoin_matrix.run_accuracycoin(
            rom_path, asm_path
        )
        self.assertEqual(
            screen_errors,
            [],
            "AccuracyCoin screen output disagrees with RAM:\n  " + "\n  ".join(screen_errors),
        )
        self.assertEqual(
            sorted(results.keys()),
            sorted(expected.keys()),
            "parsed test list differs from tests/expected/accuracycoin.txt",
        )
        for test in sorted(tests, key=lambda t: t["key"]):
            key = test["key"]
            with self.subTest(test=key):
                self.assertEqual(
                    results[key],
                    expected[key],
                    f"{key}: expected {expected[key]!r}, got {results[key]!r}",
                )


if __name__ == "__main__":
    unittest.main()
