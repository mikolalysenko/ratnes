#!/bin/sh
# chain.sh PART PART ..: runs the parts one after the other, each from the exit rows of the one before (the first from FROM, if set); widens tables and repeats up to 6 times where a store leaves the table
D=${INTRO_D:-$TMP/intro}; H=$(cd $(dirname "$0") && pwd); prev=$FROM
for p in "$@"; do
  for i in 1 2 3 4 5 6; do
    free=$(python3 -c "import shutil;print(int(shutil.disk_usage('/System/Volumes/Data').free/1e7))"); on=local; [ "$free" -lt 3015 ] && on=ct
    ON=$on FROM=$prev $H/w.sh $p ${STEPS:-8000000} ${SEC:-300} ${MB:-1500} > /dev/null
    grep -q 'table broken\|outside the table' $D/$p.out || break
    python3 $H/widen.py $p | tail -4 | cut -c1-120 | tr '\n' ';'; echo " (widened, run $i)"
  done
  echo "$p from ${prev:-sets} on $on: $(grep -h '^closed\|CLOSED\|^STOP\|KILLED\|^bound\|start rows\|refuse\|rows of the gate\|^WHY\|not started' $D/$p.out | cut -c1-170 | tr '\n' '|') heads $(grep -c '^head' $D/$p.out)"
  [ -f $D/$p-gate.rltj ] || exit 1
  prev=$p
done
