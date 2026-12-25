#!/usr/bin/env python3
"""endrow.py PART MEMBER [OUT]: the exits of the gate of D/PART-frames.rltj that lead to a member (the end of the piece): registers, interrupt state, price, and for each cell the values allowed. OUT: the union as OUT.sets (form of T15q.sets). Reads only."""
import sys,os
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from startrow import *
p,m=sys.argv[1],int(sys.argv[2]);G=Gate(0,'%s/%s-frames.rltj'%(D,p),True);B=G.B;X=[]
for i,root,to in G.bonds:
    for j,(x,t) in enumerate(zip(B.exits(root),to)):
        if t==m: X.append((i,j,x))
print(p,len(X),'exits to member',m,'| d',B.d,'| prices at',['%03X'%c for c,_ in B.terms])
U=[0]*2048;first=None
for i,j,x in X:
    V=value_sets(B,x)[:2048];st=x.st;dif=[] if first is None else [c for c in range(2048) if V[c]!=first[c]];first=first or V
    print('from row %d exit %d: pc %04X regs %s flags %s shifts %s dmc %s g %d; differs from the first at %s'%(i,j,st.pc,st.regs,st.flags,st.shifts,st.dmc,x.g,' '.join('%03X:%s'%(c,sh(V[c])) for c in dif[:24])));U=[a|b for a,b in zip(U,V)]
one=[c for c in range(2048) if bin(U[c]).count('1')==1];al=[c for c in range(2048) if U[c]==FULL];print('together: cells with one value %d, open %d, in between %d'%(len(one),len(al),2048-len(one)-len(al)))
if len(sys.argv)>3: open(sys.argv[3]+'.sets','wb').write(b''.join(v.to_bytes(32,'little') for v in U));print('written',sys.argv[3]+'.sets')
for a,b,v in runs(U): print('%s %s'%('%04X'%a if a==b else '%04X-%04X'%(a,b),sh(v)))
