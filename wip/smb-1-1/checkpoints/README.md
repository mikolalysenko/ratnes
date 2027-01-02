# Checked lower bounds for Super Mario Bros.

Each JSON file records a completed check of a lower bound **in frames from Start**.
The [proof notes](../../../docs/optimality.md) describe the machine model, the
goal and the limits of this result. The bound applies to the full game.
From 1,965 onward the certificates cover all of World 1-1 and the beginning
of 1-2. Those for 1,803 and 1,421 end where the player controls Mario in
1-2, and the one for 769 at the flagpole of 1-1.
The [parent directory](../README.md) explains how they are put
together. The records from 424 to 435 belong to an older series of certificates.

| Frames | Split | Inputs including controls | Bytes | Claim time |
| ---: | ---: | ---: | ---: | ---: |
| [2,329](2329.json) | 152 + 2,177 | 121 | 6,398,361,188 | 1,361.4 s |
| [2,322](2322.json) | 152 + 2,170 | 121 | 6,399,184,519 | 1,359.9 s |
| [2,321](2321.json) | 152 + 2,169 | 121 | 6,401,295,593 | 1,362.6 s |
| [2,319](2319.json) | 152 + 2,167 | 118 | 6,387,569,816 | 3,875.3 s |
| [2,275](2275.json) | 152 + 2,123 | 114 | 5,718,670,236 | 2,124.1 s |
| [2,251](2251.json) | 152 + 2,099 | 113 | 5,605,957,558 | 2,498.2 s |
| [2,239](2239.json) | 152 + 2,087 | 112 | 5,549,802,978 | 2,777.8 s |
| [2,214](2214.json) | 152 + 2,062 | 113 | 5,536,150,129 | 2,828.3 s |
| [2,192](2192.json) | 152 + 2,040 | 104 | 4,708,381,809 | 2,016.4 s |
| [2,115](2115.json) | 152 + 1,963 | 100 | 4,493,500,861 | 1,859.5 s |
| [2,051](2051.json) | 152 + 1,899 | 84 | 5,234,797,519 | 1,374.9 s |
| [2,020](2020.json) | 152 + 1,868 | 84 | 5,128,336,379 | 1,861.2 s |
| [1,965](1965.json) | 152 + 1,813 | 82 | 5,003,629,912 | 1,634.1 s |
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

