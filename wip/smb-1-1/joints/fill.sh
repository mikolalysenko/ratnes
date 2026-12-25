#!/bin/sh
# fill.sh: puts your own folders into the tools (they name $WORK, $BOOKS, $ROM, $REPO, $TMP and $HOST). Set the variables, then run it once in this folder:
#   WORK=$PWD BOOKS=/data/books ROM=/data/game.nes REPO=/src/ratnes TMP=/tmp/chain HOST=user@builder sh fill.sh
: "${WORK:?}" "${BOOKS:?}" "${ROM:?}" "${REPO:?}" "${TMP:?}" "${HOST:=nowhere}"; export WORK BOOKS ROM REPO TMP HOST
find . -type f \( -name '*.py' -o -name '*.sh' -o -name '*.json' \) ! -name fill.sh -exec perl -pi -e 's/\$(WORK|BOOKS|ROM|REPO|TMP|HOST)\b/$ENV{$1}/g' {} +
find . -name '*.xz' -exec xz -dk {} +
