#!/bin/sh
# w.sh PART STEPS SECONDS MB: writes the config of PART and runs the writer; output D/PART.out, book D/PART.rltj, exit rows D/PART-gate.rltj
# FROM=U: starts from the exit rows of part U (D/U-gate.rltj) instead of the seen sets. ON=ct: on a Linux box (bwr) instead of this machine (own memory limit in both cases)
D=${INTRO_D:-$TMP/intro}; H=$(cd $(dirname "$0") && pwd); NES=$ROM
python3 $H/mk.py $1 $D/$1.cfg || exit 1
export BWPACK=1 BWLONG=1 BWEXITOWN=1 BWPAIRS=ok BWSTEPS=$2; rm -f $D/$1.rltj $D/$1-gate.rltj
if [ "$ON" = ct ]; then
  [ -n "$FROM" ] && export BWSTARTROWS=1 BWFROM=$D/$FROM-gate.rltj
  cd $D; env -u BWSTAT -u BWSEED CHK_HOST=$HOST BW_SRC=$H/bw96i.cpp BWFORM=compact BWSEC=$3 BWMB=${CTMB:-$4} nice -n 10 python3 $WORK/bwr $D/$1.cfg $NES $D/$1.rltj > $D/$1.out 2>&1
else
  [ -n "$FROM" ] && export BWSTARTROWS=1 BWSEED=$D/$FROM-gate.rltj
  mkdir -p $D/run/$1; cd $D/run/$1; rm -f a-gate.rltj
  nice -n 10 python3 $WORK/lim.py $3 $4 $D/bw $D/$1.cfg $NES $D/$1.rltj > $D/$1.out 2>&1
  [ -f a-gate.rltj ] && mv a-gate.rltj $D/$1-gate.rltj
fi
cut -c1-${W:-260} $D/$1.out | grep -v 'table broken' | head -${N:-40}
