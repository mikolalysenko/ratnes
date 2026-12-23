# Recording & Exporting NES Video Clips

`tools/video` turns `ratnes` replays and interactive play sessions into crisp, social-media-ready MP4s, vertical Shorts/Reels, WebM clips, lossless captures, and sharp animated GIFs.

It requires only **Python 3.9+ (standard library)** and **`ffmpeg`** on your `PATH` (no Pillow, NumPy, or third-party packages). Every clip is rendered deterministically through `ratnes pipe` using exact NES crystal framerates (`39375000/655171` NTSC, `53203425/1063920` PAL/Dendy) and 48 kHz mono audio, with nearest-neighbor pixel-art scaling so pixels never blur.

## Quick start

Run via `./tools/clip.sh ...` (or `python3 tools/video ...`). Omit `-o` to auto-name the output file from the movie or ROM name.

```sh
# 1. Export a .rnm, .fm2, or .bk2 movie for X / Bluesky / Mastodon / GitHub (-> run.mp4)
./tools/clip.sh export game.nes -m run.rnm

# 2. Skip title-screen idle, grab 15 s, add live NES pad + frame/time + RAM watches
./tools/clip.sh export game.nes -m run.rnm -o clip.mp4 \
  --from-start --duration 15s \
  --title "WORLD 1-1 · 358F LOWER BOUND" \
  --hud frame,time,pad1,ratnes \
  --watch X=006D:0086 --watch Y=00CE

# 3. Sharp animated GIF (two-pass palettegen/paletteuse, cropped NTSC overscan)
./tools/clip.sh export game.nes -m run.rnm -o trick.gif \
  --start 3.5s --duration 4s --overscan --hud pad1,frame

# 4. Vertical 9:16 clip for YouTube Shorts / Reels / TikTok
./tools/clip.sh export game.nes -m run.rnm -o short.mp4 \
  --preset vertical --from-start --duration 20s \
  --title "SUB-FRAME GLITCH" --hud pad1,time,ratnes

# 5. Play live and auto-export the last 15 seconds on exit (instant replay!)
./tools/clip.sh record game.nes --last 15s --save-movie highlight.rnm --hud pad1,time
```

## Built-in presets

Run `python3 tools/video presets` to print the live table. If `--preset` is omitted, the preset is inferred from the output extension (`.mp4` -> `x`, `.gif` -> `gif`, `.webm` -> `webm`, `.mkv` -> `lossless`).

| Preset | Aliases | Container | Video / Audio | Default geometry | Best for |
|---|---|---|---|---|---|
| `x` | `twitter`, `bluesky`, `social`, `mp4` | `.mp4` | H.264 `yuv420p` crf 18 + AAC 192k, `+faststart` | 4x 4:3 (`1170×960`), 60 fps | X / Twitter, Bluesky, Mastodon, GitHub |
| `discord` | `chat` | `.mp4` | H.264 `yuv420p` crf 21 + AAC 128k, `+faststart` | 3x 4:3 (`878×720`), 60 fps | Discord / Slack file-size limits |
| `youtube` | `1080p`, `yt` | `.mp4` | H.264 `yuv420p` crf 16 + AAC 256k, `+faststart` | 1920×1080 dark-matted 4:3, 60 fps | YouTube / 1080p landscape |
| `vertical` | `shorts`, `reels`, `tiktok`, `9x16` | `.mp4` | H.264 `yuv420p` crf 18 + AAC 192k, `+faststart` | 1080×1920 dark-matted 4x square, 60 fps | YouTube Shorts, Reels, TikTok |
| `gif` | — | `.gif` | Two-pass `palettegen=stats_mode=diff` + `paletteuse` | 2x square (`512×480`), 30 fps | Loops, READMEs, Discord/social previews |
| `webm` | `vp9` | `.webm` | VP9 crf 24 + Opus 160k | 4x 4:3 (`1170×960`), 60 fps | Web pages, wikis, open codecs |
| `lossless` | `raw`, `archival` | `.mkv` | `libx264rgb` crf 0 + PCM `s16le` | 1x square (`256×240`), native NES fps | Archival masters & later re-encoding |

### Why NES pixel art looks sharp here

