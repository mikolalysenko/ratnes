"""lacks.py FROM.rltj TO.rltj [--exit "770=03,E=0B"] [--rows 0-31]: every exit of a book that fits no row of the other one: the nearest row and what it lacks, alike answers once. CALCULATED."""
import sys
from fit import *
from join import Piece,values
a=sys.argv[1:];A=Piece(0,'from',a[0]);T=Piece(1,'to',a[1]);opt=lambda n,d:a[a.index(n)+1] if n in a else d
want={int(c,16):values(v) for z in opt('--exit','').split(',') if z for c,v in [z.split('=')]};lo,hi=map(int,opt('--rows','0-9999').split('-'));own='--own' in a;seen=collections.Counter()
for i,r,X,to in A.bonds:
    for j,(x,t) in enumerate(zip(X,to)):
        if t>=2**31 and not own: continue
        V=value_sets(A.B,x)
        if any(not V[c]&m for c,m in want.items()): continue
        best=[]
        for k,rr in enumerate(T.rows):
            if not lo<=k<=hi or rr.st.pc!=x.st.pc or rr.st.flags[2]!=x.st.flags[2]: continue
            bad=[b.replace('entry row: ','').replace('bits: ','').replace('table: ','') for b in crosses(A.B,x,T.B,rr)[0]];best.append((len(bad),k,bad))
        n,k,bad=min(best);seen[(n,k,'pend %d'%x.st.flags[2],'; '.join(bad))]+=1
for (n,k,p,b),c in sorted(seen.items()): print('%d exits, %s: %s row %d%s'%(c,p,'FIT' if n==0 else 'nearest',k,'' if n==0 else ' lacks %d: %s'%(n,b[:int(opt('--long',600))])))
