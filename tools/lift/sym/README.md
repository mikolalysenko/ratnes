# Generate a candidate for liftcheck

These Python tools build [RLFT](../../../docs/semantics-lift.md) tables for
the lifted NTSC NROM model. A table groups states that share selected bits
of the CPU, controller and RAM state. A price on a group is a proposed
lower bound on the remaining cost. The generator is unverified. Use the
checked Linux `liftcheck` to assess each candidate, with the clock,
controller assumptions, goals and bound you expect.

To check a proposed movement rule against concrete inputs or inspect its
RAM writes, try the [sym2 example](../sym2/README.md).

## Try a generated game

From the repository root, set `LIFTCHECK` to the extracted Linux executable.
The example builds a cartridge and two certificates in a temporary directory.
It needs Python 3.9 or newer. The cartridge waits for Start and then counts
five more frames. The checker accepts six frames from Start and rejects seven.

```sh
export LIFTCHECK=/absolute/path/to/liftcheck
PYTHONPATH=tests python3 -B -m unittest -v test_lift_sym.WriterTest
PYTHONPATH=tests python3 -B -m unittest -v test_lift_sym
```

To inspect the checker output directly, run the following example. The
[test program](../../../tests/test_lift_sym.py) also shows how to write
a suffix, split an entry guard and link it to a prefix.

```sh
PYTHONPATH=tests python3 -B - <<'PY'
from test_lift_sym import toy_cert, toy_rom
from test_liftcheck import run_liftcheck
for cost in (6, 7):
    answer = run_liftcheck(toy_rom(), toy_cert(cost), [
        "--expect-clock", "from-start", "--expect-bound", str(cost),
        "--expect-goals", "0014&FF=01",
    ])
    print(answer.returncode, (answer.stdout + answer.stderr).strip())
PY
```

## Build tables for other programs

[rlft.py](rlft.py) provides the abstract state, known-bit joins, controller
splits and writers for RLFT v1 and v3. For a small example you can construct
members directly, as in `toy_members` and `toy_cert`.

[symgen.py](symgen.py) can instead explore successors supplied by an external
program. This interface is for developers who have a compatible abstract
stepper. The release's `liftcheck` checks the finished table and has no
`--dump` option. The test `test_command_writes_a_checkable_candidate` includes
a tiny working stepper specific to the generated game.

```sh
python3 -B tools/lift/sym/symgen.py --rom game.nes --params params.json \
    --oracle "python3 step.py" --work scratch --out candidate.rlft
"$LIFTCHECK" game.nes candidate.rlft --expect-clock from-start --expect-dmc-silent 1
```

Choose new paths for the output and optional JSON report. Use a trusted
command. The generator appends `ROM CERT --dump FILE` to the command.
The stepper must exit successfully and write the successors of each active
member using the binary layout in `rlft.parse_dump`. To signal an unhandled
member, write `memberr INDEX MESSAGE` on standard error. Each round uses its
own scratch directory. Pass `--keep` to retain it.

The JSON parameters select goal triples `[address, mask, value]`, a cost
cap `bound`, the RAM bytes that distinguish classes (`key`), and optional
register, stack, cut-point and forgetting rules. See the module docstring
for the full list. A newly reached or widened class needs another step.
When the classes stop changing, the generator computes capped shortest
costs by traversing incoming edges from the zero-cost classes.

For a suffix, set `roots_file` to a JSON document with an `entries` array.
Each entry holds the 56-byte member record as `member_hex` and its `ram`
triples. `rlft.read_members` reads them from an existing table. The first
member of the new table covers all states at cost zero, followed by the
roots, optional `root_split` nodes and classes. `max_depth` sends paths
past the cutoff to the zero-cost member. Link the result to its prefix
using `liftcheck --via` with `--segment FILE --remaining R`.
