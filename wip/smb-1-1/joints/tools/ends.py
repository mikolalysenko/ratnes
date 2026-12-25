#!/usr/bin/env python3
"""ends.py BOOK.rltj [CONTRACT]: the exits of the start contract (default: of the first bond) by class: 0770 0772 000E 00B5 0752 and interrupt; for each class the number of exits, g, and the union of some cells. Reads only."""
import sys,collections
sys.dont_write_bytecode=True;sys.path.insert(0,'$WORK/tools')
from slimbook import opened
from gates import value_sets
from links import text,FULL
KEY=[0x770,0x772,0xE,0xB5,0x752];SHOW=[0x725,0x726,0x71F,0x73D,0x7F8,0x7F9,0x7FA,0x787,0x750,0x751,0x75B,0x762,0x757,0x6D6,0x723,0x773,0x300,0x746,0x757,0xCE,0x71A,0x398,0x3A1,0x399]
def main(p,want=None):
    B=opened(p);root=want if want is not None else next(iter(B.bonds.values()))[0];G=collections.defaultdict(list)
    for j,x in enumerate(B.exits(root)):
        V=value_sets(B,x);G[tuple(text(V[c]) for c in KEY)+(x.st.flags[2],)].append((j,x,V))
    print('%s contract %d: %d exits in %d classes (0770 0772 000E 00B5 0752, interrupt pending)'%(p.split('/')[-1],root,len(B.exits(root)),len(G)))
    for k,l in sorted(G.items(),key=lambda t:-len(t[1])):
        u=[0]*2048
        for j,x,V in l:
            for c in SHOW: u[c]|=V[c]
        print('%4d x %s | g %s | %s'%(len(l),' '.join(map(str,k)),sorted({x.g for j,x,V in l})[:5],' '.join('%X=%s'%(c,text(u[c])) for c in SHOW if u[c]!=FULL)))
if __name__=='__main__': main(sys.argv[1],int(sys.argv[2]) if len(sys.argv)>2 else None)
