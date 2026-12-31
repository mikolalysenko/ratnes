"""Inspect a checked lower-bound checkpoint or replay it with local inputs."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


HERE = Path(__file__).resolve().parent
PRG = "5374abb64cfb9b5d961856c60166cedc55859164cf2b8867730e144fa2bdd594"
VIA = "0770&FF=01,0772&FF=02,075F&FF=00,075C&FF=00"
GOALS = "075F&FF=07,0770&FF=02"
CASES = ("claim", "more", "fact")
# A second statement: in the first N frames no ending comes as long as the game hasn't counted
# World 1-1 as finished. It is checked on a copy of the game in which the instruction that counts
# 1-1 as finished takes a life instead. This is where it stands, what stands there in the copy,
# and the digest of the copy's program. README.md says how the copy speaks about the real game.
COPY_AT, COPY_CODE = 0xB2FD, bytes.fromhex("4ccd91")
COPY_PRG = "aef87654317e2da1402372c9bf80cbdd7862c3e9e6f26e8b15cffcb3d6e3fca3"


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def expect(prg):
    return [
        "--expect-before", "17827", "--expect-shifts", "any",
        "--expect-clock", "from-start", "--expect-flags", "3",
        "--expect-dmc-silent", "1", "--expect-prg-len", "32768",
        "--expect-goals", GOALS, "--expect-prg-sha256", prg,
    ]


EXPECT = expect(PRG)


def cases(record):
    """The copy of the game has one control more: the real game must be refused."""
    return CASES + ("real",) if record.get("copy") else CASES


def value(args, flag):
    """The one value of a flag that must occur exactly once."""
    require(args.count(flag) == 1, f"{flag} must occur once")
    return args[args.index(flag) + 1]


def value_of_first(args, flag):
    """What follows a flag at the first place where it stands."""
    return args[args.index(flag) + 1]


def chain_arguments(record, case):
    """A chain of gated books (version 2) lists its arguments in the record.
    What is claimed is checked here and not taken from the record."""
    args = list(record["checks"][case]["args"])
    require(all(type(arg) is str and "/" not in arg for arg in args), "bad argument")
    prg = COPY_PRG if record.get("copy") and case != "real" else PRG
    require(args[-len(EXPECT):] == expect(prg), "the claim is about another game or goal")
    require(value(args, "--via") == VIA and value(args, "--via-delay") == "152",
            "the claim uses another first part")
    require(value(args, "--remaining") == str(record["lower"] - 152 + int(case == "more")),
            "the claim asks for another number of frames")
    return args


def arguments(record, case):
    """Exact arguments after the image. The higher claim replaces four inputs."""
    require(case in cases(record), "unknown case")
    if record["version"] == 2:
        return chain_arguments(record, case)
    suffix = "-more" if case == "more" else ""
    book = "-fact" if case == "fact" else suffix
    remaining = record["lower"] - 152 + int(case == "more")
    args = [
        "p152-meta.rlft", "--blocks", "p152-pages.rblk",
        "--threads", str(record["threads"]), "--jobs", "1",
        "--via", VIA, "--via-delay", "152",
        "--segment", f"book{book}.rlft", "--remaining", str(remaining),
        "--also", f"pending{suffix}.rlft",
        "--also", f"reload{suffix}.rlft", "--also-joint", "reload.rltj",
        "--also", f"over{suffix}.rlft", "--also-joint", "over.rltj",
        "--hand", "0", "1", "1", "3", "--hand", "0", "1", "1", "5",
        "--hand", "2", "1", "1", "6", "--hand", "3", "1", "1", "7",
        "--hand", "3", "1", "1", "6",
        "--gates", "0", "chain.rlg", "--gate-joint", "wait.rltj",
        "--gates", "1", "pending.rlg",
    ]
    for name in record["joint_order"]:
        args.extend(["--gate-joint", name])
    return args + EXPECT


def cores():
    """The cores this process may use, at most 14. The published times and memory are for 14 threads."""
    if hasattr(os, "sched_getaffinity"):
        return min(len(os.sched_getaffinity(0)), 14)
    return min(os.cpu_count() or 1, 14)


def run_arguments(record, case, threads):
    """The arguments of a run. The number of threads changes its time and its memory, but not what
    is claimed, so a record of version 2 leaves it open."""
    args = arguments(record, case)
    if record["version"] == 2:
        require("--threads" not in args and args[3].startswith("--"), "no place for the threads")
        args[3:3] = ["--threads", str(threads)]
    return args


def manifest(record):
    return "".join(f"{sha}  {name}\n" for name, _, sha in record["files"]).encode("ascii")


def verdict(lower, case, tables=4, exits=5, gates="chain.rlg", book=None, prg=PRG):
    """The exact line of the checker. `book` is the first book of a chain (version 2)."""
    if case == "claim":
        return (f"segment lower={lower} before=17827 clock=from-start flags=0x0003 "
                f"goals={GOALS} checkpoint={VIA} entry_l_min=152 remaining={lower - 152} "
                f"prg_len=32768 prg_sha256={prg} initial_shifts=any tables={tables} exits={exits}")
    if case == "more":
        return f"rejected: gate=0 row=0: the price does not leave enough of the claim [{gates}]"
    if book is None:
        return f"rejected: gate=0 row=0: a member of the certificate and a row do not fit [{gates}]"
    return ("rejected: gate=0 row=0 byte=$075F: the set in the next table lacks a value of a byte "
            f"[{book}]")


def raises_first_book(record):
    """Newer records raise the promise of the first book together with the claim (`more.rlg`). Then the
    checker sees at once that a way out of that book is too short, without reading the other books."""
    if record["version"] == 1:
        return False
    old, new = (record["checks"][case]["args"] for case in ("claim", "more"))
    at = old.index("--gates") + 2
    if new[at] == old[at]:
        return False
    require(len(old) == len(new), "the higher claim is checked with other files")
    differ = {i for i, (a, b) in enumerate(zip(old, new)) if a != b}
    require(differ == {old.index("--segment") + 1, old.index("--remaining") + 1, at},
            "the higher claim differs in more than its numbers")
    return True


def is_short(line, book):
    """A way out of the first book leaves one frame too few. With several cores the checker can
    name any of the ways out for which that is so."""
    return re.fullmatch(r"rejected: gate=0 row=\d+ exit=\d+: the price does not leave enough of the "
                        r"claim \[" + re.escape(book) + r"\]", line) is not None


def is_refusal(line):
    """The real game has to fail where the copy is changed. Several books get there, and with
    several cores the checker can name any of them."""
    return (line.startswith("rejected: ") and "successor without a row" in line
            and f"pc=${COPY_AT:04X}" in line.split() and "\n" not in line)


def load(lower, *, compact=False, unfinished=False):
    base = HERE / "compact" if compact else HERE / "unfinished" if unfinished else HERE
    record = json.loads((base / f"{lower}.json").read_text(encoding="utf-8"))
    require(record["version"] in (1, 2) and record["lower"] == lower, "wrong checkpoint")
    require(record.get("copy", False) is unfinished, "a record of the other statement")
    for key in ("manifest_sha256", "checker_sha256", "receipt_manifest_sha256"):
        require(re.fullmatch("[0-9a-f]{64}", record[key]), f"invalid {key}")
    require(all(re.fullmatch("[0-9a-f]{64}", sha) for sha in checkers(record)),
            "invalid also_checked_by")
    shape = (4, 5)
    if record["version"] == 1:
        require(type(record["threads"]) is int and record["threads"] > 0, "bad thread count")
        order = record["joint_order"]
        expected = {"book.rltj"} | {f"part{i}.rltj" for i in range(1, len(order))}
        require(len(order) == len(expected) and set(order) == expected, "joint books differ")
    else:
        shape = (record["tables"], record["exits"])
        require(all(type(n) is int and n >= 0 for n in shape), "bad counts of tables or exits")
    require(hashlib.sha256(manifest(record)).hexdigest() == record["manifest_sha256"],
            "input manifest mismatch")
    names = set()
    for name, size, sha in record["files"]:
        require(name not in names and type(size) is int and size > 0, f"bad record for {name}")
        require(re.fullmatch("[0-9a-f]{64}", sha), f"invalid digest for {name}")
        names.add(name)
    used = set()
    for case in cases(record):
        args = arguments(record, case)
        gates = args[args.index("--gates") + 2]
        book = value_of_first(args, "--gate-joint") if record["version"] == 2 else None
        result = record["checks"][case]["result"]
        if case == "real":
            require(is_refusal(result), "the real game isn't refused at the changed instruction")
            # It may name the books in another order, to come to the refusal sooner.
            require(sorted(args[:-1]) == sorted(arguments(record, "claim")[:-1]),
                    "the real game is checked with other files or claims")
        elif case == "more" and raises_first_book(record):
            require(is_short(result, book), "more result differs")
        else:
            prg = COPY_PRG if unfinished else PRG
            require(result == verdict(lower, case, *shape, gates, book, prg),
                    f"{case} result differs")
        used.update(arg for arg in args if "." in arg)
        digest = hashlib.sha256("\0".join(args).encode("ascii")).hexdigest()
        require(digest == record["checks"][case]["args_sha256"], f"{case} arguments differ")
    require(used == names, "listed inputs differ from the three command lines")
    return record


def check_files(record, packet):
    for name, size, sha in record["files"]:
        path = packet / name
        require(path.stat().st_size == size, f"size mismatch for {name}")
        require(sha256(path) == sha, f"digest mismatch for {name}")


def copy_of(image):
    """The image with the one changed instruction."""
    data = bytearray(image)
    require(data[:4] == b"NES\x1a" and data[4] == 2 and not data[6] & 4, "not the expected image")
    require(hashlib.sha256(data[16:16 + 32768]).hexdigest() == PRG, "another game program")
    at = 16 + COPY_AT - 0x8000
    data[at:at + len(COPY_CODE)] = COPY_CODE
    require(hashlib.sha256(data[16:16 + 32768]).hexdigest() == COPY_PRG, "the copy differs")
    return bytes(data)


def checkers(record):
    """The digests of the proved checkers that printed the lines of this record."""
    return [record["checker_sha256"], *record.get("also_checked_by", [])]


def replay(record, packet, checker, image, threads=1):
    require(sha256(checker) in checkers(record), "checker digest mismatch")
    if not record.get("copy"):
        return run_cases(record, packet, checker, lambda case: image, threads)
    with tempfile.TemporaryDirectory() as folder:
        changed = Path(folder) / "copy.nes"
        changed.write_bytes(copy_of(image.read_bytes()))
        run_cases(record, packet, checker,
                  lambda case: image if case == "real" else changed, threads)


def run_cases(record, packet, checker, image_for, threads):
    for case in cases(record):
        print(f"Checking {case}", flush=True)
        cmd = [str(checker), str(image_for(case))] + run_arguments(record, case, threads)
        run = subprocess.run(cmd, cwd=packet, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        code = 0 if case == "claim" else 1
        said = run.stdout.decode("ascii", "replace")
        if case == "real":
            good = said.endswith("\n") and is_refusal(said[:-1])
        elif case == "more" and raises_first_book(record):
            book = value_of_first(record["checks"][case]["args"], "--gate-joint")
            good = said.endswith("\n") and is_short(said[:-1], book)
        else:
            good = said == record["checks"][case]["result"] + "\n"
        if run.returncode != code or not good:
            raise ValueError(f"{case} returned {run.returncode}, output={run.stdout!r}")
        print(said, end="", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lower", type=int, help="checked frame count")
    parser.add_argument("--compact", action="store_true",
                        help="use the separately checked compact packet for this bound")
    parser.add_argument("--unfinished", action="store_true",
                        help="the statement about play in which 1-1 isn't finished (see README.md)")
    parser.add_argument("--manifest", action="store_true", help="write PACKET.sha256 to stdout")
    parser.add_argument("--from-lower", type=int, help="compare inputs to an original checkpoint")
    parser.add_argument("--packet", type=Path, help="verify the contents of this input directory")
    parser.add_argument("--checker", type=Path, help="run this exact liftcheck binary")
    parser.add_argument("--image", type=Path, help="local iNES image for the replay")
    parser.add_argument("--threads", type=int, default=cores(),
                        help="threads for the checks from 769 on (default: all cores, at most 14)")
    opt = parser.parse_args()
    if opt.manifest and (opt.packet or opt.from_lower is not None or opt.checker or opt.image):
        parser.error("--manifest is a separate export")
    if opt.checker or opt.image:
        if not (opt.checker and opt.image and opt.packet):
            parser.error("replay needs --packet, --checker and --image together")
    if opt.threads < 1:
        parser.error("--threads needs a number above 0")
    if opt.compact and opt.unfinished:
        parser.error("--compact and --unfinished name different records")
    record = load(opt.lower, compact=opt.compact, unfinished=opt.unfinished)
    if opt.manifest:
        sys.stdout.buffer.write(manifest(record))
        return
    files = record["files"]
    variant = " (compact)" if opt.compact else " without finishing 1-1" if opt.unfinished else ""
    print(f"{opt.lower} frames{variant}, {len(files)} inputs, {sum(x[1] for x in files):,} bytes")
    if opt.from_lower is not None:
        old = {row[2] for row in load(opt.from_lower)["files"]}
        need = [size for _, size, sha in files if sha not in old]
        print(f"Absent from {opt.from_lower} by digest: {len(need)} inputs, {sum(need):,} bytes")
    if opt.packet:
        check_files(record, opt.packet)
        print("All input sizes and hashes match")
    if opt.checker:
        replay(record, opt.packet, opt.checker.resolve(), opt.image.resolve(strict=True),
               opt.threads)
        print("Claim and all controls matched" if opt.unfinished
              else "Claim and both controls matched")
    else:
        print("Checker not run")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        sys.exit(f"checkpoint error: {exc}")
