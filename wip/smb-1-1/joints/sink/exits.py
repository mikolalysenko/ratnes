"""exits.py SINK-frames.rltj [ROWS]: the ways out of a sinking book by kind, and what those with 0772 = 00 lack against the start rows of the loading behind the pipe (entry/hand-rows.txt, rows 32 and 34; 0762 may be 00 or 05 for the gate version). CALCULATED."""
import sys,collections,re
sys.path.insert(0,'$WORK/tools')
from fit import *
from join import Piece
J='$WORK/tools/'
def cells(t): return [c for w in t.split() for c in range(int(w.split('-')[0],16),int(w.split('-')[-1],16)+1)]
def wants():
    W={};L=open(J+'entry/hand-rows.txt').read().split('\n');at=next(i for i,l in enumerate(L) if l.startswith('# start row 32'))
    for part in L[at+1][7:].split(';'): v,cs=part.split(' at ');W.update({c:1<<int(v,16) for c in cells(cs)})
    for part in L[at+2][6:].split(';'):
        cs,v=part.split(' in ');
        if '..' in v: continue
        m=0
        for z in v.strip().strip('{}').split(','): q=z.split('-');m|=sum(1<<x for x in range(int(q[0],16),int(q[-1],16)+1))
        W.update({c:m for c in cells(cs)})
    W[0x779]=sum(1<<v for v in range(256) if not v&1);W[0x762]=0x21;return W
if __name__=='__main__':
    P=Piece(0,'sink',sys.argv[1]);W=wants();G=collections.Counter();lack=collections.OrderedDict();n=0
    for i,r,XX,to in P.bonds:
        for x,t in zip(XX,to):
            if t>=2**31: continue
            V=value_sets(P.B,x);G[(text(V[0x772]),text(V[0xE]),text(V[0x71F]),text(V[0x725]),x.st.flags[2])]+=1
            if V[0x772]==1:
                n+=1
                for c,m in W.items():
                    if V[c]&~m: lack.setdefault(c,0);lack[c]|=V[c]&~m
    print(len(P.rows),'gate rows,',sum(G.values()),'ways out:');K=collections.Counter()
    for k,v in G.items(): K[k[0],k[1],k[4]]+=v
    for k,v in sorted(K.items()): print('  %d with 0772 = %s, 000E = %s, pending %d'%(v,*k))
    print(n,'with 0772 = 00 lack:',' '.join('%03X{%s}'%(c,text(m).strip('{}')[:30]) for c,m in sorted(lack.items())) or 'nothing')
