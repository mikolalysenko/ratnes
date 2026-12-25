#!/bin/bash
# gen.sh OUT.cfg [options]: the generator with the options that all books of this series share. Run it inside this folder.
O="$1"; shift
python3 coarse.py e0.cfg "$O" nomain=65 main= off=601 limit=1 "carry=6E0:6E5-6F2,6F4-6FB,6F3;739:73B;E:747" "sets=75:0|4,5|1-3,6-FF" "start=770=1;772=3;E=0,3,6-C;739=0,3,5,7,9,B,D,F,11,13,15,17,19,1B,1D;73B=0-1;722=1" loader=real cutto= "bond=1 2" "set=6E1=58;6E2=48;6E3=38;752=0;773=0,6;14=0-2;300=0-A5;764=0-1" "start2=300=0;301=0;14=0" "$@" || exit 1
# lines that let a routine forget bytes it never touches (needs the game image, only read): fewer rows, never a wrong book
[ -n "$ROM" ] && python3 edrops.py "$O" "$ROM" 739 71F 73B 73A --temp 0EB | python3 edkeep.py "$O" >> "$O"
exit 0
