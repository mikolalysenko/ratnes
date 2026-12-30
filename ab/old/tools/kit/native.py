"""Builds a C file of tools/kit into a library for ctypes, once for each version of its source.

The library goes to build/kit in the repository, or to a folder of the user's own where that can't be
written, under a name with the hash of everything it is made from. KIT_NATIVE=0 turns this off: then the
tools use their Python versions, which give the same results, more slowly. So does a host without a compiler.
"""
import ctypes
import hashlib
import os
import shutil
import subprocess
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
FLAGS = ["-O3", "-std=gnu11", "-shared", "-fPIC", "-fvisibility=hidden"]


def folders():
    yield os.path.join(os.path.dirname(os.path.dirname(HERE)), "build", "kit")
    yield os.path.join(tempfile.gettempdir(), "ratnes-kit-%d" % os.getuid())


def load(name, *headers):
    """The library made from NAME.c, or None if there is none to be had."""
    cc = os.environ.get("CC") or shutil.which("cc")
    if os.environ.get("KIT_NATIVE") == "0" or not cc:
        return None
    mark = hashlib.sha256(" ".join([cc] + FLAGS).encode())
    for part in (name + ".c",) + headers:
        with open(os.path.join(HERE, part), "rb") as f:
            mark.update(f.read())
    for folder in folders():
        try:
            os.makedirs(folder, mode=0o700, exist_ok=True)
            if os.stat(folder).st_uid != os.getuid():
                continue
            path = os.path.join(folder, "%s-%s.so" % (name, mark.hexdigest()[:16]))
            if not os.path.exists(path):
                fd, fresh = tempfile.mkstemp(".so", name, folder)
                os.close(fd)
                subprocess.run([cc] + FLAGS + ["-o", fresh, os.path.join(HERE, name + ".c")], check=True)
                os.replace(fresh, path)
            return ctypes.CDLL(path)
        except OSError:
            continue
    return None
