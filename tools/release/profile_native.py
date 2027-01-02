"""Train the native builds on generated test cartridges. No game files required."""
import os
from pathlib import Path
import re
import subprocess
import tarfile

from runtime import asset


def profdata(rustc, folder):
    """Use the compiler's own LLVM tools without changing the host toolchain."""
    if os.environ.get("LLVM_PROFDATA"):
        return os.environ["LLVM_PROFDATA"]
    version = subprocess.check_output([rustc, "-vV"], text=True)
    host = next(line.split()[1] for line in version.splitlines() if line.startswith("host: "))
    sysroot = Path(subprocess.check_output([rustc, "--print", "sysroot"], text=True).strip())
    name = "llvm-profdata.exe" if os.name == "nt" else "llvm-profdata"
    path = sysroot / "lib" / "rustlib" / host / "bin" / name
    if path.is_file():
        return path
    manifest = sysroot / "lib/rustlib/multirust-channel-manifest.toml"
    if not manifest.is_file():
        raise RuntimeError("Set LLVM_PROFDATA to a matching llvm-profdata executable")
    # rustup records the distribution URL and checksum for every component.
    section = manifest.read_text(encoding="utf-8").split(f"[pkg.llvm-tools-preview.target.{host}]\n")[1]
    fields = dict(re.findall(r'^xz_(url|hash) = "([^"]+)"$', section.split("\n[")[0], re.M))
    source = {"url": fields["url"], "sha256": fields["hash"]}
    if not source["url"].startswith("https://static.rust-lang.org/dist/"):
        raise ValueError("unexpected LLVM tools source")
    archive = asset(folder, source, True)
    for file in ["bin/" + name] + (["lib/libLLVM.dylib"] if host.endswith("-darwin") else []):
        target = folder / file
        target.parent.mkdir(exist_ok=True)
        with tarfile.open(archive, "r:xz") as bundle:
            member = next(m for m in bundle if m.isfile() and m.name.endswith("/" + host + "/" + file))
            target.write_bytes(bundle.extractfile(member).read())
        target.chmod(0o755)
    return folder / "bin" / name


def examples():
    from parity import programs
    from test_host import controller_log_rom, always_poll_rom
    from tools.sentar.demo import sprite_rom

    for image in (sprite_rom(), controller_log_rom(), always_poll_rom()):
        yield image, [], 240
    for i, (name, image, options) in enumerate(programs()):
        if name in ("sound", "copies", "mmc5", "prerender 0 ntsc", "oam 0 ntsc"):
            yield image, options, 144
        elif i % 7 == 0:
            yield image, options, 68


def train(exe, folder):
    game = folder / "train.nes"
    frames = count = 0
    for image, options, n in examples():
        game.write_bytes(image)
        args = [exe, "run", game, *options, "--frames", str(n)]
        if count % 2:
            args.extend(("--wav", folder / "sound.wav"))
        if count % 5 == 1:
            args.extend(("--draw-all", "--hash-every", "10"))
        subprocess.run(args, check=True, stdout=subprocess.DEVNULL, timeout=60)
        count += 1
        frames += n
    print("Profiled", frames, "frames of", count, "programs", flush=True)
    # parity adds the checkout's tests directory to the search path.
    from test_search import write_empty_rnm, build_grid_game

    game.write_bytes(build_grid_game())
    movie = folder / "start.rnm"
    write_empty_rnm(movie)
    args = [exe, "search", game, "--start-movie", movie, "--buttons", "-,R,L,U,D,RA,RB,A,B,DA",
            "--beam", "16", "--score", "0010+0011", "--max-depth", "8", "--goal", "eq:0010:FF",
            "--threads", "2"]
    result = subprocess.run(args, stdout=subprocess.PIPE, timeout=90)
    if result.returncode != 1 or b"not found" not in result.stdout:
        raise ValueError("unexpected training search")
    print("Profiled an eight-layer beam", flush=True)
