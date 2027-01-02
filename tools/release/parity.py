"""Collect hashes from the same synthetic programs on each release target."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT))
import test_far_looks as looks
import test_frames_boards as boards
import test_frames_mmc5 as mmc5
from test_board_nrom368 import padded_program
from test_frames_sound import restless_rom
from test_frames_copies import copying_rom


def programs():
    for group in (boards.SINGLE, boards.LATCHES, boards.KONAMI, boards.BANDAI, boards.FILES, boards.CHIPS):
        for name, config in group.items():
            yield name, boards.board_rom(*config), []
    for name, config in boards.MMC1_MULTI.items():
        yield name, boards.board_rom(*config, more=boards.MMC1_RMW), []
    for sub in (0, 3, 4):
        for region in ("ntsc", "pal", "dendy"):
            opts = ["--region", region]
            yield f"oam {sub} {region}", looks.oam_midline_rom(sub), opts
            yield f"prerender {sub} {region}", looks.prerender_rom(sub, region), opts
    yield "mmc5", mmc5.image(mmc5.MODES + mmc5.BANKS + mmc5.NAMES), []
    yield "sound", restless_rom(), []
    yield "copies", copying_rom(), []
    yield "padded nrom", padded_program(), []


def replay(exe, image, opts, folder):
    (folder / "program.nes").write_bytes(image)
    args = [exe, "run", "program.nes", *opts, "--frames", "24",
            "--save-state", "state", "--save-key", "key", "--wav", "audio.wav"]
    result = subprocess.run([*args, "--hash-every", "1"], cwd=folder, stdout=subprocess.PIPE, check=True, timeout=120)
    if result.stdout.count(b"sha256=") != 24:
        raise ValueError("missing picture hashes")
    hashes = {"program": sha256(image).hexdigest(), "pictures": sha256(result.stdout).hexdigest()}
    for name in ("state", "key", "audio.wav"):
        file = folder / name
        hashes[name] = sha256(file.read_bytes()).hexdigest()
        file.unlink()
    subprocess.run(args, cwd=folder, stdout=subprocess.PIPE, check=True, timeout=120)
    for name in ("state", "key", "audio.wav"):
        file = folder / name
        if sha256(file.read_bytes()).hexdigest() != hashes[name]:
            raise ValueError(f"running without pictures changed {name} for {hashes['program']}")
        file.unlink()
    return hashes


def collect(exe, path):
    with tempfile.TemporaryDirectory(prefix="release parity ") as d:
        results = {}
        for name, image, opts in programs():
            if name in results:
                raise ValueError(f"duplicate program name {name}")
            results[name] = replay(exe.resolve(), image, opts, Path(d))
    path.write_text(json.dumps(results, sort_keys=True, indent=2) + "\n", encoding="ascii")
    print(f"Collected {len(results)} programs and {len(results) * 24} picture hashes, audio, keys and states.")


def compare(files):
    reference = json.loads(files[0].read_bytes())
    if not reference:
        raise ValueError("missing reference results")
    for file in files[1:]:
        got = json.loads(file.read_bytes())
        if got != reference:
            differences = [key for key in sorted(reference.keys() | got.keys())
                           if reference.get(key) != got.get(key)]
            raise ValueError(f"{file} differs from {files[0]} on {differences}")
        print(f"{file} matches {files[0]} on all {len(reference)} programs.")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--ratnes", type=Path, help="collect from this executable, otherwise compare two or more files")
    p.add_argument("files", nargs="+", type=Path)
    args = p.parse_args()
    if args.ratnes and len(args.files) == 1:
        collect(args.ratnes, args.files[0])
    elif not args.ratnes and len(args.files) >= 2:
        compare(args.files)
    else:
        p.error("expected --ratnes EXE OUT or REFERENCE OTHER ...")
