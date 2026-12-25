#!/bin/bash
# mk.sh NAME MODE [options]: build NAME.cfg and NAME.nes
cd $WORK/dying || exit 1
N="$1"; M="$2"; shift 2
python3 dgen.py d0.cfg "$N.cfg" "$M" "$@" && cp -X base-v050.nes "$N.nes" && python3 edrops.py "$N.cfg" "$N.nes" ${ED-739 73B 73A --temp 0EB} | python3 edkeep.py "$N.cfg" > "$N.ed" && cat "$N.ed" >> "$N.cfg"; wc -l "$N.cfg"
