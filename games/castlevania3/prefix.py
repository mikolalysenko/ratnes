"""How soon the menu model admits play or an ending after the first Start.

Run python3 -m games.castlevania3.prefix IMAGE. See README.md for the assumptions.
Frames before the first Start are free. A row can represent many states.
"""
from collections import defaultdict
from pathlib import Path
import sys

from tools.kit import game, image, sets
from tools.kit.lift import ANY, BYTE, Program, require

from .rules import ENDINGS, HERE, PLAY, SOUND_TEST, STATE, STEP, TITLE, Game

# What decides how the menus go on: a guess, that only decides how exact the result is.
CONTROL = (STATE, STEP, 0x1C, 0x1D, 0x2A, 0x2D, 0x30, 0x31, 0x6B, 0xB4, 0xB5)

# Scratch and button bytes that do not decide the intro's state across frames: joining only adds states.
PRESSED = (*range(0x00, 0x18), 0x22, 0x23, 0x26, 0x27, 0x28, 0x29, 0xF8, 0xF9, 0xFA, 0xFB, 0x438)
BUTTONS = (0x26, 0x27, 0x28, 0x29, 0xF8, 0xF9, 0xFA, 0xFB)


def alike(m):
    st, sp = m.ram[STATE], m.ram[STEP]
    if st == BYTE[SOUND_TEST]:
        # Mode $0F (sound test) indexes music names by $0780 and ignores the leftover title timer $30/$31.
        return m.group(), tuple(m.ram.ids[c] for c in (STATE, STEP, 0x1C, 0x1D, 0x6B, 0x780))
    if st == BYTE[TITLE] and sp == BYTE[4]:
        # On the title screen, $30/$31 only counts down to timeout back to 00/00.
        return m.group(), tuple(m.ram.ids[c] for c in (STATE, STEP, 0x1C, 0x1D, 0x6B))
    return m.group(), tuple(m.ram.ids[c] for c in CONTROL)


def moment(m):
    ids = m.ram.ids[:]
    for c in PRESSED:
        ids[c] = 0
    return m.group(), ids.tobytes()


def put(rows, m, alike=alike):
    """Joins a state to its like. Gives back whether something is new."""
    key = alike(m)
    if key not in rows:
        rows[key] = m
        return True
    return rows[key].join(m)


def boot(program):
    profile = game.load(Path(__file__).with_name("profile.json"))
    require(program.image.sha256 == profile.sha256, "the intro rules require the US image in profile.json")
    m = Game(program)
    m.check_program()
    require(m.run(HERE) is None, "the start isn't one way")
    m.start = False
    m.rest()
    return m


def waiting(m, report=None):
    """All that can be before the first Start."""
    rows, todo, n = {}, {moment(m): None}, 0
    put(rows, m, moment)
    while todo:
        key = next(iter(todo))
        del todo[key]
        n += 1
        if report and n % 500 == 0:
            report("before Start: %d steps, %d states, %d to do" % (n, len(rows), len(todo)))
        for t in rows[key].wake(group=moment):
            t.frames = 0
            if put(rows, t, moment):
                todo[moment(t)] = None
    return list(rows.values())


def over(m):
    return bool(m.ram[STATE] & sets.setof((PLAY, *ENDINGS)))


def least(program, report=None, observe=None):
    """The number of the first frame that can end in play or in the ending; the frame with the first Start is 1."""
    rows = waiting(boot(program), report)
    if report:
        report("before Start: %d states" % len(rows))
    require(not any(over(m) for m in rows), "play begins without Start")
    # Widen button bytes on frame-0 states (only adds starting states) so frame-0 covers states that stay in 00/00..00/04.
    seen0 = {}
    for m in rows:
        m.start = True
        for c in BUTTONS:
            m.ram[c] = ANY
        put(seen0, m, moment)
    rows = list(seen0.values())
    if observe:
        observe(0, rows)
    seen_after = defaultdict(list)
    frame, count = 0, len(rows)
    while True:
        frame, new = frame + 1, {}
        for m in rows:
            for t in m.wake(group=alike):
                # Shortest-path BFS pruning: any state covered by a state reached at an earlier frame cannot beat it.
                k0 = moment(t)
                if k0 in seen0 and seen0[k0].covers(t):
                    continue
                ka = alike(t)
                if any(s.covers(t) for s in seen_after.get(ka, ())):
                    continue
                put(new, t)
        rows = list(new.values())
        for m in rows:
            seen_after[alike(m)].append(m.copy())
        count += len(rows)
        if observe:
            observe(frame, rows)
        if report:
            report("frame %d: %d states, %s" % (frame, len(rows), sorted({"%02X/%02X" % (single_or(m, STATE), single_or(m, STEP)) for m in rows})))
        if any(over(m) for m in rows):
            return frame, count
        require(rows, "no reachable states left before play")


def single_or(m, c):
    v = m.ram[c]
    return v.bit_length() - 1 if v & v - 1 == 0 else 0xFFF


def check(im):
    steps, count = least(Program(im))
    return {"steps": steps, "states": count}


if __name__ == "__main__":
    print(least(Program(image.read(sys.argv[1])), lambda s: print(s, flush=True)))
