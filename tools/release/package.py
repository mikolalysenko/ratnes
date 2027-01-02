"""Assemble a portable distribution from built programs and pinned runtime archives."""
import argparse
import gzip
from hashlib import sha256
import io
from pathlib import Path, PurePosixPath
import re
import sys
import tarfile
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.release.runtime import ASSETS, digest, runtime_files
from tools.sentar import __version__


def binary_target(data):
    if data[:6] == b"\x7fELF\x02\x01" and data[18:20] == b">\x00":
        return "linux-x86_64"
    if data[:4] == b"\xcf\xfa\xed\xfe":
        return {0x100000C: "macos-arm64", 0x1000007: "macos-x86_64"}.get(int.from_bytes(data[4:8], "little"))
    if data[:2] == b"MZ":
        p = int.from_bytes(data[60:64], "little")
        if data[p:p+6] == b"PE\x00\x00\x64\x86":
            return "windows-x86_64"
    return None


def check_windows_runtime(name, data):
    """Reject references to a separately installed Visual C++ runtime in our own programs."""
    # Import names are zero-terminated. Build hosts typically have these DLLs
    # installed, so simply running on a host can mask a missing dependency.
    dependency = re.search(rb"(?:vcruntime|msvcp|msvcr|concrt)[0-9][a-z0-9_]*\.dll\x00", data, re.I)
    if dependency:
        dll = dependency[0][:-1].decode("ascii")
        raise ValueError(f"{name} references {dll}. Link the Windows runtime statically.")


def programs(args):
    windows = args.target.startswith("windows")
    exe = ".exe" if windows else ""
    ext = ".dll" if windows else ".dylib" if args.target.startswith("macos") else ".so"
    for name in ("sentar" + exe, "ratnes-route" + exe, "probe" + exe, "sentar-lift" + ext):
        yield ("app/" if name.startswith(("probe", "sentar-lift")) else "") + name, (args.bin / name).read_bytes()
    if args.target != "linux-x86_64":
        yield "ratnes" + exe, (args.bin / ("ratnes" + exe)).read_bytes()
        return
    # Use the two hosted binaries directly, without relinking or stripping.
    with tarfile.open(args.checked, "r:gz") as archive:
        hashes = archive.extractfile("SHA256SUMS").read().decode().splitlines()
        for name in ("ratnes", "liftcheck"):
            data = archive.extractfile(name).read()
            if not any(line.split() == [sha256(data).hexdigest(), name] for line in hashes):
                raise ValueError(f"missing or invalid checksum for {name}")
            yield name, data


def files(folder, dest):
    if not folder.is_dir():
        raise ValueError(f"not a directory: {folder}")
    for path in sorted(folder.rglob("*")):
        if not path.is_file() or path.name.startswith("."):
            continue
        yield dest + "/" + path.relative_to(folder).as_posix(), path.read_bytes()


def application():
    guide = (ROOT / "docs/guide.html").read_bytes()
    yield "guide.html", (guide.replace(b'href="quickstart.md"', b'href="README.md"')
                         .replace(b'href="../tools/release/README.md"', b'href="BUILD.txt"'))
    yield "app/smoke.py", (ROOT / "tools/release/smoke.py").read_bytes()
    yield "app/check_pixels.py", (ROOT / "tools/release/check_pixels.py").read_bytes()
    for module in ("sentar", "video"):
        for p in sorted((ROOT / "tools" / module).iterdir()):
            if p.is_file() and p.suffix in (".py", ".js", ".html") and not p.name.startswith("."):
                yield "app/" + p.relative_to(ROOT).as_posix(), p.read_bytes()
    for rel in ("lifts/smb.json", "lifts/smb-combo.json", "examples/klmz-1080m.rnm"):
        yield "app/tools/sentar/" + rel, (ROOT / "tools" / "sentar" / rel).read_bytes()
    for name in ("src/known.rt", "tools/bench/beam.py", "tools/bench/speed.py",
                 "tools/kit/__init__.py", "tools/kit/cpu.py", "tools/kit/image.py",
                 "tools/kit/pads.py", "tools/movie/bk2_to_rnm.py"):
        yield "app/" + name, (ROOT / name).read_bytes()
    for p in sorted((ROOT / "tools/route").iterdir()):
        if not p.name.startswith(".") and p.suffix in (".py", ".c", ".cl", ".h"):
            yield "app/tools/route/" + p.name, p.read_bytes()


def licenses(args):
    yield "LICENSE", (ROOT / "LICENSE").read_bytes()
    yield "notices/rust/COPYRIGHT-library.html", (args.rust_doc / "COPYRIGHT-library.html").read_bytes()
    yield from files(args.rust_doc / "licenses", "notices/rust/licenses")
    if args.target == "linux-x86_64":
        with tarfile.open(args.checked, "r:gz") as archive:
            for member in archive:
                if member.name.startswith("notices/") and member.isfile():
                    yield "notices/checked/" + member.name[8:], archive.extractfile(member).read()
    elif args.target == "windows-x86_64" and args.mingw:
        yield "notices/mingw/LICENSE.TXT", (args.mingw / "LICENSE.TXT").read_bytes()
        yield from files(args.mingw / "x86_64-w64-mingw32/share/mingw32", "notices/mingw")


