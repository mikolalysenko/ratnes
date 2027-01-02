"""The checks of one game, from its folder:

    FOLDER/profile.json     what is known about the game, see game.py; `sha256` is needed here
    FOLDER/checks.py        CHECKS = [Check("route", route.check, {"frames": 3430}, "least cost of the way through"), ...]

    folder = load("games/example")
    for name, state, text in run(folder, folder.game.image("game.nes")): ...

A check is a function that gets the image (image.py) and gives back what it found, as a dict. It has passed only if
that is what the table expects, so a bound that changes is noticed, a better one too. A check that can't run here
raises `Skip`, which never counts as passed. The modules of a folder import each other with `from . import rules` and
the kit with `from tools.kit import ...`. The folder can be anywhere, so what may not be public has the same form.
"""
import contextlib
import importlib
import os
import subprocess
import sys
import tempfile
import time
import types
import zlib
from collections import namedtuple

from tools.kit import game
from tools.kit.lift import Rejected


class Skip(Exception):
    """Something that the check needs isn't here."""


class Check(namedtuple("Check", "name run expect says slow")):
    """`slow` is for one that takes more than some seconds: it only runs when it is named, or with all."""
    __slots__ = ()

    def __new__(cls, name, run, expect, says, slow=False):
        return super().__new__(cls, name, run, dict(expect), says, slow)


# --- for checks on the console itself. Both programs are only on the builder (tools/builder.sh), else there is a `Skip`

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@contextlib.contextmanager
def files(image):
    """(a folder for files that are only needed now, the image as a file in it)"""
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "game.nes")
        with open(path, "wb") as f:
            f.write(image.data)
        yield folder, path


def _output(command, optional_split=None):
    done = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
    # docs/timing.md specifies a separate diagnostic for each missing split.
    # Only a single expected miss counts. Other diagnostics still reject the run.
    if done.returncode == 1 and optional_split is not None:
        expected = "ratnes: split '%s' did not occur during the run" % optional_split
        if done.stdout.splitlines() == [expected]:
            return None
    if done.returncode:
        raise Rejected("%s ends with %d: %s" % (os.path.basename(command[0]), done.returncode, done.stdout[-300:].strip()))
    return done.stdout


def ratnes(*args, optional_split=None):
    """What ratnes prints, or None if only the named optional split was missed."""
    for path in (os.environ.get("RATNES", ""), os.path.join(ROOT, "build", "ratnes-dev"), "/work/build/ratnes-dev"):
        if os.path.isfile(path):
            return _output([path, *args], optional_split)
    raise Skip("it needs ratnes, see tools/builder.sh")


def driver(source, folder, *args):
    """What a program in Rattle prints that is linked with the crates of `ratnes`. It is built without proofs."""
    tests = os.path.join(ROOT, "tests")
    if tests not in sys.path:
        sys.path.append(tests)
    from test_search import compile_driver, find_rattle_toolchain
    compiler, library = find_rattle_toolchain()
    if not compiler:
        raise Skip("it needs the Rattle compiler, see tools/builder.sh")
    name = "check_" + os.path.splitext(os.path.basename(source))[0]        # no crate has such a name
    program = os.path.join(folder, name)
    try:
        compile_driver(compiler, library, name, source, program)
    except AssertionError as e:
        raise Rejected(str(e))
    return _output([program, *args])


Folder = namedtuple("Folder", "path game checks")


def load(path):
    path = os.path.abspath(path)
    profile = game.load(os.path.join(path, "profile.json"))
    if not profile.sha256:
        raise game.GameError("%s doesn't say which image it is about" % path)
    name = "kit_game_%08x" % zlib.crc32(path.encode())
    if name not in sys.modules:
        package = types.ModuleType(name)
        package.__path__ = [path]
        sys.modules[name] = package
    checks = importlib.import_module(name + ".checks").CHECKS
    if len({c.name for c in checks}) < len(checks):
        raise game.GameError("two checks of %s have one name" % path)
    return Folder(path, profile, {c.name: c for c in checks})


def show(result):
    return " ".join("%s=%s" % kv for kv in result.items())


def run(folder, image, names=None, slow=False):
    """(name, "passed", "failed" or "skipped", what there is to say) for the checks with these names, or for all the
    quick ones, or for all."""
    missing = set(names or ()) - set(folder.checks)
    if missing:
        raise game.GameError("no check %s; there are %s" % (", ".join(sorted(missing)), ", ".join(folder.checks)))
    for c in [folder.checks[n] for n in names] if names else folder.checks.values():
        if c.slow and not slow and not names:
            yield c.name, "skipped", "it is slow; name it, or use --all"
            continue
        start = time.time()
        try:
            got = c.run(image)
        except Skip as e:
            yield c.name, "skipped", str(e)
        except Rejected as e:
            yield c.name, "failed", "rejected: %s" % e
        else:
            text = "%s  (%.1f s)" % (show(got), time.time() - start)
            yield c.name, "passed" if got == c.expect else "failed", text if got == c.expect else "%s, expected %s" % (text, show(c.expect))
