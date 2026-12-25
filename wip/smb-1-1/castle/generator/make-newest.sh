#!/bin/bash
# make-newest.sh OUT.cfg GAME.nes : the settings of the newest run of F (the castle's flag in any place 0-5, with the limits on list 0300; about 50 MB). Run it inside generator/ with ../tables linked as tables.
# It needs loader-states.txt and loader-late.txt beside it (see README, "Files that are not here").
[ $# = 2 ] || { echo "make-newest.sh OUT.cfg GAME.nes"; exit 2; }
[ -e tables ] || ln -s ../tables tables
python3 coarse.py tables/e0.cfg "$1.raw" \
  'nomain=65' \
  'off=601' \
  'carry=6E0:6E5-6F2,6F4-6FB,6F3;739:73B;E:747' \
  'loader=real' \
  'bond=1 2' \
  'a2=2' \
  'page0=cut' \
  'piece=pole' \
  'regions=pp' \
  'limit=' \
  'main=' \
  'sets=75:0|4,5|1-3,6-FF;385:0|1|2|3|4|5|6-FF;221:0|1|2|3|4|5|6-FF' \
  'from=204' \
  'late=1' \
  'pages=all' \
  'ground=1' \
  'fall1=1' \
  'wid=1' \
  'o398=1' \
  'open=1' \
  'assume=' \
  'cutto=' \
  'lim3=1' \
  'flag=any' \
  'flag14=0' \
  'start=770=1;772=3;E=4,5;1D=3;746=0;6CB=0;722=1;739=0,3,5,7,9,B,D,F,11,13,15,17,19,1B,1D;73B=0-1;57=0;705=0;1B=30-31;B5=1;CE=0-B0;9F=0-5,FB-FF' \
  'start2=300=0-A5;14=1-2;75C=0;760=0;750=25,A5,C2;752=0;757=0;16=0-1,6,31;17=0-1,6,31;18=0-1,6,31;19=0-1,6,31;1A=0-1,6,31' \
  'set=10F=0-4;750=25,29,A5,C2;75C=0-1;760=0-1;6E1=58;6E2=48;6E3=38;752=0;769=0;758=0;75F=0;757=0-1;759=0;773=0,6;14=0-2;300=0-E2;16=0-1,6,16,2F,31;17=0-1,6,16,2F,31;18=0-1,6,16,2F,31;19=0-1,6,16,2F,31;1A=0-1,6,16,2F,31;1B=30-31' \
  || exit 1
python3 edrops.py "$1.raw" "$2" 739 71F 73B 73A --temp 0EB | python3 edkeep.py "$1.raw" >> "$1.raw"      # bytes that a routine may leave out because it doesn't look at them
python3 addpole.py "$1.raw" "$1" clock && rm -f "$1.raw"      # the price: the clock's units, the stage 0746, 0772
