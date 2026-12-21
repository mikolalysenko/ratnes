"""Run Mesen 2 from a throwaway home folder, so that no run sees another's files.

Mesen 2.1.1 keeps battery saves (`Saves/<rom name>.sav`), debugger workspaces,
recent-game entries and other per-game state in its *home folder*. It picks that
folder in `UI/Config/ConfigManager.cs` (`HomeFolder`): the folder of its own
executable when a `settings.json` sits beside it (a "portable" install), and
otherwise the user's application-data folder. On macOS that is
`~/Library/Application Support/Mesen2`, found through the system rather than
`$HOME`, so setting `$HOME` does not move it.

A battery save left there by an earlier run is loaded into the next run of any ROM
with the same file name: the round-1 sweep compared 11 runs against Mesen
machines that started with an old game's save RAM instead of an empty one.

`isolated_mesen()` gives each run its own home. It makes a new temporary folder,
puts a copy of the Mesen executable in it (an APFS clone on macOS, so it costs no
space; a hard link on Linux; a plain copy where neither works), and writes a minimal
`settings.json` beside it. Mesen then runs portable from that folder: it unpacks
its native libraries there and writes any save there, and the folder is removed
when the run ends. Nothing is read from or written to the user's Mesen folder.
"""
from __future__ import annotations

import contextlib
import json
import os
import shutil
import sys
import tempfile
from typing import Iterator, Optional

# Everything a fresh home needs. Lua scripts write their traces with `io`,
# which Mesen allows only with this switch on.
HOME_SETTINGS = {"Debug": {"ScriptWindow": {"AllowIoOsAccess": True}}}

HOME_PREFIX = "ratnes-mesen-home-"


def _clonefile(src: str, dst: str) -> bool:
    """macOS clonefile(2): a copy that shares the source's blocks. False if unavailable."""
    try:
        import ctypes

        libc = ctypes.CDLL(None, use_errno=True)
        fn = libc.clonefile
    except (OSError, AttributeError):
        return False
    fn.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint32)
    fn.restype = ctypes.c_int
    return fn(os.fsencode(src), os.fsencode(dst), 0) == 0


def _clone_file(src: str, dst: str) -> None:
    """Copy one file, sharing its blocks where the file system allows it.

    The copy must be a separate directory entry: Mesen locates its home from
    its own executable path, and macOS reports a symbolic link's target, so a
    link would point back at the original install.
    """
    if sys.platform == "darwin" and _clonefile(src, dst):
        return
    if sys.platform.startswith("linux"):
        try:
            os.link(src, dst)
            return
        except OSError:
            pass
    shutil.copy2(src, dst)


def make_home(mesen_bin: str, parent: Optional[str] = None) -> str:
    """Create a fresh portable Mesen home; return the executable inside it."""
    src = os.path.realpath(os.path.expanduser(mesen_bin))
    if not os.path.isfile(src):
        raise FileNotFoundError(f"Mesen executable not found: {mesen_bin}")
    home = tempfile.mkdtemp(prefix=HOME_PREFIX, dir=parent)
    try:
        exe = os.path.join(home, os.path.basename(src))
        _clone_file(src, exe)
        with open(os.path.join(home, "settings.json"), "w", encoding="utf-8") as f:
            json.dump(HOME_SETTINGS, f)
            f.write("\n")
    except BaseException:
        shutil.rmtree(home, ignore_errors=True)
        raise
    return exe


@contextlib.contextmanager
def isolated_mesen(mesen_bin: str, parent: Optional[str] = None) -> Iterator[str]:
    """Yield the path of a Mesen executable whose home is a new, empty folder.

    The folder (and every save, workspace and unpacked library Mesen wrote to
    it) is deleted on exit, also when the run fails.
    """
    exe = make_home(mesen_bin, parent)
    try:
        yield exe
    finally:
        shutil.rmtree(os.path.dirname(exe), ignore_errors=True)
