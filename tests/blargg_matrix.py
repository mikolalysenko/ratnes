"""Run the nes-test-roms collection through `ratnes run --blargg`.

Usage:
    python3 tests/blargg_matrix.py --write [--cycles N] [--jobs J] [--only SUITE,SUITE]
    python3 tests/blargg_matrix.py --markdown
    python3 tests/blargg_matrix.py --write --dump-json PATH

`--write` runs every `.nes` file under `$RATNES_ROMS/nes-test-roms`, puts ROMs
that never show the `$6001-$6003` signature into `tests/expected/screen.txt`,
and writes the remaining outcomes (`pass`, `fail NN`, `timeout`, `unsupported`,
`crash`, `unreadable`) to `tests/expected/blargg.txt`, sorted by relative path.
It writes nothing and exits 1 if any ROM's run could not be classified.

`--markdown` reads `tests/expected/blargg.txt` and `tests/expected/screen.txt`
and prints a Markdown summary table grouped by suite folder.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXPECTED_PATH = os.path.join(ROOT, "tests", "expected", "blargg.txt")
SCREEN_PATH = os.path.join(ROOT, "tests", "expected", "screen.txt")

DEFAULT_CYCLES = 80_000_000
DEFAULT_TIMEOUT_CYCLES = 15_000_000
# A ROM that uses the protocol writes its signature while it starts up, so a
# ROM already listed as reporting on screen gets this long to show one before
# it is given the full limit.
DEFAULT_SCREEN_CYCLES = 20_000_000
# Only a guard against a hung process. Hitting it is an error, never an
# outcome: what is recorded must not depend on how busy the machine is.
DEFAULT_WALL_TIMEOUT = 900

# Per-ROM extra CLI flags for plain iNES 1.0 ROMs that specifically test an
# alternate hardware revision (see docs/test-roms.md).
ROM_ARGS = {
    # Tests the "alt" zero-reload IRQ behaviour (Sharp MMC3A / NEC MMC3);
    # misnamed "6-MMC6" in mmc3_test and renamed to 6-MMC3_alt in mmc3_test_2.
    "mmc3_test/6-MMC6.nes": ("--board-revision", "alt"),
    "mmc3_test_2/rom_singles/6-MMC3_alt.nes": ("--board-revision", "alt"),
}


def args_for(rel):
    return list(ROM_ARGS.get(rel, ()))


def ratnes_bin():
    return os.environ.get("RATNES", "build/ratnes-dev")


def roms_root():
    return os.environ.get("RATNES_ROMS", "roms")


def suite_root():
    return os.path.join(roms_root(), "nes-test-roms")


def find_roms(base):
    found = []
    for folder, dirs, names in os.walk(base):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        for name in sorted(names):
            if name.lower().endswith(".nes"):
                full = os.path.join(folder, name)
                rel = os.path.relpath(full, base).replace(os.sep, "/")
                found.append(rel)
    found.sort()
    return found


def parse_outcome(returncode, stdout, stderr=b""):
    """Turn `ratnes run --blargg` output into (outcome, body_text)."""
    text = stdout.decode("utf-8", errors="replace")
    lines = text.splitlines()
    if returncode is not None and returncode < 0:
        # Killed by a signal. A panic in the machine ends the process with
        # SIGILL, so this is a finding about the emulator, and it is recorded.
        return "crash", "\n".join(lines[1:]).strip()
    if not lines:
        if returncode == 1 and b"not a ROM image" in stderr:
            return "unreadable", ""
        return f"error rc={returncode}", ""
    first = lines[0].strip()
    body = "\n".join(lines[1:]).strip()
    if first == "status: unsupported" and returncode == 3:
        return "unsupported", body
    if first == "status: no-signature" and returncode == 2:
        return "no-signature", body
    if first == "status: timeout" and returncode == 2:
        return "timeout", body
    if first.startswith("status: "):
        code = first[len("status: "):].strip().upper()
        if len(code) == 2 and all(c in "0123456789ABCDEF" for c in code):
            if code == "00" and returncode == 0:
                return "pass", body
            if code != "00" and returncode == 1:
                return f"fail {code}", body
    return f"error rc={returncode} header={first!r}", body


def run_rom(path, cycles=DEFAULT_CYCLES, wall_timeout=DEFAULT_WALL_TIMEOUT, extra_args=()):
    """Run one ROM via `ratnes run --blargg` and return a result dict."""
    args = [ratnes_bin(), "run", path, "--blargg", "--cycles", str(cycles), *extra_args]
    t0 = time.monotonic()
    try:
        done = subprocess.run(args, capture_output=True, timeout=wall_timeout)
        elapsed = time.monotonic() - t0
        outcome, body = parse_outcome(done.returncode, done.stdout, done.stderr)
        stderr = done.stderr.decode("utf-8", errors="replace").strip()
        return {
            "outcome": outcome,
            "body": body,
            "returncode": done.returncode,
            "stderr": stderr,
            "elapsed": elapsed,
            "cycles": cycles,
        }
    except subprocess.TimeoutExpired:
        return {
            "outcome": "error wall-timeout",
            "body": "",
            "returncode": None,
            "stderr": "",
            "elapsed": time.monotonic() - t0,
            "cycles": cycles,
        }


def load_expected(path=EXPECTED_PATH):
    """Read `path<TAB>outcome` lines from blargg.txt."""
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


def load_screen_reasons(path=SCREEN_PATH):
    """Read screen.txt: each ROM that never shows the signature, mapped to the
    reason written beside it (`path<TAB># reason`), or to "" if it has none
    because onscreen.txt or pictures.txt judges it."""
    reasons = {}
    if not os.path.exists(path):
        return reasons
    with open(path, encoding="utf-8") as source:
        for raw in source:
            rel, _, comment = raw.rstrip("\n").partition("\t")
            if rel.strip():
                reasons[rel.strip()] = comment.strip()
    return reasons


def load_screen(path=SCREEN_PATH):
    """Read relative ROM paths from screen.txt."""
    return list(load_screen_reasons(path))


def suite_name(rel):
    parts = rel.split("/", 1)
    return parts[0] if len(parts) > 1 else "(root)"


def format_markdown(expected, screen):
    counts = {}

    def bucket(suite):
        if suite not in counts:
            counts[suite] = {
                "roms": 0,
                "pass": 0,
                "fail": 0,
                "timeout": 0,
                "no-signature": 0,
                "unsupported": 0,
            }
        return counts[suite]

    for rel, outcome in expected:
        row = bucket(suite_name(rel))
        row["roms"] += 1
        if outcome == "pass":
            row["pass"] += 1
        elif outcome.startswith("fail ") or outcome == "crash":
            # The table has no column of its own for a crash: the file does.
            row["fail"] += 1
        elif outcome == "timeout":
            row["timeout"] += 1
        elif outcome == "no-signature":
            row["no-signature"] += 1
        elif outcome == "unsupported" or outcome == "unreadable":
            row["unsupported"] += 1

    for rel in screen:
        row = bucket(suite_name(rel))
        row["roms"] += 1
        row["no-signature"] += 1

    total = {
        "roms": 0,
        "pass": 0,
        "fail": 0,
        "timeout": 0,
        "no-signature": 0,
        "unsupported": 0,
    }
    lines = [
        "| Suite | ROMs | Passed | Failed | Timed out | No signature | Unsupported |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for suite in sorted(counts):
        row = counts[suite]
        for key in total:
            total[key] += row[key]
        lines.append(
            f"| `{suite}` | {row['roms']} | {row['pass']} | {row['fail']} "
            f"| {row['timeout']} | {row['no-signature']} | {row['unsupported']} |"
        )
    lines.append(
        f"| **Total** | **{total['roms']}** | **{total['pass']}** | **{total['fail']}** "
        f"| **{total['timeout']}** | **{total['no-signature']}** | **{total['unsupported']}** |"
    )
    return "\n".join(lines) + "\n"


def write_results(results, expected_path=EXPECTED_PATH, screen_path=SCREEN_PATH, keep=None, reasons=None):
    """Writes both files from `results`. `keep` is (expected, screen) as read
    from the files before a partial run: ROMs that did not run keep their lines.
    `reasons` is what load_screen_reasons read: a reason written by hand beside
    a ROM stays beside it."""
    reasons = reasons or {}
    outcomes = {}
    if keep is not None:
        for rel, outcome in keep[0]:
            outcomes[rel] = outcome
        for rel in keep[1]:
            outcomes[rel] = "no-signature"
    for rel in results:
        outcome = results[rel]["outcome"]
        if not outcome.startswith("error "):
            outcomes[rel] = outcome
    blargg_lines = []
    screen_lines = []
    for rel in sorted(outcomes):
        if outcomes[rel] == "no-signature":
            screen_lines.append(rel + ("\t" + reasons[rel] if reasons.get(rel) else ""))
        else:
            blargg_lines.append(f"{rel}\t{outcomes[rel]}")
    os.makedirs(os.path.dirname(os.path.abspath(expected_path)), exist_ok=True)
    with open(expected_path, "w", encoding="utf-8", newline="\n") as out:
        out.write("\n".join(blargg_lines) + ("\n" if blargg_lines else ""))
    with open(screen_path, "w", encoding="utf-8", newline="\n") as out:
        out.write("\n".join(screen_lines) + ("\n" if screen_lines else ""))


def run_listed(path, cycles, on_screen, extra_args=()):
    """Runs one ROM, briefly first if it is already known to report on screen."""
    if on_screen and cycles > DEFAULT_SCREEN_CYCLES:
        first = run_rom(path, DEFAULT_SCREEN_CYCLES, extra_args=extra_args)
        if first["outcome"] == "no-signature":
            return first
    return run_rom(path, cycles, extra_args=extra_args)


def run_all(base, cycles, jobs, only=None, screen=()):
    rels = find_roms(base)
    if only:
        rels = [r for r in rels if any(r.startswith(part) for part in only)]
    screen = set(screen)
    results = {}
    t0 = time.monotonic()
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        future_to_rel = {
            pool.submit(
                run_listed,
                os.path.join(base, rel),
                cycles,
                rel in screen,
                args_for(rel),
            ): rel
            for rel in rels
        }
        done_count = 0
        for fut in as_completed(future_to_rel):
            rel = future_to_rel[fut]
            res = fut.result()
            results[rel] = res
            done_count += 1
            if done_count % 25 == 0 or done_count == len(rels):
                dt = time.monotonic() - t0
                print(
                    f"[{done_count}/{len(rels)}] {dt:.1f}s elapsed",
                    file=sys.stderr,
                )
    return results


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true", help="Run all ROMs and write expected files")
    parser.add_argument("--markdown", action="store_true", help="Print Markdown summary table by suite")
    parser.add_argument("--cycles", type=int, default=DEFAULT_CYCLES, help="Cycle limit per ROM")
    parser.add_argument("--jobs", type=int, default=min(2, os.cpu_count() or 1), help="Parallel worker processes")
    parser.add_argument("--dump-json", help="Write full per-ROM results (including output text and timings) to JSON")
    parser.add_argument("--expected", default=EXPECTED_PATH, help="Path to blargg.txt")
    parser.add_argument("--screen", default=SCREEN_PATH, help="Path to screen.txt")
    parser.add_argument("--only", default="", help="Run only ROMs whose paths start with one of these, comma-separated; the rest keep their recorded outcomes")
    args = parser.parse_args(argv)

    if not args.write and not args.markdown:
        parser.error("specify --write and/or --markdown")

    if args.write:
        base = suite_root()
        if not os.path.isdir(base):
            print(f"blargg_matrix: missing {base}", file=sys.stderr)
            return 2
        only = [part for part in args.only.split(",") if part]
        recorded = (load_expected(EXPECTED_PATH), load_screen(SCREEN_PATH))
        results = run_all(base, args.cycles, args.jobs, only=only, screen=recorded[1])
        if args.dump_json:
            os.makedirs(os.path.dirname(os.path.abspath(args.dump_json)), exist_ok=True)
            with open(args.dump_json, "w", encoding="utf-8") as out:
                json.dump(results, out, indent=2, sort_keys=True)
        errors = {r: v for r, v in results.items() if v["outcome"].startswith("error ")}
        if errors or not results:
            # Nothing is written: a run that could not classify a ROM must
            # never replace what is recorded.
            print(f"blargg_matrix: {len(errors)} of {len(results)} ROM(s) could not be classified:", file=sys.stderr)
            for r in sorted(errors):
                v = errors[r]
                print(f"  {r}: {v['outcome']} stderr={v['stderr']!r}", file=sys.stderr)
            return 1
        write_results(results, expected_path=args.expected, screen_path=args.screen,
                      keep=recorded if only else None, reasons=load_screen_reasons(SCREEN_PATH))

    if args.markdown:
        expected = load_expected(args.expected)
        screen = load_screen(args.screen)
        sys.stdout.write(format_markdown(expected, screen))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
