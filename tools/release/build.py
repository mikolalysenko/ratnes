"""Build and test a distribution on its target operating system."""
import argparse
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

from runtime import ASSETS
import profile_native

HERE = Path(__file__).resolve().parent


def run(script, *args):
    subprocess.run([sys.executable, "-B", HERE / script, *args], check=True)


def build(target, folder, rustc):
    windows = target.startswith("windows")
    linux = target.startswith("linux")
    suffix = ".exe" if windows else ""
    folder.mkdir(exist_ok=True, parents=True)
    test = folder / ("lane-tests" + suffix)
    subprocess.run([rustc, "--edition=2021", "-Funsafe-code", "--test", "-O", HERE / "lanes.rs",
                    "-o", test], check=True)
    subprocess.run([test], check=True)
    native = ["--sentar", folder / ("sentar" + suffix), "--probe", folder / ("probe" + suffix),
              "--planner", folder / ("ratnes-route" + suffix)]
    flags = ["--rustflag=--remap-path-prefix=" + str(Path.cwd()) + "=ratnes"]
    if windows:
        # The launchers, ratnes and app/probe.exe must start on a system
        # without Visual Studio. Python has its own app-local runtime DLLs.
        flags.extend(["--rustflag=-Clink-arg=/STACK:16777216", "--rustflag=-Ctarget-feature=+crt-static"])
    elif not linux:
        os.environ["MACOSX_DEPLOYMENT_TARGET"] = "11.0"
        flags.append("--rustflag=-Clink-arg=-Wl,-stack_size,0x1000000")
    if linux:
        run("native.py", *native, *flags)
    else:
        # Count only generated programs. Start with fresh counters every time.
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            work = Path(tmp).resolve()
            raw, profile = work / "counts", work / "train.profdata"
            raw.mkdir()
            exe = work / ("counted" + suffix)
            merge = profile_native.profdata(rustc, folder)
            run("native.py", "-o", exe, *flags, f"--rustflag=-Cprofile-generate={raw}")
            profile_native.train(exe, work)
            files = [p for p in raw.glob("*.profraw") if not p.name.startswith(".")]
            if not files:
                raise RuntimeError("no profile counts from training")
            subprocess.run([merge, "merge", "-o", profile, *files], check=True)
            run("native.py", *native, "-o", folder / ("ratnes" + suffix), *flags,
                f"--rustflag=-Cprofile-use={profile}")
    if windows:
        run("smb.py", folder / "sentar-lift.dll", "--cc", "clang", "--msvc")
    else:
        run("smb.py", folder / ("sentar-lift.so" if linux else "sentar-lift.dylib"))


def check(archive, results):
    with tempfile.TemporaryDirectory(prefix="ratnes release ") as tmp:
        shutil.unpack_archive(archive, tmp)
        root, = Path(tmp).iterdir()
        windows = os.name == "nt"
        python = root / ("python/python.exe" if windows else "python/bin/python3.13")
        subprocess.run([python, "-I", "-B", "-X", "utf8", root / "app/smoke.py", root, "--planner"], check=True)
        run("parity.py", "--ratnes", root / ("ratnes.exe" if windows else "ratnes"), results)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("target", choices=sorted(ASSETS))
    p.add_argument("--checked", type=Path, help="the checked Linux tarball for this same revision")
    p.add_argument("--revision", required=True)
    p.add_argument("--work", type=Path, required=True, help="directory for the programs and pinned assets")
    p.add_argument("--out", type=Path, required=True, help="empty directory for the archive and parity hashes")
    args = p.parse_args()
    if args.target.startswith("linux") and not args.checked:
        p.error("Linux requires --checked")
    if args.out.exists() and any(args.out.iterdir()):
        p.error("use an empty output directory")
    rustc = os.environ.get("RUSTC", "rustc")
    rust_version = subprocess.check_output([rustc, "-V"], text=True).strip()
    cc = "clang" if os.name == "nt" else "cc"
    cc_version = subprocess.check_output([cc, "--version"], text=True).splitlines()[0]
    print(platform.platform(), rust_version, cc_version, flush=True)
    docs = Path(subprocess.check_output([rustc, "--print", "sysroot"], text=True).strip()) / "share/doc/rust"
    folder = args.work / args.target
    build(args.target, folder, rustc)
    flags = ["--msvc"] if os.name == "nt" else []
    if args.checked:
        flags.extend(("--checked", args.checked))
    if not args.target.startswith("linux"):
        flags.append("--pgo")
    run("package.py", args.target, "--revision", args.revision, "--out", args.out, "--bin", folder,
        "--assets", args.work / "assets", "--download", "--rust-doc", docs,
        "--rust-version", rust_version, "--cc-version", cc_version, *flags)
    archive, = args.out.iterdir()
    check(archive, args.out / (args.target + ".json"))


if __name__ == "__main__":
    main()
