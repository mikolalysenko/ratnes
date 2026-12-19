#!/usr/bin/env bash
# Have the hosted job check the proofs of this working tree, and wait for the
# answer. The compiler's prover needs more machine than the shared builder
# has, so proofs are checked by .github/workflows/check.yml, which stops after
# its proof step for a branch named proof/NAME.
#
#   tools/prove.sh NAME          # NAME: letters, digits and dashes; one per piece of work
#   tools/prove.sh --test NAME   # the proofs, then the whole test suite on the checked
#                                # executables (branch try/NAME; about ten minutes)
#
# It snapshots the tree as it is (tracked and new files, not ignored ones)
# into a commit that no local branch points to, pushes that to proof/NAME on
# the public repository, and prints either "proved" or the end of the failing
# step's log. Your branch, index and files are not touched. One attempt takes
# a few minutes: think before you push, and never run two at once for one NAME.
#
# Before pushing it refuses a tree that adds anything that must not be
# published: ROM images and other binaries, large files, and text matching the
# patterns in ~/.config/ratnes/private-patterns (one extended regex a line),
# which every machine that pushes must have.
set -euo pipefail
kind=proof
if [[ ${1:-} == --test ]]; then
    kind=try
    shift
fi
name=${1:?usage: prove.sh [--test] NAME}
[[ $name =~ ^[a-z0-9][a-z0-9-]*$ ]] || { echo "prove.sh: NAME must be lowercase letters, digits and dashes" >&2; exit 2; }
root=$(cd "$(dirname "$0")/.." && pwd)
cd "$root"
patterns=${RATNES_PRIVATE_PATTERNS:-$HOME/.config/ratnes/private-patterns}
[[ -s $patterns ]] || { echo "prove.sh: $patterns is missing: refusing to publish an unchecked tree" >&2; exit 2; }

index=$(mktemp)
trap 'rm -f "$index"' EXIT
cp "$(git rev-parse --git-path index)" "$index"
export GIT_INDEX_FILE=$index
git add -A
git fetch -q origin main
base=origin/main

bad=$(git diff --cached --numstat "$base" | awk '$1 == "-" { print $3 }')
[[ -z $bad ]] || { echo "prove.sh: refusing to publish binary files:" >&2; echo "$bad" >&2; exit 2; }
bad=$(git diff --cached --name-only --diff-filter=AM "$base" | grep -E -i '\.(nes|fds|unf|unif|zip|7z|fm2|sav|bin)$' || true)
[[ -z $bad ]] || { echo "prove.sh: refusing to publish these files:" >&2; echo "$bad" >&2; exit 2; }
# The corpus manifests are JSON text listing published runs; they may be larger.
big=$(git diff --cached --name-only --diff-filter=AM "$base" | while IFS= read -r f; do
    [[ $f =~ ^tools/compare/corpus/[a-z_]+\.json$ ]] && continue
    [[ -f $f && $(wc -c < "$f") -gt 400000 ]] && echo "$f"; done || true)
[[ -z $big ]] || { echo "prove.sh: refusing to publish files over 400 kB:" >&2; echo "$big" >&2; exit 2; }
hits=$(git diff --cached "$base" | grep -E '^\+' | grep -E -n -f "$patterns" | cut -c1-160 || true)
[[ -z $hits ]] || { echo "prove.sh: refusing to publish lines that match the private patterns:" >&2; echo "$hits" >&2; exit 2; }

tree=$(git write-tree)
commit=$(git commit-tree "$tree" -p "$(git rev-parse HEAD)" -m "Proof attempt: $name")
unset GIT_INDEX_FILE
git push -q -f origin "$commit:refs/heads/$kind/$name"
echo "prove.sh: pushed $commit to $kind/$name; waiting for the hosted job" >&2

find_run() {
    id=
    for _ in $(seq "$1"); do
        id=$(gh run list --commit "$commit" --json databaseId --jq '.[0].databaseId' 2>/dev/null || true)
        [[ -n $id ]] && return 0
        sleep 5
    done
    return 1
}
# A push starts no run when the files it changes are all ones the workflow
# ignores, which is the case for a snapshot of a tree that is already
# committed. Then the run is asked for by name.
if ! find_run 12; then
    gh workflow run check.yml --ref "$kind/$name" >&2
    find_run 36 || { echo "prove.sh: no hosted run appeared for $commit" >&2; exit 3; }
fi
while :; do
    state=$(gh run view "$id" --json status,conclusion --jq '.status + " " + (.conclusion // "")')
    [[ $state == completed* ]] && break
    sleep 20
done
if [[ $state == "completed success" ]]; then
    if [[ $kind == try ]]; then
        echo "proved and tested: every goal and every test of try/$name at $commit"
    else
        echo "proved: every goal of proof/$name at $commit"
    fi
    exit 0
fi
echo "failed ($state). The failing step's log ends:"
# Bazel's progress lines are dropped: what is left is the compiler's account of
# each goal it could not prove, which says what is known and how to answer it.
gh run view "$id" --log-failed | cut -f3- | sed -E 's/^[0-9T:.-]+Z //' |
    grep -v -E '^\[[0-9,]+ / [0-9,]+\]|^INFO: |^Loading:|^Analyzing:' | tail -n "${RATNES_PROVE_LINES:-300}"
exit 1
