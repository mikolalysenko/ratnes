# Checked lower bounds for Super Mario Bros.

Each JSON file records a completed check of a lower bound **in frames from Start**.
The [proof notes](../../../docs/optimality.md) describe the machine model, the
goal and the limits of this result. The bound applies to the full game.
The records for 1,803, 1,421 and 769 are new certificates. The ones for 1,803 and
1,421 cover all of World 1-1 until the player controls Mario in 1-2, the first of
them with the game clock. The one for 769 covers the level up to its flagpole.
The [parent directory](../README.md) explains how they are put
together. The records from 424 to 435 belong to an older series of certificates.

| Frames | Split | Inputs including controls | Bytes | Claim time |
| ---: | ---: | ---: | ---: | ---: |
| [1,803](1803.json) | 152 + 1,651 | 64 | 3,875,279,386 | 739.1 s |
| [1,421](1421.json) | 152 + 1,269 | 66 | 3,496,707,011 | 689.9 s |
| [769](769.json) | 152 + 617 | 36 | 2,132,915,749 | 6,178.4 s |
| [435 compact](compact/435.json) | 152 + 283 | 105 | 10,381,013,616 | 4,891.27 s |
| [435](435.json) | 152 + 283 | 222 | 11,281,068,220 | 4,928.48 s |
| [434](434.json) | 152 + 282 | 197 | 11,831,640,687 | 4,856.60 s |
| [433](433.json) | 152 + 281 | 165 | 11,063,769,932 | 4,444.15 s |
| [432](432.json) | 152 + 280 | 113 | 6,582,102,902 | 3,686.37 s |
| [431](431.json) | 152 + 279 | 107 | 6,885,494,802 | 3,433.38 s |
| [430](430.json) | 152 + 278 | 101 | 6,613,729,259 | 2,556.42 s |
| [429](429.json) | 152 + 277 | 95 | 6,372,737,715 | 2,406.82 s |
| [428](428.json) | 152 + 276 | 89 | 6,138,093,851 | 2,330.04 s |
| [427](427.json) | 152 + 275 | 77 | 5,557,484,143 | 2,069.85 s |
| [426](426.json) | 152 + 274 | 71 | 5,673,327,397 | 2,199.01 s |
| [425](425.json) | 152 + 273 | 67 | 5,307,945,465 | 2,078.54 s |
| [424](424.json) | 152 + 272 | 65 | 5,184,871,380 | 2,022.58 s |

The certificate inputs and original logs are archived privately. These
checkpoints contain the file names, sizes, SHA-256 digests, joint book order,
checker identity and results for the claim and both controls. A digest can
identify a recovered file. It cannot reconstruct a missing file or establish
the bound on its own.

## Inspect or restore a checkpoint

Run these commands here with Python 3.9 or newer. No third-party packages
are needed.

```sh
python3 -B replay.py 432 --from-lower 431
python3 -B replay.py 432 --manifest > PACKET.sha256
python3 -B replay.py 432 --packet "$PACKET"
```

The first command checks the metadata and compares input digests. For 432,
91 files were already present in 431, leaving 22 files totaling 1,779,728,040
bytes to retrieve. The second command reconstructs the original manifest
byte for byte. The third reads each file from the local directory named by
`PACKET` and checks its size and digest. These operations do not run the proof.

## Compare two certificates for the same bound

The original 435 record remains the default. Use `--compact` to select
the second, independently replayed certificate. The comparison always
uses the original record for `--from-lower`.

```sh
python3 -B replay.py 435 --compact --from-lower 435
python3 -B replay.py 435 --compact --manifest > compact.sha256
```

The two packets share 61 files by digest. Reconstructing the compact one
from the original still requires 44 files totaling 3,399,175,717 bytes.
Use a separate directory for the compact packet because some names occur
in both packets with different contents. To recheck it, add `--compact`
to the replay command below and use 435 and the compact input directory.

## Replay with a local copy

Use the [checked Linux binary](https://github.com/mikolalysenko/ratnes/actions/runs/51712393736),
a matching local game image and the input directory. The tool checks the
binary and all inputs before it starts the three cases. A full run can take
over an hour and use more than 13 GiB of resident memory.

```sh
python3 -B replay.py 432 --packet "$PACKET" --checker "$LIFTCHECK" --image "$IMAGE"
```

1. **claim** checks every book from Start. The checker must accept the specified
   lower bound with four tables and five exits.
2. **more** raises the request by one frame in four files. The same prices
   must fail at the first gate. A different certificate can still prove the
   higher bound.
3. **fact** changes a starting fact. The checker must reject the mismatch
   between the member and the row at the first gate.

Both controls fail early. Only the claim exercises every continuation.
The tool requires the expected exit status and exact output for each case.

For 769 the same command works with `769` and its packet. That claim has
one table and no exits, and each control changes one file instead of
four. There **fact** fails within seconds, because the first book doesn't
allow the changed byte. **more** fails only after all books have been read, so
it takes about as long as the claim. The run needs less than 7 GB of memory
with three threads.

1,803 and 1,421 work the same way, but with a newer checker: the
[checked Linux binary of 30 December](https://github.com/mikolalysenko/ratnes/actions/runs/52809867561).
The tool compares its SHA-256 with the one in the record and refuses any
other. With 14 threads the claim for 1,421 took 690 seconds and **more** 696,
each with less than 8 GB of memory. For 1,803 it was 739.1 and 1,110.3 seconds, on a
machine that had other work as well, and less than 9 GB.

## Record format

This describes version 1, used from 424 to 435. Version 2, used for 769, 1,421 and 1,803, is at the end.

The checkpoint number is the lower bound. Each row of `files` holds
`[name, bytes, sha256]` in the order of the original input manifest.
`manifest_sha256` identifies that manifest and `receipt_manifest_sha256`
identifies the archive's index of replay logs and supporting files.
`joint_order` lists the books after the second gate table. The first
gate table always uses `wait.rltj`.

For each case, `args_sha256` hashes the ASCII arguments after the binary
and image paths, separated by a single zero byte with no trailing separator.
The paths can change across machines. The checker digest, PRG digest, book
order and command arguments must still match. Elapsed times describe the
recorded run and can vary on replay.

In version 2 the certificate is a chain of books that meet at gates, and its
command line doesn’t follow a fixed pattern. So each case lists its arguments
in `args`. The tool doesn’t take the claim from them: it checks the starting
point, the number of frames, the goal, the game and the other expectations
itself, and computes the exact line that the checker has to print. The books
are named in the order of the gates, `book-0.rltj` first.
