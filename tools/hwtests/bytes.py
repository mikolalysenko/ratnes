"""What single tests leave behind on ratnes, beside what is expected: bytes.py RATNES KEY... [-- OPTIONS...]

Each test gets a ROM of its own, whose RAM still has its bytes at the end."""
import os
import sys
import tempfile

import build
import score


def main():
    args, options = sys.argv[1:], []
    if "--" in args:
        at = args.index("--")
        args, options = args[:at], args[at + 1:]
    cases, table = {c.key: c for c in build.all_cases()}, build.read_expected()
    for key in args[1:]:
        case = cases[key]
        with tempfile.TemporaryDirectory() as folder:
            rom = os.path.join(folder, "one.nes")
            with open(rom, "wb") as f:
                f.write(build.Rom([case], build.look_up(table)).image())
            ram = score.run_ratnes(args[0], rom, 120, *options)
        verdict = ("not run", "right", "wrong", "wrong in time")[(score.verdicts(ram)[1] or [0])[0]]
        print("%s: %s, expected %s got %s" % (key, verdict, table[key][2].hex(), ram[0x300 : 0x300 + case.count].hex()))


if __name__ == "__main__":
    main()
