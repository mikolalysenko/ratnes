"""CLI and emulator runners for hardware comparison probes.

Locations come from environment variables or CLI flags, with defaults using `~`:
  RATNES_REF_MESEN  default: ~/.cache/ratnes/ref/mesen-2.1.1/Mesen.app/Contents/MacOS/Mesen
  RATNES_REF_MAME   default: mame (on PATH)
  RATNES_PROBES_DIR default: ~/.cache/ratnes/work/probes
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

COMPARE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if COMPARE_DIR not in sys.path:
    sys.path.insert(0, COMPARE_DIR)

import mesen_home  # noqa: E402

from . import DONE_HI, DONE_LO, DONE_MAGIC, PROBES, PROBES_BY_NAME, build_probe, extract_ranges, peek_addrs

DEFAULT_MESEN = "~/.cache/ratnes/ref/mesen-2.1.1/Mesen.app/Contents/MacOS/Mesen"
DEFAULT_WORK = "~/.cache/ratnes/work/probes"
DEFAULT_EXPECTED = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))),
    "tests", "expected", "probes.json",
)

MESEN_LUA = r"""
local out_path = os.getenv("PROBE_RAM_OUT")
local max_frames = tonumber(os.getenv("PROBE_FRAMES")) or 120
local frames = 0
emu.addEventCallback(function()
    frames = frames + 1
    local d0 = emu.read(0x03FE, emu.memType.nesInternalRam)
    local d1 = emu.read(0x03FF, emu.memType.nesInternalRam)
    if (d0 == 0xD0 and d1 == 0x0D) or frames >= max_frames then
        local out = io.open(out_path, "wb")
        local t = {}
        for a = 0, 2047 do
            t[#t + 1] = string.char(emu.read(a, emu.memType.nesInternalRam))
        end
        out:write(table.concat(t))
        out:close()
        emu.stop(0)
    end
end, emu.eventType.endFrame)
"""


def find_mesen(override=None):
    path = os.path.expanduser(override or os.environ.get("RATNES_REF_MESEN", DEFAULT_MESEN))
    return path if os.path.isfile(path) else None


def find_mame(override=None):
    cand = override or os.environ.get("RATNES_REF_MAME", "mame")
    expanded = os.path.expanduser(cand)
    if os.path.isfile(expanded):
        return expanded
    return shutil.which(cand)


def run_mesen(probe, rom_path, mesen_bin, timeout=60):
    with tempfile.TemporaryDirectory() as td:
        lua_path = os.path.join(td, "dump.lua")
        ram_path = os.path.join(td, "ram.bin")
        with open(lua_path, "w") as f:
            f.write(MESEN_LUA)
        env = os.environ.copy()
        env["PROBE_RAM_OUT"] = ram_path
        env["PROBE_FRAMES"] = str(probe["frames"])
        # A new, empty Mesen home per run (mesen_home.py): no save of an
        # earlier run reaches this one.
        with mesen_home.isolated_mesen(mesen_bin) as run_bin:
            proc = subprocess.run(
                [
                    run_bin,
                    "--testrunner",
                    lua_path,
                    rom_path,
                    "--nes.autoConfigureInput=false",
                    "--nes.port1.type=NesController",
                    "--nes.port2.type=NesController",
                ],
                env=env,
                capture_output=True,
                timeout=timeout,
            )
        if not os.path.isfile(ram_path):
            raise RuntimeError(
                f"Mesen produced no RAM dump for {probe['name']} "
                f"(rc={proc.returncode}): {proc.stderr.decode(errors='replace')}"
            )
        with open(ram_path, "rb") as f:
            ram = f.read()
    if len(ram) != 2048:
        raise RuntimeError(f"Expected 2048 bytes from Mesen, got {len(ram)}")
    data, done = extract_ranges(probe, ram)
    return {"name": probe["name"], "emulator": "mesen", "done": done, "data": data}


def run_ratnes_local(probe, rom_path, ratnes_bin, timeout=120, alignment=0):
    addrs = ",".join(f"{a:04X}" for a in peek_addrs(probe))
    cmd = [ratnes_bin, "run", rom_path, "--frames", str(probe["frames"]), "--peek", addrs]
    with tempfile.TemporaryDirectory() as td:
        if alignment != 0:
            rnm_path = os.path.join(td, "align.rnm")
            with open(rnm_path, "w", encoding="utf-8") as f:
                f.write(
                    "rnm 1\n"
                    "region ntsc\n"
                    "power-on.ram fill:00\n"
                    f"power-on.alignment {alignment}\n"
                    "port0 gamepad\n"
                    "port1 gamepad\n"
                    "port2 none\n"
                )
            cmd.extend(["--movie", rnm_path, "--force"])
        proc = subprocess.run(
            cmd,
            capture_output=True,
            timeout=timeout,
        )
    if proc.returncode != 0:
        raise RuntimeError(
            f"ratnes exited {proc.returncode} for {probe['name']}: "
            f"{proc.stderr.decode(errors='replace')}"
        )
    ram = bytearray(2048)
    for line in proc.stdout.decode().splitlines():
        if line.startswith("peek "):
            kv = line[5:].strip()
            k, v = kv.split("=")
            ram[int(k, 16)] = int(v, 16)
    data, done = extract_ranges(probe, ram)
    return {"name": probe["name"], "emulator": "ratnes", "done": done, "data": data}


def load_expected(path):
    if not os.path.isfile(path):
        return {"format": "probes-1", "probes": {}}
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_expected(path, doc):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=2)
        f.write("\n")


def write_roms(out_dir, names=None):
    os.makedirs(out_dir, exist_ok=True)
    selected = [PROBES_BY_NAME[n] for n in names] if names else PROBES
    paths = []
    for p in selected:
        path = os.path.join(out_dir, f"{p['name']}.nes")
        with open(path, "wb") as f:
            f.write(p["builder"]())
        paths.append((p, path))
    return paths


def main(argv=None):
    parser = argparse.ArgumentParser(description="Build and run hardware comparison probes.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_build = sub.add_parser("build", help="Write probe .nes ROMs to a directory")
    p_build.add_argument("--out", default=os.path.join(os.path.expanduser(os.environ.get("RATNES_PROBES_DIR", DEFAULT_WORK)), "roms"))
    p_build.add_argument("probes", nargs="*")

    p_mesen = sub.add_parser("mesen", help="Build and run probes in Mesen 2")
    p_mesen.add_argument("--mesen", default=None)
    p_mesen.add_argument("--work", default=os.path.expanduser(os.environ.get("RATNES_PROBES_DIR", DEFAULT_WORK)))
    p_mesen.add_argument("--json", dest="json_out", default=None)
    p_mesen.add_argument("probes", nargs="*")

    p_ratnes = sub.add_parser("ratnes", help="Build and run probes with a local ratnes binary")
    p_ratnes.add_argument("--bin", dest="ratnes_bin", required=True)
    p_ratnes.add_argument("--work", default=os.path.expanduser(os.environ.get("RATNES_PROBES_DIR", DEFAULT_WORK)))
    p_ratnes.add_argument("--json", dest="json_out", default=None)
    p_ratnes.add_argument("--alignment", type=int, default=0)
    p_ratnes.add_argument("probes", nargs="*")

    p_record = sub.add_parser("record", help="Run probes in ratnes and rewrite the ratnes half of tests/expected/probes.json")
    p_record.add_argument("--bin", dest="ratnes_bin", default=os.environ.get("RATNES", "build/ratnes-dev"))
    p_record.add_argument("--work", default=os.path.expanduser(os.environ.get("RATNES_PROBES_DIR", DEFAULT_WORK)))
    p_record.add_argument("--expected", default=DEFAULT_EXPECTED)
    p_record.add_argument("probes", nargs="*")

    p_check = sub.add_parser("check-mame", help="Check whether MAME is available")
    p_check.add_argument("--mame", default=None)

    args = parser.parse_args(argv)

    if args.cmd == "build":
        paths = write_roms(args.out, args.probes or None)
        for p, path in paths:
            print(f"{p['name']}\t{p['frames']}\t{path}")
        return 0

    if args.cmd == "check-mame":
        m = find_mame(args.mame)
        if m:
            print(m)
            return 0
        print("MAME not found on PATH or RATNES_REF_MAME", file=sys.stderr)
        return 1

    if args.cmd == "mesen":
        mesen_bin = find_mesen(args.mesen)
        if not mesen_bin:
            print("Mesen not found (set RATNES_REF_MESEN or --mesen)", file=sys.stderr)
            return 1
        rom_dir = os.path.join(args.work, "roms")
        paths = write_roms(rom_dir, args.probes or None)
        results = {}
        for p, path in paths:
            res = run_mesen(p, path, mesen_bin)
            results[p["name"]] = res
            status = "DONE" if res["done"] else "TIMEOUT"
            summary = " ".join(
                f"{k}=[{','.join(f'{v:02X}' for v in vals)}]"
                for k, vals in res["data"].items()
            )
            print(f"{p['name']}: {status} {summary}")
        if args.json_out:
            os.makedirs(os.path.dirname(os.path.abspath(args.json_out)), exist_ok=True)
            with open(args.json_out, "w") as f:
                json.dump(results, f, indent=2)
        return 0

    if args.cmd == "ratnes":
        rom_dir = os.path.join(args.work, "roms")
        paths = write_roms(rom_dir, args.probes or None)
        results = {}
        for p, path in paths:
            res = run_ratnes_local(p, path, args.ratnes_bin, alignment=args.alignment)
            results[p["name"]] = res
            status = "DONE" if res["done"] else "TIMEOUT"
            summary = " ".join(
                f"{k}=[{','.join(f'{v:02X}' for v in vals)}]"
                for k, vals in res["data"].items()
            )
            print(f"{p['name']}: {status} {summary}")
        if args.json_out:
            os.makedirs(os.path.dirname(os.path.abspath(args.json_out)), exist_ok=True)
            with open(args.json_out, "w") as f:
                json.dump(results, f, indent=2)
        return 0

    if args.cmd == "record":
        rom_dir = os.path.join(args.work, "roms")
        paths = write_roms(rom_dir, args.probes or None)
        doc = load_expected(args.expected)
        doc.setdefault("format", "probes-1")
        doc.setdefault("probes", {})
        for p, path in paths:
            res = run_ratnes_local(p, path, args.ratnes_bin)
            if not res["done"]:
                raise RuntimeError(f"{p['name']} did not write done marker")
            entry = doc["probes"].get(p["name"], {})
            entry["ratnes"] = res["data"]
            doc["probes"][p["name"]] = entry
            summary = " ".join(
                f"{k}=[{','.join(f'{v:02X}' for v in vals)}]"
                for k, vals in res["data"].items()
            )
            print(f"recorded {p['name']}: {summary}")
        # Keep probe order matching PROBES.
        ordered = {p["name"]: doc["probes"][p["name"]] for p in PROBES if p["name"] in doc["probes"]}
        doc["probes"] = ordered
        save_expected(args.expected, doc)
        print(f"wrote {args.expected}")
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
