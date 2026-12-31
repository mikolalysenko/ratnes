"""Runs the test ROM in several emulators and writes a table of what each got right.

    score.py cpu|ppu|oam|bus|chr ROM.nes [--ratnes PATH] [--mesen PATH] [--core NAME=PATH]... [--ram NAME=FILE]... [--list]

ratnes is asked through `pipe`, Mesen through a script (https://www.mesen.ca/), and the others as libretro cores
(https://docs.libretro.com/). Nothing is taken from the screen: the ROM leaves two bits for each test in RAM.
Another emulator is only a lead. What counts is where the expected value comes from (README.md).
"""
import argparse
import collections
import ctypes as C
import multiprocessing
import os
import queue
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "compare"))
import roms

STATE, RESULT = 0x440, 0x500
NUMBER, STUCK = 0x40B, 0x449    # which test runs, in two bytes, and how often a reset went on with the next one (again.s)
HANGS = 300                     # frames in which no test takes this long; one that hangs twice has spoiled the runner's memory
LUA = """
local out, frames, n, last, since, hung = os.getenv("OUT"), tonumber(os.getenv("FRAMES")), 0, -1, 0, {}
local ram = emu.memType.nesInternalRam
emu.addEventCallback(function()
  n, since = n + 1, since + 1
  local number = emu.read(0x40B, ram) + 256 * emu.read(0x40C, ram)
  if number ~= last then last, since = number, 0 end
  if since == %d and emu.reset and not hung[number] then hung[number], since, n = true, 0, n - %d emu.reset() end
  if emu.read(0x443, ram) == 2 or n >= frames then
    local f, t = io.open(out, "wb"), {}
    for i = 0, 0x7FF do t[#t + 1] = string.char(emu.read(i, ram)) end
    f:write(table.concat(t)) f:close() emu.stop(0)
  end
end, emu.eventType.endFrame)
""" % (HANGS, HANGS)


