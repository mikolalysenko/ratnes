#!/usr/bin/env python3
"""Run the tests of tests/ in several processes, the slow ones first.

    python3 -B tools/test_parallel.py [-j N] [-p PATTERN] [OPTION ..]

It runs what `python3 -m unittest discover -s tests` runs, and hands it every
other OPTION (`-v`, `-k NAME`, `-f`, `-b`, ..). `make test` passes TESTFLAGS here.

A file's tests run in one process, in their usual order, except for the classes
that SLOW names: each of those has a process of its own. This process loads all
the files too, and then checks that each test it found has run in one of the
others, so none can get lost: a run fails if a test fails, if a process crashes,
if a file has no test, or if a test was neither run nor skipped.
"""
import argparse
import collections
import glob
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RESULT = "RATNES_TEST_RESULT"

# What takes longest, in seconds on the hosted runner, from the list that a run
# prints at its end. Only the order in which the tests start and how they are
# divided depend on it, so it needn't be exact, and a new test needn't be here.
SLOW = {
    "test_host.HolyMapperelMatrix": 280,
    "test_suites": 196,
    "test_host.OnscreenMatrix": 189,
    "test_lift_threads": 161,
    "test_clock_positions": 146,
    "test_blargg": 141,
    "test_suites_dma": 141,
    "test_clock_edges": 114,
    "test_suites_audio": 111,
    "test_lift_gate_threads": 85,
    "test_lift_compact": 60,
    "test_speedrun": 59,
    "test_host": 42,
    "test_lift_vsa": 39,
    "test_board_menu": 33,
    "test_lift_gate": 26,
    "test_board_mmc3multi": 26,
    "test_accuracycoin": 25,
    "test_cpu": 25,
    "test_ppuctrl_257": 24,
    "test_board_mmc3ext": 22,
    "test_board_rambo": 22,
    "test_lift_abs": 21,
    "test_vs_panel": 21,
    "test_board_exp": 20,
    "test_board_sound": 20,
}


def tests_of(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from tests_of(item)
        else:
            yield item


def class_of(test):
    kind = type(test)
    return "%s.%s" % (kind.__module__, kind.__qualname__)


def discover(name, options, runner):
    """What `python3 -m unittest discover -s tests -p NAME.py OPTIONS` does, with another runner."""
    argv = ["python3 -m unittest", "discover", "-s", "tests", "-p", name + ".py", *options]
    unittest.TestProgram(module=None, argv=argv, testRunner=runner, testLoader=unittest.TestLoader(), exit=False)


# --- One process with some of a file's tests ---

class Record(unittest.TextTestResult):
    """What unittest prints, and a note of each test for the parent."""

    def __init__(self, *args, **options):
        super().__init__(*args, **options)
        self.ran, self.seconds = [], []

    def startTest(self, test):
        self.ran.append(test.id())
        self.since = time.monotonic()
        super().startTest(test)

    def stopTest(self, test):
        super().stopTest(test)
        self.seconds.append((time.monotonic() - self.since, test.id()))


def work(name, only, others, options):
    """Runs the file's tests of the class `only`, or else all but those of the classes `others`."""
    class Runner(unittest.TextTestRunner):
        resultclass = Record

        def run(self, suite):
            wanted = [test for test in tests_of(suite)
                      if (class_of(test) == only if only else class_of(test) not in others)]
            result = super().run(unittest.defaultTestLoader.suiteClass(wanted))
            Runner.result = result
            return result

    discover(name, options, Runner)
    result = Runner.result
    report = {
        "ran": result.ran,
        "seconds": result.seconds,
        "skipped": [test.id() for test, _ in result.skipped],
        "expected_failures": len(result.expectedFailures),
        "bad": [["ERROR: " + str(test), text] for test, text in result.errors]
        + [["FAIL: " + str(test), text] for test, text in result.failures]
        + [["UNEXPECTED SUCCESS: " + str(test), ""] for test in result.unexpectedSuccesses],
        "ok": result.wasSuccessful(),
    }
    with open(os.environ[RESULT], "w", encoding="utf-8") as out:
        json.dump(report, out)
    return 0 if report["ok"] else 1


# --- The process that starts the others ---

class Unit:
    def __init__(self, file, only=None):
        self.file, self.only = file, only
        self.name = only or file
        self.others = []                      # the file's classes that have units of their own
        self.tests = collections.Counter()    # the ids of its tests
        self.classes = {}                     # and the class of each
        self.order = SLOW.get(self.name, 0)


def divide(files, options):
    """The units of all the files, and what is wrong with the files."""
    units, problems = [], []

    class Collect:
        def run(self, suite):
            Collect.found = list(tests_of(suite))
            return unittest.TestResult()

    for file in files:
        discover(file, options, Collect)      # A file that cannot be loaded gives one test, which fails.
        rest, alone = Unit(file), {}
        for test in Collect.found:
            kind = class_of(test)
            unit = alone.setdefault(kind, Unit(file, kind)) if kind in SLOW else rest
            unit.tests[test.id()] += 1
            unit.classes[test.id()] = kind
        rest.others = sorted(alone)
        if not Collect.found and not any(option.startswith("-k") for option in options):
            problems.append(("ERROR: %s.py has no test" % file, ""))
        units += [unit for unit in [rest, *alone.values()] if unit.tests]
    return units, problems


def miscounted(unit, report):
    """The tests that did not run as often as the file has them, though nothing says why."""
    ran = collections.Counter(report["ran"])
    # A class or module whose set-up skips has one entry, "setUpClass (test_x.Class)" or "setUpModule (test_x)".
    skipped = {entry.partition("(")[2].rstrip(")") if "(" in entry else entry for entry in report["skipped"]}
    wrong = []
    for test in sorted(set(ran) | set(unit.tests)):
        is_skipped = skipped & {test, unit.classes.get(test), unit.file}
        # After a failure there may be tests that did not run: a class that could not be set up, or -f.
        if ran[test] != unit.tests[test] and (ran[test] or report["ok"] and not is_skipped):
            wrong.append(test)
    return wrong


class Pool:
    def __init__(self, jobs, options, folder):
        self.jobs, self.options, self.folder = jobs, options, folder
        self.running = {}

    def start(self, unit):
        stem = os.path.join(self.folder, unit.name)
        command = [sys.executable, "-B", os.path.abspath(__file__), "--worker", unit.file, unit.only or "",
                   ",".join(unit.others), *self.options]
        with open(stem + ".txt", "wb") as out:
            process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                                       env={**os.environ, RESULT: stem + ".json"})
        self.running[process] = (unit, stem, time.monotonic())

    def wait(self):
        """The next units that are done, each with its output, its report if it left one, its status and its time."""
        said = time.monotonic()
        while True:
            done = [process for process in self.running if process.poll() is not None]
            if done:
                break
            time.sleep(0.05)
            if time.monotonic() - said > 60:
                said = time.monotonic()
                print("still running: " + ", ".join("%s (%d s)" % (unit.name, said - since)
                                                    for unit, _, since in self.running.values()), flush=True)
        for process in done:
            unit, stem, since = self.running.pop(process)
            with open(stem + ".txt", encoding="utf-8", errors="replace") as file:
                text = file.read()
            report = None
            if os.path.exists(stem + ".json"):
                with open(stem + ".json", encoding="utf-8") as file:
                    report = json.load(file)
            yield unit, text, report, process.returncode, time.monotonic() - since

    def stop(self):
        for process in self.running:
            process.kill()


