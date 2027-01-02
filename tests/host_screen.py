"""Run screen-reporting nes-test-roms suites through `ratnes run --screen`.

Usage:
    python3 tests/host_screen.py --write [--frames N] [--jobs J] [--only SUITE,SUITE] [--expected PATH]

Reads candidate ROM paths from `tests/expected/screen.txt` (ignoring `#`
comment columns) and `tests/expected/onscreen.txt`, selects the suites listed
in `SUITES` and paths in `EXTRA_ROMS` whose screens print a machine-readable
ASCII verdict, and writes `path<TAB>outcome` lines to
`tests/expected/onscreen.txt`.

`outcome` is `pass`, or `fail <text>` with the text the ROM printed (normalized
to one line). Refuses to write and exits 1 if any selected ROM cannot be classified.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import os
import re
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCREEN_LIST_PATH = os.path.join(ROOT, "tests", "expected", "screen.txt")
EXPECTED_PATH = os.path.join(ROOT, "tests", "expected", "onscreen.txt")

# Suites from tests/expected/screen.txt that print ASCII text verdicts on
# nametable 0 ($2000).
SUITES = (
    "blargg_apu_2005.07.30",
    "blargg_nes_cpu_test5",
    "blargg_ppu_tests_2005.09.15b",
    "branch_timing_tests",
    "cpu_dummy_reads",
    "cpu_timing_test6",
    "dmc_dma_during_read4",
    "mmc3_irq_tests",
    "pal_apu_tests",
    "read_joy3",
    "sprite_hit_tests_2005.10.05",
    "sprite_overflow_tests",
    "vbl_nmi_timing",
)

EXTRA_ROMS = (
    "nrom368/test1.nes",
    "other/nestest.nes",
)

# Per-suite frame budgets (generous enough for every ROM in the suite to print
# its verdict; PAL APU tests run slightly fewer CPU cycles per frame).
DEFAULT_FRAMES = 360
SUITE_FRAMES = {
    "blargg_apu_2005.07.30": 300,
    "blargg_nes_cpu_test5": 3000,
    "blargg_ppu_tests_2005.09.15b": 240,
    "branch_timing_tests": 240,
    "cpu_dummy_reads": 300,
    "cpu_timing_test6": 2120,
    "dmc_dma_during_read4": 600,
    "mmc3_irq_tests": 300,
    "nrom368": 120,
    "pal_apu_tests": 360,
    "read_joy3": 1800,
    "sprite_hit_tests_2005.10.05": 300,
    "sprite_overflow_tests": 300,
    "vbl_nmi_timing": 360,
}

# ROMs that need shorter or specific frame counts than their suite default.
ROM_FRAMES = {
    "read_joy3/test_buttons.nes": 440,
    "read_joy3/thorough_test.nes": 600,
}

# Per-ROM extra CLI flags for plain iNES 1.0 ROMs that specifically test an
# alternate hardware revision or TV system (see docs/test-roms.md).
ROM_ARGS = {
    # Tests Sharp MMC3A / NEC MMC3 ("alt") zero-reload IRQ behaviour.
    "mmc3_irq_tests/5.MMC3_rev_A.nes": ("--board-revision", "alt"),
    # Checks power-on palette RAM against values measured on blargg's NTSC NES
    # (unique to that console; see docs/nondeterminism.md).
    "blargg_ppu_tests_2005.09.15b/power_up_palette.nes": ("--power-on-palette", "blargg-nes"),
    # PAL APU timing tests carry untagged iNES 1.0 headers.
    "pal_apu_tests/01.len_ctr.nes": ("--region", "pal"),
    "pal_apu_tests/02.len_table.nes": ("--region", "pal"),
    "pal_apu_tests/03.irq_flag.nes": ("--region", "pal"),
    "pal_apu_tests/04.clock_jitter.nes": ("--region", "pal"),
    "pal_apu_tests/05.len_timing_mode0.nes": ("--region", "pal"),
    "pal_apu_tests/06.len_timing_mode1.nes": ("--region", "pal"),
    "pal_apu_tests/07.irq_flag_timing.nes": ("--region", "pal"),
    "pal_apu_tests/08.irq_timing.nes": ("--region", "pal"),
    "pal_apu_tests/10.len_halt_timing.nes": ("--region", "pal"),
    "pal_apu_tests/11.len_reload_timing.nes": ("--region", "pal"),
}


def args_for(rel):
    return list(ROM_ARGS.get(rel, ()))

# Per-ROM valid CRC-32 outputs documented in each test's assembly source
# (multiple CRCs are allowed where CPU-PPU alignment changes the output).
EXPECTED_CRCS = {
    "dmc_dma_during_read4/dma_2007_read.nes": frozenset(("5E3DF9C4", "159A7A8F")),
    "dmc_dma_during_read4/double_2007_read.nes": frozenset(("85CFD627", "F018C287", "440EF923", "E52F41A5")),
}

DEFAULT_WALL_TIMEOUT = 300

CODE_RE = re.compile(r"^\$([0-9A-Fa-f]{2})$")
CRC_RE = re.compile(r"^[0-9A-Fa-f]{8}$")
PASS_RE = re.compile(r"\bpassed\b", re.IGNORECASE)
FAIL_RE = re.compile(r"\b(failed|fail|error)\b", re.IGNORECASE)
BLARGG_CPU5_LINE_RE = re.compile(r"^\d{2}-[a-z0-9_]+$")
CONFLICTS_RE = re.compile(r"Conflicts:\s*(\d+)/1000")
ERRORS_RE = re.compile(r"Errors:\s*(\d+)/1000")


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
    if rel in ROM_FRAMES:
        return ROM_FRAMES[rel]
    return SUITE_FRAMES.get(suite_of(rel), DEFAULT_FRAMES)


def _strip_comment_col(raw):
    return raw.split("\t", 1)[0].strip()


def select_roms(screen_list_path=SCREEN_LIST_PATH, only=None, expected_path=EXPECTED_PATH):
    selected = set()
    for src in (screen_list_path, expected_path):
        if not src or not os.path.exists(src):
            continue
        with open(src, encoding="utf-8") as source:
            for raw in source:
                rel = _strip_comment_col(raw)
                if not rel:
                    continue
                if suite_of(rel) not in SUITES and rel not in EXTRA_ROMS:
                    continue
                if only and not any(rel.startswith(part) for part in only):
                    continue
                selected.add(rel)
    return sorted(selected)


def clean_screen_lines(text):
    """Turn 32x30 `--screen` output (with '.' for non-ASCII tiles) into readable lines."""
    lines = []
    for raw in text.splitlines():
        line = re.sub(r"\.{2,}", " ", raw).strip(". \t")
        if line:
            lines.append(line)
    return lines


def _classify_special(rel, lines, joined):
    if rel in EXPECTED_CRCS:
        crc_line = lines[-1].strip().upper()
        if CRC_RE.match(crc_line):
            if crc_line in EXPECTED_CRCS[rel]:
                return "pass"
            return f"fail {joined}"
        return f"error unclassified: {joined}"

    if rel in ("blargg_nes_cpu_test5/cpu.nes", "blargg_nes_cpu_test5/official.nes"):
        if any(FAIL_RE.search(line) for line in lines):
            return f"fail {joined}"
        if any(line == "All tests complete" for line in lines):
            bad = [
                line for line in lines
                if line not in ("Running tests", "Running tests...", "All tests complete")
                and not set(line) == {"-"}
                and not BLARGG_CPU5_LINE_RE.match(line)
            ]
            if not bad:
                return "pass"
            return f"fail {joined}"
        return f"error unclassified: {joined}"

    if rel == "read_joy3/count_errors.nes":
        if any(FAIL_RE.search(line) for line in lines):
            return f"fail {joined}"
        m = CONFLICTS_RE.search(joined)
        if m:
            return "pass"
        return f"error unclassified: {joined}"

    if rel == "read_joy3/count_errors_fast.nes":
        if any(re.search(r"\b(failed|fail)\b", line, re.IGNORECASE) for line in lines):
            return f"fail {joined}"
        m = ERRORS_RE.search(joined)
        if m:
            # Expect nonzero DMC conflict errors on the uncompensated fast reader.
            count = int(m.group(1))
            if 1 <= count <= 1000:
                return "pass"
            return f"fail {joined}"
        return f"error unclassified: {joined}"

    if rel == "other/nestest.nes":
        # Check every test menu row (skipping the 3 footer help lines).
        menu = [
            line for line in lines
            if not any(h in line for h in ("Up/Down:", "Start:", "Select:"))
        ]
        if len(menu) < 10:
            return f"error unclassified: {joined}"
        bad = [line for line in menu if " OK " not in f" {line} "]
        if not bad:
            return "pass"
        return f"fail {' | '.join(bad)}"

    return None


def classify_holy_mapperel(returncode, stdout, stderr=b""):
    """Classify `holy-mapperel` raw `--screen` output.

    `holy-mapperel/src/main.s` writes 6-bit ASCII (`ch & $3F`), so `ratnes --screen`
    emits digits `0-9`, spaces, and `:` verbatim and `.` for `A-Z` (and hex `A-F`):
      - `DETAILED TEST RESULT: XXXX` -> `........ .... ......: [0-9.]{4}` (`0000` = pass)
      - WRAM/CHR lines end with ` OK` (` ..`) or ` PROBLEM` (` .......`).
    """
    if returncode is not None and returncode < 0:
        return "crash"
    if returncode != 0:
        return f"error rc={returncode}"
    raw_lines = [line.rstrip(" ") for line in stdout.decode("utf-8", errors="replace").splitlines()]
    detail_re = re.compile(r"\.{8} \.{4} \.{6}: ([0-9.]{4})(?:\s|$)")
    code = None
    problems = []
    mapper_line = ""
    for line in raw_lines:
        stripped = line.strip()
        if not stripped:
            continue
        if re.match(r"^\s+\d{3} ", line):
            mapper_line = stripped
        m = detail_re.search(line)
        if m:
            code = m.group(1)
        if re.search(r"\d+\. \.{3} \.{3} \.{7}(?:\s|$)", line):
            problems.append(stripped)
    if code is None:
        summary = " | ".join(l.strip() for l in raw_lines if l.strip())[:160]
        return f"error no-detailed-result: {summary}"
    if code == "0000" and not problems:
        return "pass"
    parts = [f"code={code}"]
    if problems:
        parts.append("problems=" + "; ".join(problems))
    if mapper_line:
        parts.append(f"hdr={mapper_line}")
    return "fail " + " ".join(parts)


def nrom368_screen():
    """test1.c writes seven strings at NTADR(2,y), using ASCII minus $20.
    The --screen host displays non-printable tile numbers as dots."""
    expected = ["." * 32 for _ in range(30)]
    for y, message in (
        (2, "HELLO, WORLD!"),
        (4, "THIS CODE PRINTS SOME TEXT"),
        (5, "USING ASCII-ENCODED CHARACTER"),
        (6, "SET WITH CAPITAL LETTERS ONLY"),
        (8, "TO USE CHR MORE EFFICIENTLY"),
        (9, "YOU'D NEED A CUSTOM ENCODING"),
        (10, "AND A CONVERSION TABLE"),
    ):
        tiles = "".join(chr(ord(c) - 32) if ord(c) >= 64 else "." for c in message)
        expected[y] = (".." + tiles).ljust(32, ".")
    return expected


def classify_screen(returncode, stdout, stderr=b"", rel=None):
    """Classify `ratnes run --screen` output into an outcome string."""
    if returncode is not None and returncode < 0:
        return "crash"
    if returncode != 0:
        return f"error rc={returncode}"
    text = stdout.decode("utf-8", errors="replace")
    if rel == "nrom368/test1.nes":
        return "pass" if text.splitlines() == nrom368_screen() else "fail NROM-368 nametable"
    lines = clean_screen_lines(text)
    if not lines:
        return "error empty-screen"
    joined = " | ".join(lines)

    if rel is not None:
        special = _classify_special(rel, lines, joined)
        if special is not None:
            return special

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


def movie_lines_for(rel):
    """Return list of `.rnm` frame-line lists to run for interactive ROMs.

    Each entry uses the `RLDUTSBA` encoding from docs/movie-format.md
    (`T` = Start, `S` = Select).
    """
    if rel == "cpu_timing_test6/cpu_timing_test.nes":
        # Hold B at startup to test official + all undocumented instructions.
        return [["f . ......B. -"] * 120 + ["f . ........ -"] * 2000]
    if rel == "read_joy3/test_buttons.nes":
        # Press indicated buttons in order: A, B, Select, Start, Up, Down, Left, Right.
        buttons = (
            ".......A", "......B.", ".....S..", "....T...",
            "...U....", "..D.....", ".L......", "R.......",
        )
        seq = ["f . ........ -"] * 60
        for pad in buttons:
            seq += [f"f . {pad} -"] * 10
            seq += ["f . ........ -"] * 30
        seq += ["f . ........ -"] * 60
        return [seq]
    if rel == "other/nestest.nes":
        # Run page 1 (official ops: Start) and page 2 (unofficial ops: Select, then Start).
        page1 = ["f . ........ -"] * 30 + ["f . ....T... -"] * 10 + ["f . ........ -"] * 180
        page2 = (
            ["f . ........ -"] * 30
            + ["f . .....S.. -"] * 5
            + ["f . ........ -"] * 15
            + ["f . ....T... -"] * 10
            + ["f . ........ -"] * 180
        )
        return [page1, page2]
    return None


def _write_temp_rnm(rom_path, frame_lines):
    with open(rom_path, "rb") as source:
        sha = hashlib.sha256(source.read()).hexdigest()
    header = [
        "rnm 1",
        f"rom-sha256 {sha}",
        "region ntsc",
        "power-on.ram fill:00",
        "power-on.alignment 0",
        "port0 gamepad",
        "port1 none",
        "port2 none",
    ]
    tf = tempfile.NamedTemporaryFile("w", suffix=".rnm", delete=False, encoding="utf-8", newline="\n")
    tf.write("\n".join(header + frame_lines) + "\n")
    tf.close()
    return tf.name


def run_rom(path, frames, wall_timeout=DEFAULT_WALL_TIMEOUT, rel=None):
    sequences = movie_lines_for(rel) if rel is not None else None
    t0 = time.monotonic()
    if sequences:
        outcomes = []
        stderrs = []
        last_rc = 0
        for seq in sequences:
            mov_path = _write_temp_rnm(path, seq)
            try:
                args = [ratnes_bin(), "run", path, "--movie", mov_path, "--screen"]
                done = subprocess.run(args, capture_output=True, timeout=wall_timeout)
                last_rc = done.returncode
                outcomes.append(classify_screen(done.returncode, done.stdout, done.stderr, rel=rel))
                stderrs.append(done.stderr.decode("utf-8", errors="replace").strip())
            except subprocess.TimeoutExpired:
                return {
                    "outcome": "error wall-timeout",
                    "returncode": None,
                    "stderr": "",
                    "elapsed": time.monotonic() - t0,
                    "frames": len(seq),
                }
            finally:
                if os.path.exists(mov_path):
                    os.unlink(mov_path)
        elapsed = time.monotonic() - t0
        if all(o == "pass" for o in outcomes):
            final = "pass"
        else:
            final = "; ".join(
                f"p{i + 1}: {o}" for i, o in enumerate(outcomes) if o != "pass"
            ) if len(outcomes) > 1 else outcomes[0]
            if not final.startswith(("fail ", "crash", "error ")):
                final = f"fail {final}"
        return {
            "outcome": final,
            "returncode": last_rc,
            "stderr": "\n".join(s for s in stderrs if s),
            "elapsed": elapsed,
            "frames": sum(len(s) for s in sequences),
        }

    args = [ratnes_bin(), "run", path, "--frames", str(frames), "--screen", *args_for(rel)]
    try:
        done = subprocess.run(args, capture_output=True, timeout=wall_timeout)
        elapsed = time.monotonic() - t0
        outcome = classify_screen(done.returncode, done.stdout, done.stderr, rel=rel)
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
            pool.submit(run_rom, os.path.join(base, rel), frames_for(rel, frames_override), DEFAULT_WALL_TIMEOUT, rel): rel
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
