#!/usr/bin/env bash
# Rerun every hardware test ROM on the builder and record what each one did in
# tests/expected: blargg.txt (verdicts reported in memory), screen.txt (ROMs
# that report only on screen) and onscreen.txt (the verdicts that can be read
# off the screen), and accuracycoin.txt (each test of the AccuracyCoin ROM, on
# a full run only). Read the diff before committing it: a ROM should only ever
# move toward `pass`.
#
#   tools/matrix.sh                    # every ROM: several minutes
#   tools/matrix.sh apu_test,apu_reset # only these suites; the rest keep their lines
#   tools/matrix.sh accuracycoin       # only the AccuracyCoin ROM
#
# Nothing is copied if any ROM's run could not be classified. See
# tools/builder.sh for the configuration.
set -euo pipefail
root=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
only=${1:-}
if [[ ! $only =~ ^[A-Za-z0-9._,/-]*$ ]]; then
    echo "matrix.sh: suites are names separated by commas" >&2
    exit 2
fi
if [[ $only == accuracycoin ]]; then
    RATNES_TIMEOUT=${RATNES_TIMEOUT:-3000} "$root/tools/builder.sh" coin >&2
    names=(accuracycoin)
else
    RATNES_TIMEOUT=${RATNES_TIMEOUT:-3000} "$root/tools/builder.sh" matrix ${only:+BLARGG=$only} >&2
    names=(blargg screen onscreen accuracycoin)
fi
for name in "${names[@]}"; do
    "$root/tools/builder.sh" run cat "/work/build/expected/$name.txt" > "$root/tests/expected/$name.txt.new"
    mv "$root/tests/expected/$name.txt.new" "$root/tests/expected/$name.txt"
done
python3 -B "$root/tests/blargg_matrix.py" --markdown
python3 -B "$root/tests/accuracycoin_matrix.py" --markdown
