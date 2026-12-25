"""nowhere.py CHAIN.json FROM TO [N]: what the ways out of the book FROM that fit no row lack against the rows of TO (nearest row each, by the bytes that miss); counted by kind (0772, 000E, 07F8, pending). Reads only."""
import sys,json,collections
from fit import *
from join import Piece,crosses,stray
P=json.load(open(sys.argv[1]));path={b['name']:b.get('path') for b in P['books']};A=Piece(0,sys.argv[2],path[sys.argv[2]]);K=[Piece(1+i,n,path[n]) for i,n in enumerate(sys.argv[3].split(','))];top=int(sys.argv[4]) if len(sys.argv)>4 else 6
R=collections.Counter();why=collections.defaultdict(collections.Counter);ok=collections.Counter()
for i,r,X,to in A.bonds:
    for x,t in zip(X,to):
        if t>=2**31: continue
        V=value_sets(A.B,x);k=(text(V[0x772]),text(V[0xE]),text(V[0xB5]),text(V[0x7F8]),'pending' if x.st.flags[2] else 'not pending');R[k]+=1;best=None
        if stray(A.B,x): why[k]['stray']+=1;continue
        for T in K:
            for q,row,need in T.at.get(x.st.pc,()):
                if any(f!=2 and f!=y for f,y in zip(row.st.flags,x.st.flags)): continue
                bad=['%X %s wants %s'%(c,text(V[c])[:26],text(m)[:26]) for c,m in need if V[c]&~m]
                if not bad: bad=crosses(A.B,x,T.B,row)[0];bad=[str(b)[:110] for b in bad]
                if best is None or len(bad)<len(best[1]): best=((T.name,q),bad)
                if not bad: break
        if best is None: why[k]['no row with this interrupt state']+=1
        elif not best[1]: ok[k]+=1
        else: why[k][best[0][0]+' row %d: '%best[0][1]+'; '.join(best[1][:7])+(' .. %d in all'%len(best[1]) if len(best[1])>7 else '')]+=1
for k,n in R.most_common(top): print(n,k,'fit',ok[k]);[print('    %d x %s'%(c,w[:600])) for w,c in why[k].most_common(3)]
