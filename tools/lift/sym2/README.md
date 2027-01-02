# Check a route hypothesis with sym2

This optional source tool helps you find a counterexample to a proposed movement
limit. It also records which instructions wrote each watched byte. It uses the
[lifted interpreter](../exact/lift.h) for 16 or 32 KiB NTSC NROM programs whose
work runs in the NMI handler. One step represents one handler invocation.
The interpreter omits most hardware and does not measure console time. For
gameplay on other boards, use [ratnes search](../../../docs/search.md).

A counterexample is a candidate for replay. A successful measurement or
routine check covers only its inputs and assumptions. Use
[liftcheck](../../../docs/semantics-lift.md) to verify supported proof claims.
The related [sym](../sym/README.md) tool generates candidate tables.

## Run an example from the checkout

Use a POSIX system with Python 3, Clang or GCC and pthreads. From the
repository root, choose a new folder for the example and set RATNES to the
absolute path of your emulator.

```sh
export RATNES=/absolute/path/to/ratnes
root="$PWD"
python3 -B tools/lift/sym2/example.py /tmp/sym2-example
python3 -B tools/lift/sym2/build.py /tmp/sym2-example/sym2
cd /tmp/sym2-example
./sym2 selftest move.nes move.pad
./sym2 measure move.nes move.cfg move.pad > stats.txt
./sym2 contract move.nes move.spec
./sym2 beam move.nes move.cfg routes --threads 2 --width 32 --len 40 --every 32 -- move.pad
./sym2 materialize routes/w0000.walk.pad candidate.pad move.pad
python3 -B "$root/tools/lift/sym2/confirm.py" --emu "$RATNES" --sym2 ./sym2 --rom move.nes --pad move.pad --peek 0012,0013 --at 220
python3 -B "$root/tools/lift/sym2/confirm.py" --emu "$RATNES" --sym2 ./sym2 --rom move.nes --pad candidate.pad
cd "$root"
```

The pad waits 20 steps and presses Right for 200. The position is stored
in $0012 and $0013, high byte first. Each Right adds two. The routine
check tries all 65,536 initial positions with the other state fixed at
entry. Expect `assert add2: holds (0 failing)` and `0012=01 0013=90` at
step 220 (400 in decimal). The console check should print
`steps=220/220 frames=224 lags=0 status=MATCH`.

The demo also reads Left and Right together. That input adds ten on a
different path. This is why the routine check alone cannot bound a whole
game. Inspect `routes/witnesses.tsv` for the discoveries. Parallel workers
can report them in different orders. A standard controller normally
prevents opposite directions, so check your rules before using a route.

For the synthetic tests run `python3 -B -m unittest discover -s tests -p test_lift_sym2.py`
from the checkout with RATNES set. No external ROM is needed.

## Step pads

Each line represents one step. Write eight positions in `RLDUTSBA` order
and replace released buttons with dots. An optional second pad follows
a vertical bar. For example, `R.......|.......A` holds Right on controller 1
and A on controller 2. Use distinct basenames for your pads. Blank lines
and lines starting with `#` are ignored. The model has no reset input.

## Commands

```text
sym2 selftest ROM PAD..                  sym_step == lift_step_fast after every step, and every RAM
                                         change is explained by a decoded write
sym2 measure  ROM CFG [--big N] PAD..    replay runs; per-class advance, write sites, writer
                                         signatures, changes of the "area" bytes
sym2 fuzz     ROM CFG OUT [opts] -- PAD..   random walks from snapshots of the runs
sym2 beam     ROM CFG OUT [opts] -- PAD..   beam search over the 64 combinations of R L D U B A
sym2 replay   ROM CFG PAD [--from S] [--to E] [--peek A,B,..]   per-step listing with write PCs
sym2 contract ROM SPEC                   exhaustive check of a routine's local contract
sym2 materialize WALK OUT PAD..          walk file -> full step pad (prefix from the named run)
sym2 ramtrace ROM PAD OUT                RAM after power-on and after every step (2048 B each)
sym2 classes  ROM CFG KEY OUT [opts] -- PAD..   distinct abstract classes reached by random walks
```

