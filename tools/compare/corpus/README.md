# ratnes Comparison Corpus

Manifests, polite fetcher, and movie converter for benchmarking and differential-testing
`ratnes` against real-hardware tests and reference emulators. Python 3 standard library
only (compatible with Python 3.9+).

Nothing fetched is committed to this repository. Downloads, HTTP caches, and converted
`.pad` files live outside the tree under `RATNES_CORPUS`.

## Environment variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `RATNES_CORPUS` | `~/.cache/ratnes/work/corpus` | Output directory for caches, downloaded archives, ROMs, and `.pad` files |
| `RATNES_GAMES_INDEX` | `~/.cache/ratnes/games/index.tsv` | Local TSV index of private ROM archives |
| `RATNES_GAMES_ZIPS` | `~/.cache/ratnes/games/nes-zips` | Local directory of private ROM zip files |

## Manifests

- `smb_runs.json` — Every TASVideos publication (current and obsolete) of Super Mario Bros. (NES), matched against `RATNES_GAMES_INDEX`.
- `nes_runs.json` — Current TASVideos NES publications whose ROM matches a supported board (mappers 0, 1, 2, 3, 4, 7).
- `hard_cases.json` — Every game listed on [NESdev: Tricky-to-emulate games](https://www.nesdev.org/wiki/Tricky-to-emulate_games), its hardware dependency, board status, and matching TASVideos publication IDs.
- `extreme_runs.json` — Extreme TASVideos runs (arbitrary code execution, game end glitch, total control, save glitch, multi-game input stream) with descriptions extracted from each publication page.
- `benchmark_roms.json` — Entries from [NESdev: Emulator tests](https://www.nesdev.org/wiki/Emulator_tests) beyond the first set of `tools/fetch-test-roms.sh`, with whether it fetches them now, URLs, licenses, board requirements, and descriptions.
- `homebrew.json` — Freely distributable NES homebrew ROMs that exercise the hardware hard, with verified license sources.

## Tools

### `movies.py` — FM2/BK2 to `.pad` converter

Converts FCEUX (`.fm2`, `.fm3`) and BizHawk (`.bk2`) movies (including `.zip` wrappers) to
the shared `.pad` format (`RLDUTSBA`, optional `|RLDUTSBA` for player 2, optional ` reset`).
For FM2 movies, the first input frame is dropped so that frame 0 matches `ratnes`'s
numbering (ending at the first start of vertical blank). Features that `.pad` cannot
represent (savestates, saved RAM, power cycles, Zapper/other devices, four-player adapters,
FDS, VS System, PAL, analog inputs) are recorded in the `# issues:` header and summarized
with `--json-report`. Legacy formats (`.fcm`, `.fmv`, `.vmv`, `.bkm`, etc.) exit with code
2 and are skipped.

```sh
python3 tools/compare/corpus/movies.py path/to/movie.fm2 -o out.pad --json-report
python3 tools/compare/corpus/movies.py path/to/movie.bk2 -o out.pad --rom-sha1-file <sha1>
```

### `fetch.py` — Polite caching fetcher

Fetches one URL at a time with a pause between requests, a generic `User-Agent`, optional
SHA-256 verification, and full local caching. For movie manifests, it also converts fetched
`.fm2`/`.bk2` movies to `.pad` files under `$RATNES_CORPUS/pads/<group>/`.

```sh
python3 tools/compare/corpus/fetch.py movies tools/compare/corpus/smb_runs.json --group smb
python3 tools/compare/corpus/fetch.py movies tools/compare/corpus/extreme_runs.json --group extreme
python3 tools/compare/corpus/fetch.py roms tools/compare/corpus/benchmark_roms.json --group benchmarks
python3 tools/compare/corpus/fetch.py roms tools/compare/corpus/homebrew.json --group homebrew
```

### `build_manifests.py` — Refresh TASVideos manifests

Reads cached TASVideos API snapshots from `$RATNES_CORPUS/cache/tasvideos/` and regenerates
`smb_runs.json` and `nes_runs.json` matched against `RATNES_GAMES_INDEX`.

## Terms and attribution

- TASVideos API and movie files: non-commercial verification/viewing; attribute authors and
  publication IDs. See <https://tasvideos.org/TermsOfUse>.
- NESdev Wiki pages: see NESdev site licensing terms.
- Individual test ROMs and homebrew keep their upstream licenses (listed per entry in
  `benchmark_roms.json` and `homebrew.json`).