The 2,329-frame packet prices eleven sections of World 1-1 more precisely and uses whole-frame obligations.
The [proved checker](https://github.com/mikolalysenko/ratnes/actions/runs/53344249791)
checked all 114 books from Start in 1,361.419 seconds on 14 threads.
It refused both altered versions. The packet shares 105 inputs
with 2,322 by digest. The other 16 total 2,672,529,237 bytes.
The files are held privately.

The 2,322-frame packet prices eight sections of World 1-1 more precisely.
The [proved checker](https://github.com/mikolalysenko/ratnes/actions/runs/53344249791)
checked all 114 books from Start in 1,359.921 seconds on 14 threads.
It refused both altered versions. The packet shares 108 inputs
with 2,321 by digest. The other 13 total 2,440,301,835 bytes.
The files are held privately.

The 2,321-frame packet adds three books in 1-2. It distinguishes two
ways to start moving and charges a wait at the far end of the proof.
The same [proved checker](https://github.com/mikolalysenko/ratnes/actions/runs/53190747243)
checked all 114 books from Start, without receipts, in 1,362.571 seconds
with 14 threads. It refused both altered versions at gate 0. Compared with
2,319, 108 inputs have the same digest and 13 inputs (2,401,422,777 bytes)
are new. The files are held privately.

The 2,319-frame packet extends the 1-2 calculation to x = 623. It uses
111 books with 54,246 gate rows. The [proved checker](https://github.com/mikolalysenko/ratnes/actions/runs/53190747243)
accepted the full chain from the first Start on either controller with
all 65,536 initial shift pairs. A second replay with 12 threads matched
all 118 digests, the accepted claim, the rejection one frame higher and
the rejection of a false world number in 26 min 53 s. Neither check used
receipts. The higher claim failing on these files says nothing about
what a stronger certificate could prove.

The 2,319 inputs are archived privately. Compared with 2,275, 94 files
can be reused by digest and 24 inputs (3,172,816,537 bytes) are new.
The certificate inputs for 2,275, 2,251, 2,239, 2,214, 2,192, 2,115, 2,051, 2,020 and 1,965 are in the releases
[smb-proof-2275](https://github.com/mikolalysenko/ratnes/releases/tag/smb-proof-2275),
[smb-proof-2251](https://github.com/mikolalysenko/ratnes/releases/tag/smb-proof-2251),
[smb-proof-2239](https://github.com/mikolalysenko/ratnes/releases/tag/smb-proof-2239),
[smb-proof-2214](https://github.com/mikolalysenko/ratnes/releases/tag/smb-proof-2214),
[smb-proof-2192](https://github.com/mikolalysenko/ratnes/releases/tag/smb-proof-2192),
[smb-proof-2115](https://github.com/mikolalysenko/ratnes/releases/tag/smb-proof-2115),
[smb-proof-2051](https://github.com/mikolalysenko/ratnes/releases/tag/smb-proof-2051),
[smb-proof-2020](https://github.com/mikolalysenko/ratnes/releases/tag/smb-proof-2020) and [smb-proof-1965](https://github.com/mikolalysenko/ratnes/releases/tag/smb-proof-1965).
The others and the original logs are archived privately. These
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

2,020, 1,965, 1,803 and 1,421 work the same way, but with a newer checker: the
[checked Linux binary of 30 December](https://github.com/mikolalysenko/ratnes/actions/runs/52809867561).
The tool compares its SHA-256 with those in the record and refuses any
other. With 14 threads the claim for 1,421 took 690 seconds and **more** 696,
each with less than 8 GB of memory. For 1,803 it was 739.1 and 1,110.3 seconds and
less than 9 GB, for 1,965 1,634.1 and 2,223.8 seconds and less than 14 GB, on a
machine that had other work as well. For 2,020 it was 1,861.2 and 1,828.7 seconds with
12 threads on a small server, and less than 12 GB.

2,275 works the same way with a newer checker, the one of [this
run](https://github.com/mikolalysenko/ratnes/actions/runs/53159992409). Here too **more** is refused
within seconds: the claim took 2,124.1 seconds and **more** 1.9, with 6 threads on a small server and
less than 6 GB.

2,251, 2,239, 2,214, 2,192 and 2,115 work the same way with a newer checker, the one of
[this run](https://github.com/mikolalysenko/ratnes/actions/runs/52926439037). It looks at all prices before it opens the
books. Here **more** raises the promise of the first book as well (`more.rlg`), so it is refused within
seconds. For 2,251 the claim took 2,498.2 seconds and **more** 2.9, with 6 threads on a small server
and less than 7 GB. The times of the ones before are in the table above.

2,051 works the same way with the checker of
[this run](https://github.com/mikolalysenko/ratnes/actions/runs/52875285657). It finds the rows it needs faster than the ones before.
The claim took 1,374.9 seconds and **more** 1,300.8, with 12 threads on a small server and less than 12 GB.

For 2,020 the tool takes that checker as well:
[`liftcheck-968f8814`](https://github.com/mikolalysenko/ratnes/releases/download/smb-proof-2020/liftcheck-968f8814),
built and proved by [this run](https://github.com/mikolalysenko/ratnes/actions/runs/52875285657).
It prints the same three lines. With 14 threads the claim took it 568.8 seconds and less
than 12 GB, with about a third of the older one’s processor time.

## The statement about World 1-1

[`unfinished/5839.json`](unfinished/5839.json) is the record of another statement: before
frame 5,839 no ending comes as long as the game hasn’t counted 1-1 as finished. What it says and why it
holds for the real game is in the [proof notes](../../../docs/optimality.md#no-ending-before-world-1-1-is-finished-for-5839-frames).
Its files are in the [release](https://github.com/mikolalysenko/ratnes/releases/tag/smb-proof-1-1-5839).

```sh
python3 -B replay.py 5839 --unfinished --packet "$PACKET" --checker "$LIFTCHECK" --image "$IMAGE"
```

The three cases run on a copy of the game that the tool makes from `IMAGE` and deletes again. In the
copy one instruction is changed, at `$B2FD`: where the game counts 1-1 as finished, a life is lost.
A fourth case, **real**, uses the untouched image and has to be refused at that place. It names one
of the castle’s books first, so it fails within seconds. The claim took 1,616.5 seconds with
12 threads and less than 11 GB of memory.

## Threads

From 769 on the tool uses all cores, at most 14. `--threads N` sets another
number. With fewer threads a run needs less memory and more time.

## Record format

This describes version 1, used from 424 to 435. Version 2, used from 769 on, is at the end.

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

`also_checked_by` lists the digests of other proved checkers that printed the same lines.

A record in `unfinished/` has `"copy": true` and a fourth case, `real`. It is of version 2.

In version 2 the certificate is a chain of books that meet at gates, and its
command line doesn’t follow a fixed pattern. So each case lists its arguments
in `args`. The tool doesn’t take the claim from them: it checks the starting
point, the number of frames, the goal, the game and the other expectations
itself, and computes the exact line that the checker has to print. The books
are named in the order of the gates, `book-0.rltj` first. If the case `more` names a second gate file, the promise of the
first book is raised in it as well. The checker then refuses a way out of that book, and with several
threads it may name any one for which a frame is missing.
