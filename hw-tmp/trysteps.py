import sys, tempfile
sys.path.insert(0, "/ratnes/tests")
from test_ppu30 import PpuSession, _parse_state
tmp = tempfile.TemporaryDirectory(); p = PpuSession(tmp.name)
# sprite 0 in range; its X (last byte) near or far; a write whose pulse comes in the dots after the copy
for x in (0x04, 0x80):
    row = []
    for dot in range(64, 80):
        o = p.run("warmup 0", "w 3 0x00", "w 4 0x03", "w 4 0x11", "w 4 0x22", f"w 4 0x{x:02X}", *(["w 4 0xF8"] * 252), "w 1 0x18", f"t {5*341+dot}", "w 4 0x99", "t 1", "state", "t 1", "state", "t 1", "state", "t 1", "state")
        row.append("%d:%s" % (dot, ",".join(_parse_state(l)["oam"] for l in o)))
    print("X %02X" % x, " ".join(row))