`fuzz`/`beam` options: `--threads T --walks N --len L --style S` (0 uniform, 1 biased
hold-right/jump, 2 held combinations, 3 mutate the run's own continuation; default: mixed)
`--seed X --every K` (snapshot every K-th step) `--filter v1,v2,..` (snapshot only when the key
bytes have these hex values, `*` for any) `--big N` (write a witness for every new pair of
writer set and delta above N) `--maxwit M` `--width W` `--last` (beam: rank by the last step's
advance). The baseline (the runs themselves) decides novelty: a witness is written when a class
exceeds the baseline's maximum, when a new write site, writer signature or area change appears,
or on an interpreter error. Witnesses are walk-only files whose second line names the prefix.

## CFG file

```text
pos HI LO          # 16-bit position whose per-step advance is measured (hex RAM addresses)
sub ADDR           # optional fraction byte (used by beam scoring)
key A B ..         # up to 8 bytes; statistics are split by their values before the step
area A B ..        # bytes whose change marks an area change (also logged with pre-position)
watch A B ..       # more bytes whose writes are attributed
track A B ..       # bytes whose post-step value ranges are reported per class
```

## SPEC file (contract)

See the header of `contract.c`. In short: `base PAD STEP PC` picks the state just before `PC`
executes. `in LOC LO HI` enumerates inputs. `assert NAME RPN..` must hold for every combination.
The report gives the number of combinations, failures, `regfree` register-independence checks and
the RAM bytes read before written that were not enumerated.

## KEY file (classes)

`classes` starts walks from the steps of the runs whose CFG `key` bytes match `--filter` (with
`--first`, only the first such step of each run) and counts the distinct classes at frame ends:
in total, per frame, per column, against the number of walks (does the count saturate?) and an
incidence-based richness estimate (Chao2). `--loo` repeats the count without each group and with
each group alone, on the same sample. `--cuts PC,..` also classes the state at each listed PC inside
every frame (the frame is re-run from its start up to the PC) and counts each cut separately, with
a `total` line per key. `--live` reports, per key byte, the frames in which it was read before being
written. `--cover OUT ADDR=VAL,..` writes, for the frames whose start state has those RAM values, every
executed PC (`pc` lines), the lowest and highest X, Y and S seen at each executed PC (`r` lines), and each
store PC's lowest and highest written address (`w` lines).

```text
group NAME           start a group of key bytes
b ADDR MASK          one RAM byte, masked (hex)
r LO HI MASK         a range of RAM bytes, each masked
z ADDR               one RAM byte reduced to a zero test
t ADDR T1 [T2 ..]    one RAM byte reduced to its bracket: how many of the thresholds (hex) it reaches
col HI LO SHIFT      column of a record: (256*ram[HI] + ram[LO]) >> SHIFT
watch ADDR           report the values written to ADDR during the walks, and the writing PCs
variant NAME G..     also count the key without the named groups
```

Walk options: `--walks N --len L --style S` (as for `fuzz`, default mixes styles 0, 1 and 3)
`--seed X --threads T`. Memory is about `N*(L+1)*(1+cuts)*(8*keys+9)` bytes, where `keys` counts the
full key, the variants and, with `--loo`, two per group.

## Confirming on the console

`confirm.py` compares all 2,048 bytes of RAM after each step with
`ratnes pipe` at frame boundaries. It uses NTSC, zero-filled RAM and power-on
alignment 0. It repeats the inputs until the next RAM image matches, for up to
12 frames by default. Change that limit with `--patience`. The four startup
frames in this example do not count as lag.

If RAM differs, the report lists the first differing bytes as address,
console value and lifted value. Even an interrupt's saved status on the
stack can expose a difference. Matching RAM does not check every register,
picture or input-read time. A partial trace never counts as a match. With
`contract`, inspect the individual assertion results. A successful process
exit indicates that evaluation finished, including when an assertion failed.
The sampled `regfree` check compares RAM for the tested register values only.
