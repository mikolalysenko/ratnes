"""sink.py LANE.cfg LANE-frames.rltj OUT.cfg [laps=3-4]: the sinking in the pipe (000E = 03 from the touch until 0772 = 00, 48 steps) as a book of its own, made out of the settings of the outdoor piece in front of it.
Start rows: the ways out of that book with 000E = 03 (interrupt not pending), those with the same loader place put together: so its ways out fit by construction, and nobody has to hand over anything special.
Changes: no start row and no price of the lane, price 24 a step on 06DE (30 -> 01; 00 and 31-FF cost nothing), 000E = 03 no longer ends the book, table 06DE open, 0752 00-01. The ways out: 0772 = 00 (endat of the lane), the loader's border of the lane.
Private; changes only settings, proves nothing."""
import sys,collections
sys.path.insert(0,'$WORK/tools')
from fit import *
from join import Piece
a=sys.argv[1:];opt=dict(z.split('=') for z in a[3:]);H=lambda m:'%064x'%m;S=lambda *v:sum(1<<x for x in v);R=range
L=[l for l in open(a[0]).read().split('\n') if l];P=Piece(0,'lane',a[1]);B=P.B
lo,hi=(int(x) for x in opt.get('laps','1-16').split('-'));pages=S(*R(lo,hi+1))
G=collections.OrderedDict();n=0;CLK=any(l.startswith('price %d '%0x7F8) for l in L)      # the lane has the clock in its price: its three lists stay (nothing ticks with 000E = 03, READ B74F), and 07F8 = 04 stays apart from 00-03
BORDER=[[(int(w[i]),int(w[i+1],16)) for i in R(3,len(w)-1,2)] for w in (l.split() for l in L) if w[0]=='endgate' and w[3] not in('14','181')]      # the loader's border at the end of the lane: from there on the next lane's sinking book
for i,r,XX,to in P.bonds:
    for x,t in zip(XX,to):
        if t>=2**31 or x.st.flags[2]: continue
        V=value_sets(B,x)
        if V[0xE]!=8 or not V[0x725]&pages: continue
        if any(all(V[c]&~m==0 for c,m in b) for b in BORDER): n+=1;continue
        fam=[]      # which limits the way out has: 0 = len300, 1 = rec301 (names of the lane's families)
        k=(text(V[0x71F]),text(V[0x725]),text(V[0x726]),text(V[0x773]),tuple(sorted((c,v) for c,v in x.caps)),text(V[0x7F8]) if CLK else '');rel={(p,q):B.rel(z) for p,q,z in x.twos};n+=1
        if k not in G: G[k]=(list(V),rel)
        else:
            U,Q=G[k]
            for c in R(2048): U[c]|=V[c]
            for z in list(Q):
                if z in rel: Q[z]|=rel[z]
                else: del Q[z]
print(n,'ways out at the pipe, not pending,',len(G),'start rows')
top={}
for l in L:
    if l.startswith('top '): w=l.split();top[int(w[1])]=int(w[2],16)
NEW={0x6DE:FULL,0x752:S(0,1)}      # 06DE: the lane's way out says 00 or 30 (own 1758, top 1758 {00,30}); 30 is the truth [READ E0xx: 06DE := 30, then 000E := 03]. A start from 00 costs nothing: 00 -> FF has the price 0 like 30, so the promise is the same, and the loop holds all values
out=[]
for l in L:
    w=l.split()
    if w[0]=='price' and int(w[1]) in (0x7F8,0x7F9,0x7FA): out.append(l);continue
    if w[0] in('alsofirst','alsopair','alsofam','alsocap','alsowait','beginpe','pleak','price'): continue
    if w[0]=='endgate' and l.split()[1:5]==['32855','1','14',H(8)]: continue
    if w[0]=='top' and int(w[1]) in NEW: continue
    if w[0]=='forget': l=' '.join(z for z in w if z=='forget' or int(z) not in NEW)
    if l=='forget': continue
    out.append(l)
at=next(i for i,l in enumerate(out) if l.startswith('pay '));out.insert(at,'price %d '%0x6DE+' '.join(str(24*(48-v) if 0<v<=48 else 0) for v in R(256)))
for c,m in NEW.items(): out+=['top %d %s'%(c,H(m)),'own %d'%c]
out+=['widen %d 1 %s'%(0x6DE,H(FULL)),'widen %d 1 %s'%(0x747,H(top.get(0x747,2**256-1)))]      # both only count down: all their values at once at the waiting loop, not one a round
carry=[(int(l.split()[1]),int(l.split()[2])) for l in out if l.startswith('carry ')];FULL=2**256-1;fams=[l.split()[2] for l in out if l.startswith('famdef ')]
for k,(key,(U,Q)) in enumerate(G.items()):
    sums=[c for c,_ in key[4]]
    for c in R(2048):
        if 0x140<=c<0x200: continue
        T=NEW.get(c,top.get(c,FULL));m=U[c]&T
        if c==0x6DE: assert m&~S(0,0x30)==0,'the way out does not know 06DE'
        assert m,('%03X'%c,text(U[c]),text(T))
        if m!=T: out.append('alsofirst %d %d %s'%(k,c,H(m)))
    for (p,q),z in Q.items():
        rows=['%d %s'%(v,H((z>>(256*v))&FULL)) for v in R(256) if (z>>(256*v))&FULL]      # the whole relation, as the lane's book has it: the checker takes a link over a call only under the same number
        out.append('alsopair %d %d %d '%(k,p,q)+' '.join(rows))
    f=[i for i,nm in enumerate(fams) if nm=='rec301' and len(sums)>=1 or nm=='len300' and len(sums)>=2]
    if f: out.append('alsofam %d '%k+' '.join(map(str,f)))
    print(k,key[:4],'limits',[fams[i] for i in f],'links',sum(1 for z in Q if z in carry),'of',len(Q))
out+=['beginpe 1','alsowait','pleak 24']      # every start row stays a row of the gate, not pending and pending
open(a[2],'w').write('\n'.join(out)+'\n');print(a[2],len(out),'lines; carried links',len(carry))
