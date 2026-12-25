"""lackby.py FROM.rltj TO.rltj ROW [CELL=v ..]: the ways out of FROM (only those that leave the book, with the interrupt state of the row and the bytes named) against ONE start row of TO: which bytes say too little, alike ones in one line. Reads only."""
import sys
from fit import *
from join import Piece
a=sys.argv[1:];X=Piece(0,'x',a[0]);T=Piece(1,'t',a[1]);r=T.rows[int(a[2])];need=value_sets(T.B,r);pick=[(int(z.split('=')[0],16),int(z.split('=')[1],16)) for z in a[3:]];V0={};n=0
for i,rr,XX,to in X.bonds:
    for x,t in zip(XX,to):
        if t>=2**31 or x.st.flags[2]!=r.st.flags[2]: continue
        V=value_sets(X.B,x)
        if any(not V[c]>>v&1 for c,v in pick): continue
        n+=1
        for c in range(2048):
            if V[c]&~need[c]: V0.setdefault(c,[0,need[c]]);V0[c][0]|=V[c]
print(n,'ways out;',len(V0),'cells say too little for row',a[2]);g={}
for c,(m,w) in V0.items(): g.setdefault((text(m)[:50],text(w)[:70]),[]).append(c)
for (m,w),cs in sorted(g.items(),key=lambda z:-len(z[1]))[:60]:
    R=[];cs.sort()
    for c in cs:
        if R and R[-1][1]==c-1: R[-1][1]=c
        else: R.append([c,c])
    print('  ',len(cs),' '.join('%X'%p if p==q else '%X-%X'%(p,q) for p,q in R)[:260],'| says',m,'| wants',w)
