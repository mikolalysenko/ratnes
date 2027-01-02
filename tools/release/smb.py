"""Build sentar's picture kernels and optional SMB lift in one shared library."""
import argparse
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.sentar.smb_lift import SIZES


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    p.add_argument("--cc", default="cc")
    p.add_argument("--msvc", action="store_true", help="export sentar's C interface with the Microsoft linker")
    p.add_argument("--flag", action="append", default=[])
    args = p.parse_args()
    src = ROOT / "tools" / "lift" / "exact"
    args.output.parent.mkdir(parents=True, exist_ok=True)
    cmd = [args.cc, "-std=gnu11", "-O3", "-shared"]
    if args.output.suffix != ".dll":
        cmd.append("-fPIC")
    elif args.msvc:
        for symbol in ("state_size", "rom_size", "lift_load_rom_mem", "lift_init", "lift_step_fast",
                       "sentar_rgb", "sentar_loss", "sentar_outliers", "sentar_luma", "sentar_delta"):
            cmd.append("-Wl,/export:" + symbol)
    subprocess.run(cmd + args.flag + ["-I", str(src), "-o", str(args.output),
                                     str(src / "lift.c"), str(ROOT / "tools/video/pixels.c"),
                                     "-x", "c", "-"], input=SIZES, check=True)


if __name__ == "__main__":
    main()