def run_all(units, jobs, options, problems):
    """Runs the units, adds to the problems, and returns the reports and each unit's seconds."""
    verbose = any(option in ("-v", "--verbose") for option in options)
    stops = any(option in ("-f", "--failfast") for option in options)
    waiting = sorted(units, key=lambda unit: (-unit.order, unit.name))
    reports, seconds = [], []
    with tempfile.TemporaryDirectory(prefix="ratnes-tests-") as folder:
        pool = Pool(jobs, options, folder)
        try:
            while waiting or pool.running:
                while waiting and len(pool.running) < jobs and not (stops and problems):
                    pool.start(waiting.pop(0))
                if not pool.running:
                    break
                for unit, text, report, status, took in pool.wait():
                    seconds.append((took, unit.name))
                    found = judge(unit, report, status)
                    problems += found
                    reports.append(report or {})
                    if verbose or found:
                        print("\n===== %s =====\n%s" % (unit.name, text.strip("\n")))
                    print("%s: %d tests in %.1f s%s" % (unit.name, len((report or {}).get("ran", [])), took,
                                                       ", FAILED" if found else ""), flush=True)
        finally:
            pool.stop()
    return reports, seconds


def judge(unit, report, status):
    """What is wrong with a unit that is done."""
    if report is None:
        return [("ERROR: %s crashed with status %d and left no result" % (unit.name, status), "")]
    found = [(head, text) for head, text in report["bad"]]
    found += [("ERROR: %s did not run as often as %s.py has it" % (test, unit.file), "")
              for test in miscounted(unit, report)]
    if not found and (status != 0 or not report["ok"]):
        found.append(("ERROR: %s ended with status %d" % (unit.name, status), ""))
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("-j", "--jobs", type=int, default=min(4, os.cpu_count() or 1),
                        help="processes at a time (default: one per processor, at most 4)")
    parser.add_argument("-p", "--pattern", default="test_*.py", help="the files (default: test_*.py)")
    known, options = parser.parse_known_args()
    if known.jobs < 1:
        parser.error("-j needs at least one process")

    since = time.monotonic()
    files = sorted(os.path.basename(path)[:-3] for path in glob.glob(os.path.join("tests", known.pattern)))
    units, problems = divide(files, options)
    found = sum(sum(unit.tests.values()) for unit in units)
    if not found:
        problems.append(("ERROR: there is no test to run", ""))
    print("%d tests in %d files, %d processes at a time" % (found, len(files), known.jobs), flush=True)

    reports, seconds = run_all(units, known.jobs, options, problems)

    print("\nslowest processes: " + ", ".join("%s %.0f s" % (name, took) for took, name in sorted(seconds, reverse=True)[:15]))
    tests = sorted((entry for report in reports for entry in report.get("seconds", [])), reverse=True)
    print("slowest tests:")
    for took, name in tests[:15]:
        print("%7.1f s  %s" % (took, name))
    for head, text in problems:
        print("\n%s\n%s\n%s\n%s" % ("=" * 70, head, "-" * 70, text.rstrip("\n")))

    ran = sum(len(report.get("ran", [])) for report in reports)
    rest = " (the others are in classes that skipped)" if ran < found and not problems else ""
    print("\nRan %d tests of %d%s in %d files in %.1f s" % (ran, found, rest, len(files), time.monotonic() - since))
    print("%s (skipped=%d, expected failures=%d%s)" % (
        "FAILED" if problems else "OK", sum(len(report.get("skipped", [])) for report in reports),
        sum(report.get("expected_failures", 0) for report in reports),
        ", problems=%d" % len(problems) if problems else ""))
    return 1 if problems else 0


if __name__ == "__main__":
    # The tests import `tests.NAME` and `tools.NAME` from here, as with `python3 -m unittest`.
    os.chdir(ROOT)
    sys.path[0] = ROOT
    if sys.argv[1:2] == ["--worker"]:
        sys.exit(work(sys.argv[2], sys.argv[3], sys.argv[4].split(","), sys.argv[5:]))
    sys.exit(main())
