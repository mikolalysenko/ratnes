# `tools/play`

Reference front ends for `ratnes`, using only the Python 3 standard library:

- **Tkinter desktop player (`ratnes serve`, default)** — displays frames via
  `tools/play/serve_client.py` (protocol documented in
  [`docs/serve.md`](../../docs/serve.md)), with keyboard input, pause,
  single-frame advance, savestate slots 1–4, optional `.rnm` recording, and
  optional WAV audio capture.
- **Browser viewer (`ratnes pipe`)** — served by one self-contained HTML page
  (`index.html`) when `--host`, `--port`, `--state`, `--movie`, or `--record`
  is given.

## Usage (tkinter / `ratnes serve`)

```sh
python3 tools/play/play.py path/to/game.nes [--region ntsc|pal|dendy] \
    [--movie-out out.rnm] [--wav out.wav] [--scale 2]
```

Keys: Arrow keys = D-pad, `X` = A, `Z` = B, `Enter` = Start, `Shift` = Select,
`Space` = Pause/Resume, `.` or `F` = Step 1 frame, `R` = Soft reset,
`P` = Power cycle, `1`–`4` = Load slot 1–4, `F1`–`F4` (or `Shift+1..4`) = Save
slot 1–4, `Q` / `Esc` = Quit.

Live audio playback is out of scope (no third-party installs); pass
`--wav FILE` to write the captured 48 kHz mono PCM samples to a WAV file on
exit.

## Usage (browser / `ratnes pipe`)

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
| `M` | Mute / Unmute Web Audio |
| `0`–`9` | Select savestate slot `0`–`9` (`Shift+0..9` saves directly) |
| `S` / `L` | Save / Load selected savestate slot |

Standard browser gamepads are also polled via the Gamepad API (merged with keyboard input).
Buttons on the page also provide Pause/Resume, Step, Play/Stop Movie (when `--movie` is loaded),
Reset (1-frame soft reset), Mute/Unmute, Save State, Load State, numbered slot buttons `0`–`9`,
and integer zoom (1x–4x).

Sound streams 48 kHz mono 16-bit PCM samples from `ratnes pipe` through `play.py` to the Web Audio
API in `index.html`. Click or press any key once to unlock audio playback in the browser.

## Notes

- **Second controller**: only controller 1 is mapped to the keyboard; a second connected gamepad
  drives controller 2.
- **Save slots**: slot `0` uses `--state` (or a temporary file); slots `1`–`9` use
  `<state>.slot1` through `<state>.slot9`.