- **Square mode (`--aspect square`):** strictly integer nearest-neighbor scaling (`flags=neighbor`).
- **4:3 / NTSC mode (`--aspect 4:3`, default for social presets):** scales vertically by an exact integer factor using nearest-neighbor, then stretches horizontally to the authentic 8:7 NTSC pixel aspect ratio (`256 × 8/7 ≈ 292.6`) with `lanczos` so scanlines stay razor-sharp with zero vertical blur.
- **Overscan (`--overscan`):** trims the top 8 and bottom 8 scanlines (`256×224`, the classic NTSC safe area) **before** attaching any HUD or title banner.
- **Exact A/V sync:** video frames are fed at the exact rational crystal rate (`39375000/655171` for NTSC) alongside the matching 48 kHz PCM audio stream, then resampled to 60 fps (or kept at `--fps native`) without drift.

## Subcommands

### `export` — render ROM + movie directly to video

```sh
python3 tools/video export ROM [-m MOVIE] -o OUT [options]
```

- **Movie formats:** native `.rnm`, FCEUX `.fm2`, and BizHawk `.bk2` (converted transparently via `tools/movie/bk2_to_rnm.py`). Without `-m`, renders 300 frames (~5 s NTSC) or the `--duration`/`--end` you specify.
- **Range selection** (accepts frames `180` / `180f`, seconds `4.5s`, or `MM:SS.sss` / `H:MM:SS.sss`):
  - `--start POS` and `--end POS` or `--duration POS`
  - `--from-start` — starts the clip at the movie's first Start press (skips title-screen wait)
  - `--last POS` — captures the last `POS` of the movie (e.g. `--last 10s`)
  - When `--start` or `--from-start` is used on a movie, `ratnes` still replays every frame from power-on so RAM, RNG, and PPU phase stay 100% deterministic.
- **Zero-dependency pixel-art HUD** (rendered outside the 256×240 frame so zero game pixels are obscured):
  - `--title "TEXT"` — top banner centered above the NES viewport
  - `--hud ITEMS` — comma-separated list from `frame`, `time`, `pad1`, `pad2`, `ratnes` (`pad1`/`pad2` draw a live miniature NES controller lighting up D-pad, Select, Start, B, and A on every frame)
  - `--watch LABEL=ADDR[:ADDR2...]` — live 2 KiB RAM peek (`0000..07FF`, repeatable; e.g. `--watch X=006D:0086` reads `$006D` as high byte and `$0086` as low byte)
- **Hardware & console flags:** forwards `--region`, `--ppu`, `--ppu-warmup`, `--power-on-palette`, `--power-on-get-first`, `--power-on-dot-offset`, `--oam-addr-copies`, `--reset-wiring`, `--fds-bios`, `--save-ram`, and `--force` straight to `ratnes pipe`.

### `record` — interactive play + automatic clip export

```sh
python3 tools/video record ROM -o OUT [--save-movie RUN.rnm] [--last 15s] [export options...]
```

Launches `tools/play/play.py` in browser mode (default `http://127.0.0.1:8080/`, with 48 kHz Web Audio and USB/Bluetooth gamepad support) or desktop tkinter mode (`--tk`). When you press `Ctrl-C` (browser) or close the window (`--tk`), it flushes the recorded `.rnm` movie and immediately renders your clip with any `--preset`, `--last`, `--from-start`, `--hud`, `--title`, or `--watch` flags you passed.

### `encode` — re-encode an existing capture with any preset

```sh
python3 tools/video encode master.mkv -o social.mp4 --preset x
python3 tools/video encode social.mp4 -o loop.gif --start 00:04.0 --duration 3.5
```

Useful for recording once with `--preset lossless` (`1x` `256×240` RGB + PCM) and exporting multiple social formats later without re-running the emulator. When the input is already upscaled (`width > 320`), `encode` avoids accidentally re-multiplying resolution unless you explicitly pass `--scale`.

### `info` and `trim` — movie helpers (no emulator required)

```sh
python3 tools/video info run.rnm               # region, frame count, duration, first Start, resets
python3 tools/video info run.bk2               # works on .rnm, .fm2, and .bk2
python3 tools/video trim run.rnm -o short.rnm --end 600f
```

## Using a remote or containerized `ratnes` binary

Because `ratnes` currently compiles for x86-64 Linux, macOS users can run `ratnes` inside a Linux container or VM while running `tools/video` and `ffmpeg` locally via `--ratnes-cmd`:

```sh
python3 tools/video export game.nes -m run.rnm -o clip.mp4 \
  --ratnes-cmd "docker exec -i ratnes-box /work/build/ratnes-dev" \
  --hud frame,time,pad1
```

Make sure paths passed for `ROM` and `-m MOVIE` match paths visible inside `--ratnes-cmd` (or mount your working directory at the same path).
