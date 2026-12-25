#!/bin/bash
# run.sh NAME: loading of the room and the drop into it, from the pipe touched outside to the first step of control, as one chain of members (tool gen/room/rel/rise with RISE=1: in play one head a height). Calculates only; the checker decides.
cd $WORK/entrance || exit 1
RISE=1 DUMPH=$1.dump ENDF=$1.end FULLK=1 V=1 MAXH=1500 LIM=${LIM:-60000} SKIP=8EDD,8EE0,8EE4 python3 $WORK/lim.py 110 1500 nice -n 12 ./rise2 $ROM $1.mem 0 "$(cat ent-$1.txt)" > $1.txt 2> $1.err
grep '^heads' $1.txt | cut -c1-200; grep '!!' $1.txt | sort -u | head -4 | cut -c1-420; tail -2 $1.err | cut -c1-200; tail -2 $1.txt | cut -c1-200; ls -la $1.mem $1.end | awk '{print $5,$9}'
