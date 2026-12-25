#!/usr/bin/env python3
"""bonds.py PART [N] [CELL,CELL ..]: the rows (heads) of the gate of D/PART-frames.rltj and their exits: price g, and the values of some cells. Reads only."""
import sys,os
sys.dont_write_bytecode=True;sys.path.insert(0,os.path.expanduser('$WORK/other/gen/book-death/links'))
from links import *
from chainfile import Gate
from gates import value_sets
D=os.environ.get('INTRO_D','$TMP/intro')
def sh(m):
    v=[x for x in range(256) if m>>x&1]
    if len(v)==256: return 'all'
    r=[];i=0
    while i<len(v):
        j=i
        while j+1<len(v) and v[j+1]==v[j]+1: j+=1
        r.append('%02X'%v[i] if i==j else '%02X-%02X'%(v[i],v[j]));i=j+1
    s=','.join(r);return s if len(s)<40 else s[:37]+'..(%d)'%len(v)
if __name__=='__main__':
    p=sys.argv[1];n=int(sys.argv[2]) if len(sys.argv)>2 else 12;cs=[int(c,16) for c in (sys.argv[3] if len(sys.argv)>3 else '77F,7A0,772,773,73C').split(',')]
    G=Gate(0,'%s/%s-frames.rltj'%(D,p),True);B=G.B;show=lambda r:' '.join('%03X=%s'%(c,sh(value_sets(B,r)[c])) for c in cs)
    print(p,'heads',len(G.rows),'d',B.d,'prices at',['%03X'%c for c,_ in B.terms])
    for k,(i,root,to) in enumerate(G.bonds[:n]):
        e=B.pacts[root][0];print('row %d contract %d g %d pc %04X nmi %s | %s'%(i,root,e.g,e.st.pc,e.st.flags,show(e)))
        for j,(x,t) in enumerate(zip(B.exits(root),to)): print('    exit %d g %d (%+d) -> %s nmi %s | %s'%(j,x.g,x.g-e.g,t,x.st.flags,show(x)))
