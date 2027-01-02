"""Look for CPU RAM that depends on a button press, using a snapshot in the full emulator."""
import json
from pathlib import Path
import sys
import tempfile
import zipfile

from tools.kit import image, pads
from tools.sentar.emulator import Machine, advance
from tools.video.pipe_client import PipeClientError, default_ratnes_cmd


def moves(text):
    choices = {"idle": (0, 0)}
    for part in text.upper().split(","):
        buttons = part.split("/")
        if len(buttons) > 2 or "" in buttons:
            raise ValueError(f"expected buttons for one or two players, got {part!r}")
        a = pads.buttons(buttons[0])
        b = pads.buttons(buttons[1]) if len(buttons) == 2 else 0
        if (a, b) not in choices.values():
            choices[part] = a, b
    if len(choices) == 1:
        raise ValueError("choose at least one button to compare with idle")
    return choices


def measure(a, folder, choices):
    """Play the intro once. Compare branches of equal length to exclude changes due to time alone."""
    rom = folder / "game.nes"
    rom.write_bytes(image.load(a.game)[0])
    exe = [a.ratnes] if a.ratnes else default_ratnes_cmd(Path(__file__).resolve().parents[2])
    with Machine(exe, str(rom), a.start_movie, folder) as m:
        start = a.start_frames
        if start is None:
            start = m.movie_total if a.start_movie else 60
        if a.start_movie:
            advance(m, start)
        else:
            m.step_n(start)
        stride = a.hold + a.after
        for wait in range(0, a.scan + 1, stride):
            state = m.save()
            samples = []
            # Run idle last so that the next window can use its end state directly.
            for left, right in reversed(choices.values()):
                if samples:
                    m.restore(state)
                m.step_n(a.hold, left, right)
                m.step_n(a.after)
                ram = m.peek(0, 2048)
                if len(ram) != 2048:
                    raise ValueError("incomplete RAM reply")
                samples.append(ram)
            if any(row != samples[0] for row in samples[1:]):
                break
    return start + wait, samples[::-1]


def report(a, start, choices, samples):
    changed = [(i, row) for i, row in enumerate(zip(*samples)) if len(set(row)) > 1]
    changed.sort(key=lambda pair: -len(set(pair[1])))
    shown = changed[:a.limit]
    if a.json:
        print(json.dumps(dict(start=start, hold=a.hold, after=a.after, total=len(changed),
                              columns=list(choices), ram={f"{i:04X}": row for i, row in shown})))
        return
    print(f"Start frame {start}, hold {a.hold}, release {a.after}. "
          f"Showing {len(shown)} of {len(changed)} RAM bytes that depend on input.")
    if not changed:
        print("Try --scan 600, a different start, more buttons or a longer hold.")
        return
    widths = [max(2, len(label)) for label in choices]
    print("addr  " + "  ".join(label.rjust(n) for label, n in zip(choices, widths)))
    for i, row in shown:
        print(f"{i:04X}  " + "  ".join(f"{byte:02X}".rjust(n) for byte, n in zip(row, widths)))
    print("Addresses and values are hexadecimal. Verify candidate goals in a replay.")


def probe(a):
    try:
        if a.hold < 1 or a.after < 0 or a.scan < 0 or (a.start_frames is not None and a.start_frames < 0):
            raise ValueError("use a positive hold and nonnegative start, scan and release lengths")
        if not 1 <= a.limit <= 2048:
            raise ValueError("choose a limit between 1 and 2048")
        choices = moves(a.buttons)
        with tempfile.TemporaryDirectory(prefix="ratnes-probe-") as tmp:
            start, samples = measure(a, Path(tmp).resolve(), choices)
        report(a, start, choices, samples)
        return 0
    except (OSError, ValueError, KeyError, zipfile.BadZipFile, PipeClientError) as error:
        print(f"route: {error}", file=sys.stderr)
        return 2
