"""Collect the Python runtime, its notices and NumPy for one release archive."""
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import tarfile
import urllib.request
import zipfile


ASSETS = json.loads(Path(__file__).with_suffix(".json").read_bytes())


def digest(path):
    h = sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def asset(folder, source, download):
    url = source["url"]
    path = folder / url.rsplit("/", 1)[1]
    if not path.exists() and download:
        folder.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".part")
        try:
            with urllib.request.urlopen(url, timeout=120) as response, tmp.open("wb") as f:
                shutil.copyfileobj(response, f)
            if digest(tmp) != source["sha256"]:
                raise ValueError(f"incorrect checksum for {url}")
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)
    if not path.is_file() or digest(path) != source["sha256"]:
        raise ValueError(f"missing or incorrect asset {path.name}. Expected {source['sha256']} from {url}")
    return path


def python_file(name):
    """The CLI needs a console Python and its standard library. Skip pip, headers, tests and GUI tools."""
    p = PurePosixPath(name)
    if any(part in p.parts for part in ("test", "tests", "ensurepip", "site-packages", "idlelib", "tkinter")):
        return False
    if p.name.startswith(("_tkinter", "tcl86", "tk86", "_test")):
        return False
    if name.startswith(("python/lib/python3.13/", "python/Lib/", "python/DLLs/")):
        return p.suffix.lower() in (".py", ".so", ".pyd", ".dll", ".txt", ".pem")
    if name in ("python/LICENSE.txt", "python/python.exe", "python/bin/python3.13"):
        return True
    return (len(p.parts) == 2 and p.suffix == ".dll") or name.startswith("python/lib/libpython3.13.")


def python_files(path):
    with tarfile.open(path, mode="r|gz") as archive:
        for member in archive:
            if member.isfile() and python_file(member.name) and not member.name.endswith(".tbd.in"):
                yield member.name, archive.extractfile(member).read()


def notices(path):
    """The matching full build carries the third-party licenses omitted from the stripped archive."""
    found = 0
    with subprocess.Popen(["zstd", "-dc", str(path)], stdout=subprocess.PIPE) as proc:
        with tarfile.open(fileobj=proc.stdout, mode="r|") as archive:
            for member in archive:
                if member.isfile() and member.name.startswith("python/licenses/"):
                    found += 1
                    yield "notices/" + member.name, archive.extractfile(member).read()
        # Drain tar padding before closing the decompressor.
        while proc.stdout.read(1024 * 1024):
            pass
        if proc.wait() or not found:
            raise ValueError(f"could not read licenses from {path}")


def runtime_files(target, folder, download):
    assets = ASSETS[target]
    yield from python_files(asset(folder, assets["python"], download))
    yield from notices(asset(folder, assets["notices"], download))
    with zipfile.ZipFile(asset(folder, assets["numpy"], download)) as wheel:
        for name in wheel.namelist():
            if name.endswith("/") or "/tests/" in name or "/doc/" in name:
                continue
            # __main__.py puts app/ first. Keep the wheel layout, including
            # private shared libraries and the complete dist-info licenses.
            yield "app/" + name, wheel.read(name)
