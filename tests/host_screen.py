"""Run screen-reporting nes-test-roms suites through `ratnes run --screen`.

Usage:
    python3 tests/host_screen.py --write [--frames N] [--jobs J] [--only SUITE,SUITE] [--expected PATH]

Reads candidate ROM paths from `tests/expected/screen.txt` (never modifies it),
selects only the suites listed in `SUITES` whose screens print a machine-readable
ASCII verdict, and writes `path<TAB>outcome` lines to `tests/expected/onscreen.txt`.

`outcome` is `pass`, or `fail <text>` with the text the ROM printed (normalized
to one line). Refuses to write and exits 1 if any selected ROM cannot be classified.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
import re
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCREEN_LIST_PATH = os.path.join(ROOT, "tests", "expected", "screen.txt")
EXPECTED_PATH = os.path.join(ROOT, "tests", "expected", "onscreen.txt")

# Suites from tests/expected/screen.txt that print ASCII text verdicts on
# nametable 0 ($2000) within a short frame budget.
SUITES = (
    "blargg_apu_2005.07.30",
    "blargg_ppu_tests_2005.09.15b",
    "branch_timing_tests",
    "cpu_dummy_reads",
    "mmc3_irq_tests",
    "pal_apu_tests",
    "sprite_hit_tests_2005.10.05",
    "sprite_overflow_tests",
    "vbl_nmi_timing",
)

# Per-suite frame budgets (generous enough for every ROM in the suite to print
# its verdict; PAL APU tests run slightly fewer CPU cycles per frame).
DEFAULT_FRAMES = 360
SUITE_FRAMES = {
    "blargg_apu_2005.07.30": 300,
    "blargg_ppu_tests_2005.09.15b": 240,
    "branch_timing_tests": 240,
    "cpu_dummy_reads": 300,
    "mmc3_irq_tests": 300,
    "pal_apu_tests": 360,
    "sprite_hit_tests_2005.10.05": 300,
    "sprite_overflow_tests": 300,
    "vbl_nmi_timing": 360,
}

DEFAULT_WALL_TIMEOUT = 300

CODE_RE = re.compile(r"^\$([0-9A-Fa-f]{2})$")
PASS_RE = re.compile(r"\bpassed\b", re.IGNORECASE)
FAIL_RE = re.compile(r"\b(failed|fail|error)\b", re.IGNORECASE)


def ratnes_bin():
    return os.environ.get("RATNES", "build/ratnes-dev")


def roms_root():
    return os.environ.get("RATNES_ROMS", "roms")


def suite_root():
    return os.path.join(roms_root(), "nes-test-roms")


def suite_of(rel):
    return rel.split("/", 1)[0] if "/" in rel else "(root)"


def frames_for(rel, override=None):
    if override is not None:
        return override
    return SUITE_FRAMES.get(suite_of(rel), DEFAULT_FRAMES)


def select_roms(screen_list_path=SCREEN_LIST_PATH, only=None):
    selected = []
    if not os.path.exists(screen_list_path):
        return selected
    with open(screen_list_path, encoding="utf-8") as source:
        for raw in source:
            rel = raw.strip()
            if not rel:
                continue
            if suite_of(rel) not in SUITES:
                continue
            if only and not any(rel.startswith(part) for part in only):
                continue
            selected.append(rel)
    selected.sort()
    return selected


def clean_screen_lines(text):
    """Turn 32x30 `--screen` output (with '.' for non-ASCII tiles) into readable lines."""
    lines = []
    for raw in text.splitlines():
        line = re.sub(r"\.{2,}", " ", raw).strip(". \t")
        if line:
            lines.append(line)
    return lines


def classify_screen(returncode, stdout, stderr=b""):
    """Classify `ratnes run --screen` output into an outcome string."""
    if returncode is not None and returncode < 0:
        return "crash"
    if returncode != 0:
        return f"error rc={returncode}"
    text = stdout.decode("utf-8", errors="replace")
    lines = clean_screen_lines(text)
    if not lines:
        return "error empty-screen"
    joined = " | ".join(lines)

    # Single hex code screens (blargg_apu_2005.07.30, blargg_ppu_tests_2005.09.15b):
    # `$01` means all tests passed; any other `$XX` code is a failure number.
    if len(lines) == 1:
        m = CODE_RE.match(lines[0])
        if m:
            code = m.group(1).upper()
            if code == "01":
                return "pass"
            return f"fail ${code}"

    # Look for explicit pass/fail keywords.
    if any(PASS_RE.search(line) for line in lines) and not any(FAIL_RE.search(line) for line in lines):
        return "pass"
    if any(FAIL_RE.search(line) for line in lines):
        return f"fail {joined}"

    return f"error unclassified: {joined}"


def run_rom(path, frames, wall_timeout=DEFAULT_WALL_TIMEOUT):
    args = [ratnes_bin(), "run", path, "--frames", str(frames), "--screen"]
    t0 = time.monotonic()
    try:
        done = subprocess.run(args, capture_output=True, timeout=wall_timeout)
        elapsed = time.monotonic() - t0
        outcome = classify_screen(done.returncode, done.stdout, done.stderr)
        stderr = done.stderr.decode("utf-8", errors="replace").strip()
        return {
            "outcome": outcome,
            "returncode": done.returncode,
            "stderr": stderr,
            "elapsed": elapsed,
            "frames": frames,
        }
    except subprocess.TimeoutExpired:
        return {
            "outcome": "error wall-timeout",
            "returncode": None,
            "stderr": "",
            "elapsed": time.monotonic() - t0,
            "frames": frames,
        }


def load_expected(path=EXPECTED_PATH):
    entries = []
    if not os.path.exists(path):
        return entries
    with open(path, encoding="utf-8") as source:
        for lineno, raw in enumerate(source, 1):
            line = raw.rstrip("\n")
            if not line:
                continue
            rel, sep, outcome = line.partition("\t")
            if not sep:
                raise ValueError(f"{path}:{lineno}: missing tab separator")
            entries.append((rel, outcome))
    return entries


def write_results(results, expected_path=EXPECTED_PATH, keep=None):
    outcomes = {}
    if keep is not None:
        for rel, outcome in keep:
            outcomes[rel] = outcome
    for rel, res in results.items():
        if not res["outcome"].startswith("error "):
            outcomes[rel] = res["outcome"]
    lines = [f"{rel}\t{outcomes[rel]}" for rel in sorted(outcomes)]
    os.makedirs(os.path.dirname(os.path.abspath(expected_path)), exist_ok=True)
    with open(expected_path, "w", encoding="utf-8", newline="\n") as out:
        out.write("\n".join(lines) + ("\n" if lines else ""))


def run_all(rels, base, jobs, frames_override=None):
    results = {}
    t0 = time.monotonic()
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        future_to_rel = {
            pool.submit(run_rom, os.path.join(base, rel), frames_for(rel, frames_override)): rel
            for rel in rels
        }
        done_count = 0
        for fut in as_completed(future_to_rel):
            rel = future_to_rel[fut]
            results[rel] = fut.result()
            done_count += 1
            if done_count % 20 == 0 or done_count == len(rels):
                print(f"[{done_count}/{len(rels)}] {time.monotonic() - t0:.1f}s elapsed", file=sys.stderr)
    return results


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true", help="Run selected ROMs and write expected file")
    parser.add_argument("--frames", type=int, default=None, help="Override frame budget for all ROMs")
    parser.add_argument("--jobs", type=int, default=min(2, os.cpu_count() or 1), help="Parallel workers")
    parser.add_argument("--expected", default=EXPECTED_PATH, help="Path to onscreen.txt")
    parser.add_argument("--only", default="", help="Comma-separated path prefixes to run")
    args = parser.parse_args(argv)

    if not args.write:
        parser.error("specify --write")

    base = suite_root()
    if not os.path.isdir(base):
        print(f"host_screen: missing {base}", file=sys.stderr)
        return 2
    only = [part for part in args.only.split(",") if part]
    rels = select_roms(only=only)
    # What is recorded comes from the repository's file, whatever the output is.
    recorded = load_expected(EXPECTED_PATH)
    if not rels:
        if only:
            # None of the suites asked for reports on screen: keep every line.
            write_results({}, expected_path=args.expected, keep=recorded)
            return 0
        print("host_screen: no matching ROMs selected", file=sys.stderr)
        return 1
    results = run_all(rels, base, args.jobs, frames_override=args.frames)
    errors = {r: v for r, v in results.items() if v["outcome"].startswith("error ")}
    if errors:
        # Refuse to write when any run cannot be classified.
        print(f"host_screen: {len(errors)} of {len(results)} ROM(s) could not be classified:", file=sys.stderr)
        for r in sorted(errors):
            print(f"  {r}: {errors[r]['outcome']}", file=sys.stderr)
        return 1
    write_results(results, expected_path=args.expected, keep=recorded if only else None)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
