"""what.py BOOK-frames.rltj "E=B" CELL,CELL ..: what the ways out that satisfy the condition say about these bytes (counted). Reads only."""
import sys,collections
from fit import *
from join import Piece
P=Piece(0,'b',sys.argv[1]);cond=[(int(z.split('=')[0],16),{int(v,16) for v in z.split('=')[1].split(',')}) for z in sys.argv[2].split()];cs=[int(c,16) for c in sys.argv[3].split(',')];D=collections.Counter()
for i,r,XX,to in P.bonds:
    for x,t in zip(XX,to):
        if t>=2**31: continue
        V=value_sets(P.B,x)
        if all(V[c]&~sum(1<<v for v in vs)==0 for c,vs in cond): D[tuple('%X=%s'%(c,text(V[c])[:30]) for c in cs)]+=1
for k,n in D.most_common(int(sys.argv[4]) if len(sys.argv)>4 else 14): print(n,' '.join(k))