def verdicts(ram):
    """The state (1 running, 2 done) and for each test 0 not run, 1 right, 2 wrong, 3 wrong in time only."""
    if ram[STATE : STATE + 3] != b"HWT" or ram[STATE + 3] != 2:
        return ram[STATE + 3] if ram[STATE : STATE + 3] == b"HWT" else 0, []
    count = ram[STATE + 6] + 256 * ram[STATE + 7]
    return ram[STATE + 3], [ram[RESULT + i // 4] >> 2 * (i % 4) & 3 for i in range(count)]


class Info(C.Structure):
    _fields_ = [("path", C.c_char_p), ("data", C.c_void_p), ("size", C.c_size_t), ("meta", C.c_char_p)]


def core_ram(path, rom, frames, out):
    """The console's RAM after the ROM has finished in a libretro core; for a process of its own."""
    lib, folder = C.CDLL(path), C.create_string_buffer(tempfile.gettempdir().encode())

    def environment(command, data):
        command &= 0xFFFF
        if command in (9, 30, 31):
            C.cast(data, C.POINTER(C.c_void_p))[0] = C.addressof(folder)
            return True
        if command == 3:
            C.cast(data, C.POINTER(C.c_bool))[0] = True
        return command in (3, 10)

    kinds = [("environment", C.CFUNCTYPE(C.c_bool, C.c_uint, C.c_void_p), environment),
             ("video_refresh", C.CFUNCTYPE(None, C.c_void_p, C.c_uint, C.c_uint, C.c_size_t), lambda *a: None),
             ("audio_sample", C.CFUNCTYPE(None, C.c_int16, C.c_int16), lambda *a: None),
             ("audio_sample_batch", C.CFUNCTYPE(C.c_size_t, C.c_void_p, C.c_size_t), lambda p, n: n),
             ("input_poll", C.CFUNCTYPE(None), lambda: None),
             ("input_state", C.CFUNCTYPE(C.c_int16, C.c_uint, C.c_uint, C.c_uint, C.c_uint), lambda *a: 0)]
    keep = [kind(call) for _, kind, call in kinds]
    for (name, _, _), call in zip(kinds, keep):
        getattr(lib, "retro_set_" + name)(call)
    lib.retro_init()
    data = open(rom, "rb").read()
    held = C.create_string_buffer(data, len(data))
    lib.retro_load_game.restype = C.c_bool
    if not lib.retro_load_game(C.byref(Info(os.path.abspath(rom).encode(), C.cast(held, C.c_void_p), len(data), None))):
        out.put(bytes(2048))
        return
    lib.retro_get_memory_data.restype = C.c_void_p
    last, since, hung = None, 0, set()
    while frames > 0:
        lib.retro_run()
        ram = C.string_at(lib.retro_get_memory_data(C.c_uint(2)), 2048)
        if ram[STATE + 3] == 2 and ram[STATE : STATE + 3] == b"HWT":
            break
        since, frames = since + 1, frames - 1
        if ram[NUMBER : NUMBER + 2] != last:
            last, since = ram[NUMBER : NUMBER + 2], 0
        elif since == HANGS and last not in hung:
            hung.add(last)
            lib.retro_reset()
            since, frames = 0, frames + HANGS
    out.put(ram)


def run_core(path, rom, frames):
    out = multiprocessing.Queue()
    worker = multiprocessing.Process(target=core_ram, args=(path, rom, frames, out))
    worker.start()
    try:
        for _ in range(900):
            try:
                return out.get(timeout=1)
            except queue.Empty:
                if not worker.is_alive():
                    raise SystemExit("%s crashed, exit code %s" % (os.path.basename(path), worker.exitcode))
        raise SystemExit("%s took over 15 minutes" % os.path.basename(path))
    finally:
        worker.terminate()


def run_mesen(path, rom, frames):
    import mesen_home
    import mesen_trace
    settings = mesen_trace.build_mesen_settings("ntsc", "fill:00", "front-loader")
    with tempfile.TemporaryDirectory() as folder, mesen_home.isolated_mesen(path) as program:
        script, out = os.path.join(folder, "s.lua"), os.path.join(folder, "ram")
        open(script, "w").write(LUA)
        subprocess.run([program, "--testrunner", "--timeout=600"] + ["--%s=%s" % i for i in settings.items()]
                       + [script, os.path.abspath(rom)], env=dict(os.environ, OUT=out, FRAMES=str(frames)),
                       capture_output=True, timeout=700)
        return open(out, "rb").read()


# The places that the CPU's clock can have against the PPU's, as the power-on state of a movie for ratnes: its alignment, its
# dot offset and whether the first cycle is a GET. They are those of tests/test_clock_edges.py.
PLACES = [(0, 0, 0), (3, 0, 0), (2, 2, 1), (1, 1, 1)]
MOVIE = """rnm 1
region ntsc
power-on.ram fill:00
power-on.alignment %d
port0 gamepad
port1 gamepad
port2 none
power-on.dot-offset %d
power-on.get-first %d
f . ........ ........
"""


def run_ratnes(path, rom, frames, *options, place=None, start=None):
    """Through its `pipe` (docs/pipe-protocol.md): step so many frames, then show the RAM. With a place, or a `start` like those in
    PLACES, the console is the one of the two netlists, on which a write to $2003 can copy rows of OAM."""
    if place is not None:
        start = PLACES[place]
    lines = "step_n %d 00 00\npeek 0000 2048\nquit\n" % frames
    with tempfile.TemporaryDirectory() as folder:
        command = [path, "pipe", rom, *options]
        if start is not None:
            movie = os.path.join(folder, "start.rnm")
            with open(movie, "w") as f:
                f.write(MOVIE % start)
            command += ["--movie", movie, "--oam-addr-copies", "on"]
        out = subprocess.run(command, input=lines.encode(), capture_output=True, timeout=1800)
    for line in out.stdout.decode("latin-1").splitlines():
        if line.startswith("ok peek "):
            return bytes.fromhex(line.split()[3])
    raise SystemExit("ratnes: %s %s" % (out.stdout[:200], out.stderr[:200]))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("which", choices=roms.NAMES)
    parser.add_argument("rom")
    parser.add_argument("--ratnes")
    parser.add_argument("--mesen")
    parser.add_argument("--core", action="append", default=[])
    parser.add_argument("--ram", action="append", default=[], help="NAME=FILE: 4,096 hexadecimal digits from another machine")
    parser.add_argument("--list", action="store_true", help="name each test that somebody gets wrong")
    args = parser.parse_args()
    frames, runs = 2 * roms.FRAMES[args.which], []
    if args.ratnes and roms.places(args.which) == (None,):
        runs.append(("ratnes", run_ratnes(args.ratnes, args.rom, frames)))
    elif args.ratnes:
        runs += [("ratnes, place %d" % place, run_ratnes(args.ratnes, args.rom, frames, place=place)) for place in range(len(PLACES))]
    if args.mesen:
        runs.append(("Mesen", run_mesen(args.mesen, args.rom, frames)))
    for core in args.core:
        name, path = core.split("=", 1)
        runs.append((name, run_core(path, args.rom, frames)))
    for given in args.ram:
        name, path = given.split("=", 1)
        runs.append((name, bytes.fromhex(open(path).read())))
    report(args.which, runs, args.list)


def report(which, runs, everything):
    cases = roms.order(which)
    groups = collections.Counter(c.group for c in cases)
    print("| Tests | how many | " + " | ".join(name for name, _ in runs) + " |")
    print("|---|---:|" + "---:|" * len(runs))
    found = {name: verdicts(ram) for name, ram in runs}
    for group, many in groups.items():
        right = [sum(v == 1 for c, v in zip(cases, found[name][1]) if c.group == group) for name, _ in runs]
        print("| %s | %d | %s |" % (group, many, " | ".join(map(str, right))))
    for name, ram in runs:
        if found[name][0] == 2 and None not in roms.places(which) and ram[STUCK]:
            print("%s hung in %d tests, and a reset went on" % (name, ram[STUCK]))
        if found[name][0] != 2:
            print("%s did not finish: state %d, %d tests" % (name, *map(int, (found[name][0], len(found[name][1])))))
    for i, case in enumerate(cases if everything else []):
        marks = {name: found[name][1][i] if i < len(found[name][1]) else 0 for name, _ in runs}
        if set(marks.values()) != {1}:
            print(case.key, " ".join("%s:%s" % (n, ("not run", "right", "WRONG", "TIME")[v]) for n, v in marks.items()))


if __name__ == "__main__":
    main()
