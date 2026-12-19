#!/usr/bin/env bash
# Download the compare-public-results artifact from a compare.yml run and update
# tests/expected/compare-public.txt. Does not run any mutating git command.
#
# Usage:
#   tools/compare/public/accept.sh [RUN_ID]
#
# When RUN_ID is omitted, picks the latest completed compare.yml run on main.
set -euo pipefail

root=$(cd -- "$(dirname -- "$0")/../../.." && pwd -P)
dest="$root/tests/expected/compare-public.txt"

run_id=${1:-}
if [[ -z "$run_id" ]]; then
    run_id=$(gh run list --branch main --workflow compare.yml --status completed \
        --limit 1 --json databaseId --jq '.[0].databaseId // empty')
fi
if [[ -z "$run_id" ]]; then
    echo "accept.sh: no completed compare.yml run found (pass RUN_ID explicitly)" >&2
    exit 1
fi

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

echo "Downloading compare-public-results from run $run_id..."
gh run download "$run_id" -n compare-public-results -D "$tmp"

src="$tmp/compare-public.actual.txt"
if [[ ! -s "$src" ]]; then
    echo "accept.sh: artifact missing or empty: $src" >&2
    exit 1
fi

cp "$src" "$dest"
echo "Updated $dest ($(wc -l < "$dest" | tr -d ' ') rows) from run $run_id."
git -C "$root" diff --stat -- tests/expected/compare-public.txt || true
