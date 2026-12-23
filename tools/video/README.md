# `tools/video`

Pure-stdlib Python 3 + `ffmpeg` toolkit for recording and exporting crisp NES clips from `ratnes` for social media (X/Twitter, Bluesky, Discord, YouTube, Shorts/Reels, sharp animated GIFs, WebM, and lossless MKV archives).

## Commands

Invoke with `./tools/clip.sh ...` or `python3 tools/video ...` (`-o` is optional and auto-names the output):

```sh
./tools/clip.sh presets                              # list presets
./tools/clip.sh info run.rnm                         # inspect .rnm / .fm2 / .bk2
./tools/clip.sh trim run.rnm --end 600f              # slice .rnm movie (-> run_trimmed.rnm)
./tools/clip.sh encode raw.mkv -p x                  # re-encode an existing video
./tools/clip.sh export game.nes -m run.rnm --from-start --hud frame,time,pad1
./tools/clip.sh record game.nes --last 15s --save-movie clip.rnm
```

See [docs/video.md](../../docs/video.md) for the full guide, presets table, HUD/RAM-watch flags, and remote `--ratnes-cmd` usage.