def contents(args):
    linux = args.target == "linux-x86_64"
    info = [f"ratnes and sentar {__version__}", args.target,
            "Source https://github.com/mikolalysenko/ratnes/tree/" + args.revision,
            "ratnes comes from the checked Rattle build." if linux else
            "ratnes is an unverified native Rust build of the Rust-dialect sources.",
            "The translated planner, sentar launcher, observer, SMB library and analysis tools are outside the proof.",
            "See README.md for requirements, commands and limits.",
            "The notices directory and app/numpy-*.dist-info contain third-party licenses.", ""]
    if linux:
        info.append("Checked artifact SHA-256 " + digest(args.checked))
        pin = (ROOT / "tools/rattle-source.sh").read_text(encoding="utf-8")
        revision, = re.findall(r"^ref=([0-9a-f]{40})$", pin, re.MULTILINE)
        info.append("Rattle source https://github.com/anthropics/rattle/tree/" + revision)
    elif args.pgo:
        info.append("Native ratnes uses full LTO and profile-guided optimization on synthetic programs.")
    if args.rust_version:
        info.append("Native programs built with " + args.rust_version)
    if args.cc_version:
        info.append("Sentar picture and SMB library built with " + args.cc_version)
    for src in ASSETS[args.target].values():
        info.extend([src["url"], "SHA-256 " + src["sha256"]])
    yield "BUILD.txt", ("\n".join(info) + "\n").encode()
    yield "README.md", (ROOT / "docs/quickstart.md").read_bytes()
    for name, data in programs(args):
        if binary_target(data) != args.target:
            raise ValueError(f"wrong executable architecture for {name}")
        if args.target.startswith("windows"):
            check_windows_runtime(name, data)
        yield name, data
    yield from application()
    yield from licenses(args)
    yield from runtime_files(args.target, args.assets, args.download)


def checked_files(args):
    paths = set()
    hashes = []
    for name, data in contents(args):
        path = PurePosixPath(name)
        if (path.is_absolute() or ".." in path.parts or "\\" in name or ":" in name
                or str(path) != name or name.casefold() in paths or path.name.startswith("._")
                or path.suffix.lower() in (".nes", ".fds", ".unf", ".unif", ".sav", ".pyc")):
            raise ValueError(f"unexpected or duplicate file {name}")
        if name in ("python/bin/python3.13", "python/python.exe") and binary_target(data) != args.target:
            raise ValueError("wrong Python architecture")
        paths.add(name.casefold())
        hashes.append(f"{sha256(data).hexdigest()}  {name}\n")
        yield name, data
    if not {"python/bin/python3.13", "python/python.exe"}.intersection(paths):
        raise ValueError("missing Python executable")
    yield "SHA256SUMS", "".join(sorted(hashes)).encode()


def pack(args, name):
    if args.target.startswith("windows"):
        output = args.out / (name + ".zip")
        with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as z:
            for rel, data in checked_files(args):
                info = zipfile.ZipInfo(name + "/" + rel)
                info.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(info, data)
    else:
        output = args.out / (name + ".tar.gz")
        with output.open("wb") as f, gzip.GzipFile(filename="", fileobj=f, mode="wb", mtime=0, compresslevel=6) as gz:
            with tarfile.open(fileobj=gz, mode="w|") as tar:
                for rel, data in checked_files(args):
                    info = tarfile.TarInfo(name + "/" + rel)
                    programs = ("ratnes", "sentar", "ratnes-route", "app/probe", "liftcheck", "python/bin/python3.13")
                    info.mode = 0o755 if rel in programs else 0o644
                    info.size = len(data)
                    tar.addfile(info, io.BytesIO(data))
    return output


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("target", choices=sorted(ASSETS))
    p.add_argument("--bin", type=Path, required=True, help="directory with the native programs")
    p.add_argument("--assets", type=Path, required=True, help="local runtime archives")
    p.add_argument("--download", action="store_true", help="fetch any missing pinned assets")
    p.add_argument("--rust-doc", required=True, type=Path, help="Rust toolchain's share/doc/rust")
    p.add_argument("--rust-version", help="version of the native Rust compiler")
    p.add_argument("--cc-version", help="version of the C compiler")
    p.add_argument("--mingw", type=Path, help="LLVM-MinGW root for Windows license notices")
    p.add_argument("--msvc", action="store_true", help="Windows programs built with the Microsoft toolchain")
    p.add_argument("--pgo", action="store_true", help="native ratnes was trained with profile_native.py")
    p.add_argument("--checked", type=Path, help="ratnes-linux-x86_64.tar.gz from ratnes-checked")
    p.add_argument("--revision", required=True, help="source commit ID")
    p.add_argument("--out", required=True, type=Path)
    args = p.parse_args()
    if not re.fullmatch("[0-9a-f]{40}", args.revision):
        p.error("provide a full commit ID")
    if args.target.startswith("windows") and not (args.mingw or args.msvc):
        p.error("Windows requires --mingw or --msvc")
    if args.target.startswith("linux") and not args.checked:
        p.error("Linux requires --checked")
    args.out.mkdir(parents=True, exist_ok=True)
    output = pack(args, f"ratnes-sentar-{__version__}-{args.target}")
    print(f"{digest(output)}  {output.name}")


if __name__ == "__main__":
    main()
