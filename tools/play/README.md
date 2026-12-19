# `tools/play`

A minimal browser viewer for `ratnes pipe` using only the Python 3 standard library and one
self-contained HTML page (`index.html`).

## Usage

```sh
python3 tools/play/play.py path/to/game.nes --port 8080
```

Options:

- `--ratnes PATH`: path to the `ratnes` binary (defaults to `$RATNES`, `build/ratnes-dev`, or `ratnes` on `PATH`).
- `--host ADDR`: bind address (default `127.0.0.1`).
- `--port PORT`: HTTP port (default `8080`; pass `0` to pick a free port).
- `--movie FILE`: load an `.fm2` or `.rnm` movie and play it on the canvas.
- `--force`: ignore ROM hash mismatches when loading `--movie`.
- `--record FILE.rnm`: record executed frames to an `.rnm` movie on exit.
- `--state FILE`: path used by the Save State / Load State buttons (defaults to a temporary file).

### Over SSH

```sh
ssh -L 8080:127.0.0.1:8080 user@host
```

Then open `http://127.0.0.1:8080/` in your local browser.

## Controls

| Key | Action |
|---|---|
| Arrow keys | Controller 1 D-pad |
| `X` | A |
| `Z` | B |
| `Enter` | Start |
| `Shift` | Select |
| `Space` | Pause / Resume |
| `.` | Single-step 1 frame |

Buttons on the page also provide Pause/Resume, Step, Play/Stop Movie (when `--movie` is loaded),
Reset (1-frame soft reset), Save State, Load State, and integer zoom (1x–4x).

## Not included

- **Sound**: `ratnes pipe` returns 48 kHz mono PCM samples on each `step`, but `play.py` currently
  discards audio and shows video only.
- **Second controller**: only controller 1 is mapped to the keyboard.
- **Save slot browser**: Save/Load uses a single server-side file (`--state`).
