"""Build the optional NROM analysis tool with the same interpreter as lift-exact."""
import argparse
import os
from pathlib import Path
import subprocess


def build(output):
    here = Path(__file__).resolve().parent
    target = Path(output).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([
        os.environ.get("CC", "cc"), "-O3", "-std=gnu11", "-Wall", "-Wextra",
        "-I../exact", "-pthread", "main.c", "core.c", "contract.c", "padload.c",
        "-lm", "-o", target,
    ], cwd=here, check=True)
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="path for the sym2 executable")
    print(build(parser.parse_args().output))
