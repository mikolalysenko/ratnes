"""Local files identified by handles. Never accept a host path from a browser."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import secrets
import shutil
import sys
import threading
import zipfile
from dataclasses import dataclass

from .bridge import Problem

MIB = 1024 * 1024
KINDS = {
    "game": (128, (".nes", ".unf", ".unif", ".fds", ".zip")),
    "movie": (32, (".rnm", ".fm2", ".bk2")),
    "video": (32768, (".mp4", ".m4v", ".mkv", ".webm", ".mov", ".avi", ".mpg", ".mpeg", ".ts", ".rgb")),
    "bios": (1, (".bin", ".rom", ".bios")),
    "state": (128, (".state", ".rns")),
    "battery": (32, (".sav", ".srm")),
}


def folder():
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/Ratnes"
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Ratnes"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "ratnes"


def integer(value, low, high, name):
    if type(value) is not int or not low <= value <= high:
        raise Problem(f"{name} must be a whole number from {low} to {high}.")
    return value


def choose(value, allowed, name):
    if not isinstance(value, str) or value not in allowed:
        raise Problem(f"Choose a supported {name}.")
    return value


def atomic_write(dest, data):
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + "." + secrets.token_hex(8))
    try:
        with tmp.open("xb") as f:
            f.write(data)
        tmp.replace(dest)
    finally:
        tmp.unlink(missing_ok=True)


@dataclass(frozen=True)
class Asset:
    key: str
    kind: str
    name: str
    path: Path
    sha: str

    def summary(self):
        return dict(id=self.key, name=self.name, kind=self.kind, size=self.path.stat().st_size,
                    sha=self.sha, ext=self.path.suffix.lower())


def single_image(path):
    with zipfile.ZipFile(path) as archive:
        images = [m for m in archive.infolist() if not m.is_dir() and not Path(m.filename).name.startswith("._")
                  and Path(m.filename).suffix.lower() in KINDS["game"][1][:-1]]
        if len(images) != 1 or images[0].file_size > KINDS["game"][0] * MIB:
            raise Problem("Choose a ZIP containing one cartridge or disk image.")
        info = images[0]
        name = Path(info.filename).name
        image = path.with_suffix(Path(name).suffix.lower())
        with archive.open(info) as inp, image.open("xb") as dest:
            shutil.copyfileobj(inp, dest, 1024 * 512)
        return name, image


class Library:
    def __init__(self, root):
        self.root = root
        self.files = {}
        self.pending = {}
        self.lock = threading.Lock()

    def add(self, kind, name, path, checksum=""):
        if not checksum and kind != "video":
            checksum = hashlib.sha256(path.read_bytes()).hexdigest()
        asset = Asset(secrets.token_hex(12), kind, name, path, checksum)
        self.files[asset.key] = asset
        return asset

    def make(self, kind, name, data):
        path = self.root / (secrets.token_hex(12) + Path(name).suffix.lower())
        with path.open("xb") as out:
            out.write(data)
        return self.add(kind, name, path)

    def get(self, key, kind=None):
        item = self.files.get(key) if isinstance(key, str) else None
        if not item or (kind and kind != item.kind):
            raise Problem(f"Choose a {kind or 'local'} file first.")
        return item

    def begin(self, kind, name, size):
        choose(kind, KINDS, "file type")
        limit, types = KINDS[kind]
        if not isinstance(name, str) or not name or len(name) > 255 or re.search(r"[/\\\x00-\x1f]", name):
            raise Problem("Select a file with a valid name.")
        suffix = choose(Path(name).suffix.lower(), types, kind + " format")
        integer(size, 1, limit * MIB, f"{kind.title()} size in bytes")
        if size > shutil.disk_usage(self.root).free - 32 * MIB:
            raise Problem("Insufficient space for the temporary local copy.")
        with self.lock:
            if len(self.pending) >= 8:
                raise Problem("Finish another import first.")
            key = secrets.token_hex(16)
            file = self.root / (key + suffix)
            file.touch(exist_ok=False)
            self.pending[key] = (kind, name, file, size)
        return {"upload": key}

    def chunk(self, key, offset, data):
        with self.lock:
            if key not in self.pending:
                raise Problem("This import has expired.")
            kind, name, path, size = self.pending[key]
            if offset != path.stat().st_size or offset + len(data) > size or not data:
                raise Problem("Out-of-order file data.")
            with path.open("ab") as f:
                f.write(data)
            if offset + len(data) < size:
                return {"received": offset + len(data)}
            del self.pending[key]
        if kind == "game" and path.suffix == ".zip":
            original = path
            try:
                name, path = single_image(path)
            finally:
                original.unlink(missing_ok=True)
        if kind == "movie" and path.suffix == ".bk2":
            with zipfile.ZipFile(path) as z:
                if sum(x.file_size for x in z.infolist()) > 64 * MIB:
                    raise Problem("The BK2 movie is too large to unpack.")
        if kind == "bios" and size != 8192:
            raise Problem("The Disk System BIOS must be 8,192 bytes.")
        return self.add(kind, name, path).summary()

    def cancel(self, key):
        with self.lock:
            row = self.pending.pop(key, None)
            if row:
                row[2].unlink(missing_ok=True)
        return {}
