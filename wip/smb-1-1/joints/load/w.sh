#!/bin/sh
# w.sh s3|u3 PART [FROM] : settings and writer for one part of a loading, here with its own memory limit; FROM = the part before (its exit rows are the start rows)
# the writer: c++ -O2 -std=c++20 -w -o DATA/bw COPY, COPY = proof/intro/bw96i.cpp with one step instead of 640 units for the waiting start rows (q.g-=per)
H=$(cd $(dirname "$0") && pwd); W=${LOAD_D:-$TMP/ace/load}; D=$W/$1; P=$2
FROM=$3 python3 $H/mkload.py $1 $P $D/$P.cfg $OPT || exit 1
export BWPACK=1 BWLONG=1 BWEXITOWN=1 BWPAIRS=ok BWSTEPS=${STEPS:-8000000}; rm -f $D/$P.rltj $D/$P-gate.rltj $D/$P-frames.rltj
[ -n "$3" ] && export BWSTARTROWS=1 BWSEED=$D/$3-gate.rltj
mkdir -p $D/run/$P; cd $D/run/$P || exit 1; rm -f a-gate.rltj
nice -n 10 python3 $WORK/lim.py ${SEC:-100} ${MB:-2500} $W/bw $D/$P.cfg ${NES:-$ROM} $D/$P.rltj > $D/$P.out 2>&1
[ -f a-gate.rltj ] && mv a-gate.rltj $D/$P-gate.rltj
cut -c1-${WID:-240} $D/$P.out | grep -v 'table broken' | grep -v '^head' | head -${N:-24}; echo "table broken: $(grep -c 'table broken' $D/$P.out), heads $(grep -c '^head' $D/$P.out)"
