#!/bin/bash
# mkp.sh PIECE NAME [options of coarse.py]: gNAME.cfg (coarse.py part=PIECE) and NAME.cfg, NAME.nes (src/mkp.py, options in env MKP)
cd $WORK/gen/scouts/sub4k/wf/one-one-failures/proof/first/w || exit 1
P="$1"; N="$2"; shift 2
./mk.sh coarse.py "g$N" a2=3 part=$P "assume=92B0:340" gate=1 price=1 o2=1 "sets=75:0|3|4,5|B|1,2,6-A,C-FF" col=1 o1=1 page0=sum "$@" 2>&1 | tail -2 | cut -c1-260 && python3 ../src/mkp.py "g$N.cfg" "$N.cfg" part=$P $MKP | cut -c1-300 && mv "g$N.nes" "$N.nes" && rm -f "$WORK/gen/scouts/sub4k/wf/one-one-failures/proof/first/w/g$N.cfg"
