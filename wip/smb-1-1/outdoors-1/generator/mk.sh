#!/bin/sh
# mk.sh GENERATOR NAME [options]: NAME.cfg and NAME.nes as real.sh + go.sh + r.sh make them (real image), with my copy GENERATOR of the generator
cd $WORK/gen/scouts/sub4k/wf/one-one-failures/proof/first/w || exit 1
G="$1"; N="$2"; shift 2
python3 $G e0.cfg "$N.cfg" nomain=65 main= off=601 limit=1 cutto=398 "carry=6E0:6E5-6F2,6F4-6FB,6F3;739:73B;E:747" "sets=75:0|4,5|1-3,6-FF" "set=6E1=58;6E2=48;6E3=38;752=0-2;773=0,6;14=0-3;300=0-A5" "start=770=1;772=3;E=0,3,6-C;739=0,3,5,7,9,B,D,F,11,13,15,17,19,1B,1D;73B=0-1;722=1" "start2=300=0;301=0" loader=real cutto=398 "bond=1 2" "set=6E1=58;6E2=48;6E3=38;752=0;773=0,6;14=0-2;300=0-A5;764=0-1" "start2=300=0;301=0;14=0" "$@" || exit 1
cp "$ROM" "$N.nes"
python3 $WORK/gen-fast/bw/edrops.py "$N.cfg" "$N.nes" 739 71F 73B 73A --temp 0EB | python3 edkeep.py "$N.cfg" >> "$N.cfg"
