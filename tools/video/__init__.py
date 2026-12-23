"""Video recording and social-media clip export toolkit for `ratnes`.

Stdlib-only Python package (paired with `ffmpeg`) providing:
- `export`: render a ROM + optional .rnm/.fm2/.bk2 movie directly to MP4, GIF, WebM, or lossless video
- `record`: play interactively via `tools/play/play.py` and auto-export the clip on exit
- `encode`: transcode an existing video/capture using a social-media preset
- `info` / `trim`: inspect and slice .rnm and .fm2 movies without needing a `ratnes` binary
- `presets`: list built-in social-media encoding presets
"""
