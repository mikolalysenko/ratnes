"""A ROM that shows what a program can measure of the clocks inside a PAL console or a Dendy.

    regions.py rom FILE             the ROM; it needs nothing but Python
    regions.py run RATNES [REGION]  what ratnes shows, for all its places of the clocks at power-on
    regions.py mesen MESEN [START]  the same from Mesen, from its own start or from `DOT/CYCLES`

The other ROMs here know their answers from simulated chips. Nobody has such a simulation of a 2A07, a 2C07, a UA6527P or a
UA6538, so this one only measures. What ratnes does on these consoles is derived from pictures of the chips
(docs/pinning.md, "PAL and the Dendy"), and a photo of this screen from a real one would show whether it is right."""
import os
import re
import subprocess
import sys
import tempfile

import asm
import font

HERE = os.path.dirname(os.path.abspath(__file__))
KINDS = {"ntsc": 3, "pal": 2, "dendy": 1}
NAMES = list(KINDS)
SIZE = 32 + 22 * 3


def tiles():
    """The letters, each at its own code, in the first of the two planes."""
    signs = font.letters()
    both = b"".join(signs[n : n + 8] + bytes(8) for n in range(0, len(signs), 8))
    return (bytes(0x20 * 16) + both).ljust(8192, b"\0")


def image():
    with open(os.path.join(HERE, "regions.s")) as f:
        prg, _ = asm.assemble(f.read())
    return asm.rom(prg, tiles())


def parts(ram):
    """The results by name, from the bytes at $0300."""
    region = NAMES[ram[0]]
    frames = [ram[32 + 22 * n : 54 + 22 * n] for n in range(KINDS[region])]
    return {
        "region": region,
        "off": ["".join("%X" % b for b in f[:12]) for f in frames],
        "race": ["".join("%X" % b for b in f[12:20]) for f in frames],
        # The cycle in which the interrupt begins, counted from F. The slide begins at -34 and at -33.
        "after": [min(2 * n + at - 34 for at, n in enumerate(f[20:22])) for f in frames],
        "extra": ram[1], "sprites": [ram[2:10].hex(), ram[10:18].hex()],
        "lines": "".join("%X" % b for b in ram[18:28]), "done": ram[31] == 0xA5,
    }


MOVIE = """rnm 1
region %s
power-on.ram fill:00
power-on.alignment %d
port0 gamepad
port1 gamepad
port2 none
power-on.dot-offset %d
f . ........ ........
"""


def run(ratnes, region, alignment=0, dot=0, frames=3000):
    """Through its `pipe` (docs/pipe-protocol.md), from this place of the clocks at power-on."""
    with tempfile.TemporaryDirectory() as folder:
        rom, movie = os.path.join(folder, "regions.nes"), os.path.join(folder, "start.rnm")
        with open(rom, "wb") as f:
            f.write(image())
        with open(movie, "w") as f:
            f.write(MOVIE % (region, alignment, dot))
        out = subprocess.run([ratnes, "pipe", rom, "--region", region, "--movie", movie], capture_output=True, text=True,
                             input="step_n %d 00 00\npeek 0300 %d\nquit\n" % (frames, SIZE)).stdout
    return parts(bytes.fromhex(re.search(r"^ok peek \S+ (\S+)", out, re.M)[1]))


LUA = """
local out, n, ram = os.getenv("OUT"), 0, emu.memType.nesInternalRam
local dot, cycles = (os.getenv("START") or ""):match("^(%d+)/(%d+)$")
if dot then
  local state = emu.getState()
  state["ppu.cycle"], state["cpu.cycleCount"] = tonumber(dot), tonumber(cycles)
  emu.setState(state)
end
emu.addEventCallback(function()
  n = n + 1
  if emu.read(0x31F, ram) == 0xA5 or n >= 3000 then
    local f, t = io.open(out, "wb"), {}
    for i = 0, 0x7FF do t[#t + 1] = string.char(emu.read(i, ram)) end
    f:write(table.concat(t)) f:close() emu.stop(0)
  end
end, emu.eventType.endFrame)
"""


def mesen(path, region, start=""):
    sys.path.insert(0, os.path.join(HERE, "..", "compare"))
    import mesen_home
    import mesen_trace
    settings = mesen_trace.build_mesen_settings(region, "fill:00", "front-loader")
    with tempfile.TemporaryDirectory() as folder, mesen_home.isolated_mesen(os.path.expanduser(path)) as program:
        script, out, rom = (os.path.join(folder, name) for name in ("s.lua", "ram", "regions.nes"))
        with open(rom, "wb") as f:
            f.write(image())
        with open(script, "w") as f:
            f.write(LUA)
        subprocess.run([program, "--testrunner", "--timeout=120"] + ["--%s=%s" % item for item in settings.items()] + [script, rom],
                       env=dict(os.environ, OUT=out, START=start), capture_output=True, timeout=200)
        with open(out, "rb") as f:
            return parts(f.read()[0x300 : 0x300 + SIZE])


def main():
    if sys.argv[1] == "rom":
        with open(sys.argv[2], "wb") as f:
            f.write(image())
        return
    if sys.argv[1] == "mesen":
        for region in NAMES:
            print(region, mesen(sys.argv[2], region, *sys.argv[3:]), flush=True)
        return
    for region in sys.argv[3:] or NAMES:
        dots = 4 if region == "pal" else 3
        for alignment in range(4 if region == "ntsc" else 5):
            for dot in range(dots):
                print(alignment, dot, run(sys.argv[2], region, alignment, dot), flush=True)


if __name__ == "__main__":
    main()
