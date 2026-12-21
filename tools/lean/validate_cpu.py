#!/usr/bin/env python3
"""Run SingleStepTests `nes6502` v1 cases through the Lean CPU model checker."""

from __future__ import annotations

import argparse
import json
import pathlib
import struct
import subprocess
import sys
from typing import Dict, Iterator, List, Optional, Tuple


HEADER = struct.Struct("<4sB3x")
HEADER_BYTES = HEADER.pack(b"CCHK", 1)


def iter_json_objects(path: pathlib.Path, limit: Optional[int]) -> Iterator[dict]:
    """Stream top-level JSON objects from a SingleStepTests JSON array file."""
    decoder = json.JSONDecoder()
    count = 0
    buf = ""
    pos = 0
    started = False
    chunk_size = 65536
    with path.open("r", encoding="utf-8") as f:
        while True:
            if limit is not None and count >= limit:
                return
            if pos >= len(buf) - 1024:
                chunk = f.read(chunk_size)
                if chunk:
                    buf = buf[pos:] + chunk
                    pos = 0
                elif pos >= len(buf):
                    return
            while pos < len(buf) and buf[pos] in " \t\r\n,[":
                if buf[pos] == "[":
                    started = True
                pos += 1
            if pos >= len(buf):
                chunk = f.read(chunk_size)
                if not chunk:
                    return
                buf = chunk
                pos = 0
                continue
            if started and buf[pos] == "]":
                return
            try:
                obj, end = decoder.raw_decode(buf, pos)
            except json.JSONDecodeError:
                chunk = f.read(chunk_size)
                if not chunk:
                    raise
                buf = buf[pos:] + chunk
                pos = 0
                continue
            pos = end
            count += 1
            yield obj


def encode_case(opcode: int, obj: dict) -> bytes:
    """Encode one SingleStepTests case into the `CCHK` v1 binary record format."""
    name = obj.get("name", "").encode("ascii", "replace")[:255]
    ini = obj["initial"]
    fin = obj["final"]
    init_ram = ini["ram"]
    final_ram = fin["ram"]
    cycles = obj["cycles"]

    out = bytearray()
    out.append(opcode)
    out.append(len(name))
    out.extend(name)
    out.extend(
        struct.pack(
            "<HBBBBB",
            ini["pc"],
            ini["s"],
            ini["a"],
            ini["x"],
            ini["y"],
            ini["p"],
        )
    )
    out.extend(
        struct.pack(
            "<HBBBBB",
            fin["pc"],
            fin["s"],
            fin["a"],
            fin["x"],
            fin["y"],
            fin["p"],
        )
    )
    out.extend(struct.pack("<H", len(init_ram)))
    for addr, val in init_ram:
        out.extend(struct.pack("<HB", addr, val))
    out.extend(struct.pack("<H", len(final_ram)))
    for addr, val in final_ram:
        out.extend(struct.pack("<HB", addr, val))
    out.extend(struct.pack("<H", len(cycles)))
    for addr, data, direction in cycles:
        out.extend(struct.pack("<HBB", addr, data, 1 if direction == "write" else 0))
    return bytes(out)


def encode_file(opcode: int, path: pathlib.Path, limit: Optional[int]) -> Tuple[bytes, int]:
    buf = bytearray(HEADER_BYTES)
    count = 0
    for obj in iter_json_objects(path, limit):
        buf.extend(encode_case(opcode, obj))
        count += 1
    return bytes(buf), count


def run_directory(
    checker: pathlib.Path,
    trace_dir: pathlib.Path,
    limit: int,
    opcodes: Optional[List[int]] = None,
    ane_magic: int = 0xEE,
    lxa_magic: int = 0xEE,
) -> Tuple[int, int, Dict[int, Tuple[int, int, str]]]:
    total_cases = 0
    total_passed = 0
    failures: Dict[int, Tuple[int, int, str]] = {}
    targets = opcodes if opcodes is not None else list(range(256))
    cmd = [
        str(checker),
        "--ane-magic",
        f"{ane_magic:02X}",
        "--lxa-magic",
        f"{lxa_magic:02X}",
    ]

    for op in targets:
        path = trace_dir / f"{op:02x}.json"
        payload, count = encode_file(op, path, limit)
        done = subprocess.run(
            cmd,
            input=payload,
            capture_output=True,
            timeout=120,
        )
        out = (done.stdout + done.stderr).decode("utf-8", "replace").strip()
        total_cases += count
        # Parse "ratnes-cpu-check: passed P/T cases (F failed)"
        passed = 0
        for line in out.splitlines():
            if line.startswith("ratnes-cpu-check: passed "):
                frac = line.split()[2]
                p_str, _ = frac.split("/")
                passed = int(p_str)
        total_passed += passed
        if passed < count or done.returncode != 0:
            first_fail = ""
            for line in out.splitlines():
                if line.startswith("FAIL "):
                    first_fail = line
                    break
            failures[op] = (passed, count, first_fail or out)

    return total_passed, total_cases, failures


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--checker",
        type=pathlib.Path,
        default=pathlib.Path(__file__).resolve().parents[2]
        / "lean"
        / ".lake"
        / "build"
        / "bin"
        / "ratnes-cpu-check",
        help="Path to built `ratnes-cpu-check` executable",
    )
    ap.add_argument(
        "--traces",
        type=pathlib.Path,
        required=True,
        help="Directory containing SingleStepTests `nes6502/v1` `XX.json` files",
    )
    ap.add_argument(
        "--cases",
        type=int,
        default=200,
        help="Cases per opcode (default: 200)",
    )
    ap.add_argument(
        "--opcodes",
        nargs="*",
        default=None,
        help="Optional hex opcodes to test (e.g. 00 69 a9); default all 256",
    )
    ap.add_argument(
        "--ane-magic",
        default="EE",
        help="Hex magic constant for ANE ($8B) (default: EE, matching SingleStepTests nes6502/v1)",
    )
    ap.add_argument(
        "--lxa-magic",
        default="EE",
        help="Hex magic constant for LXA ($AB) (default: EE, matching SingleStepTests nes6502/v1)",
    )
    args = ap.parse_args()
    ops = [int(x, 16) for x in args.opcodes] if args.opcodes else None
    ane_magic = int(args.ane_magic, 16) & 0xFF
    lxa_magic = int(args.lxa_magic, 16) & 0xFF

    passed, total, failures = run_directory(
        args.checker, args.traces, args.cases, ops, ane_magic, lxa_magic
    )
    print(f"Total: passed {passed}/{total} cases across {len(ops) if ops else 256} opcodes")
    print(f"Opcodes passing 100%: {(len(ops) if ops else 256) - len(failures)}/{len(ops) if ops else 256}")
    if failures:
        print(f"Failing opcodes ({len(failures)}):")
        for op, (p, t, reason) in sorted(failures.items()):
            print(f"  {op:02X}: {p}/{t}  {reason}")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
