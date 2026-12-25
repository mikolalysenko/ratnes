"""labelfit.py FROM.cfg TO.cfg: do rows in FROM's loader form (label = phase of 071F, label2 = a class of some cell, links 06A0 -> cell from the `strict` lines) fit rows in TO's loader form? CALCULATED from the two settings.
For every label of FROM: which labels of TO take it (all links of TO's label contained), else what is missing least."""
import sys,collections
F=2**256-1
def text(m):
    x=[v for v in range(256) if m>>v&1];o=[];i=0
    if len(x)==256: return 'all'
    while i<len(x):
        j=i
        while j+1<len(x) and x[j+1]==x[j]+1: j+=1
        o.append('%02X'%x[i] if i==j else '%02X-%02X'%(x[i],x[j]));i=j+1
    return '{'+','.join(o[:10])+(',..' if len(o)>10 else '')+'}'
def read(p):
    L=[];S=collections.defaultdict(dict);T={}
    for l in open(p):
        w=l.split()
        if not w: continue
        if w[0] in('label','label2'): L.append((int(w[1]),[int(x,16) for x in w[2:]]))
        elif w[0]=='strict': S[int(w[1])][int(w[3]),int(w[4])]={int(w[i]):int(w[i+1],16) for i in range(5,len(w)-1,2)}
        elif w[0]=='top': T[int(w[1])]=int(w[2],16)
    return L,S,T
if __name__=='__main__':
    A,B=read(sys.argv[1]),read(sys.argv[2]);ex=next(iter(A[1].values()));print('labels',[('%03X'%c,len(s)) for c,s in A[0]],'->',[('%03X'%c,len(s)) for c,s in B[0]],'; links per label',len(ex),len(next(iter(B[1].values()))))
    def sets(R,k):      # label k as (phase, second class) -> its two sets
        n=len(R[0][0][1]);return {R[0][0][0]:R[0][0][1][k%n],**({R[0][1][0]:R[0][1][1][k//n]} if len(R[0])>1 else {})}
    for k in sorted(A[1]):
        z=A[1][k];sa=sets(A,k);keys={v for v in next(iter(z.values())) };best=None;good=[]
        def of(c,R=z,s=sa):      # what the row says about cell c: its label sets and the union over the links
            m=s.get(c,F)
            for (p,q),r in R.items():
                if q==c: u=0; [u:=u|x for x in r.values()];m&=u
                if p==c: m&=sum(1<<v for v in r)
            return m
        for j in sorted(B[1]):
            y=B[1][j];sb=sets(B,j);miss=[]
            for c,m in sb.items():
                if of(c)&~m: miss.append('%03X in %s, has %s'%(c,text(m),text(of(c))))
            for (p,q),r in y.items():
                a=z.get((p,q))
                for v in sorted(set(z[next(iter(z))])):
                    have=a.get(v,0) if a else of(q)
                    if have&~r.get(v,0): miss.append('link %03X %03X at %02X: %s, has %s'%(p,q,v,text(r.get(v,0)),text(have)));break
            if not miss: good.append(j)
            elif best is None or len(miss)<len(best[0]): best=(miss,j)
        print('label',k,{'%03X'%c:text(m) for c,m in sa.items()},'06A0',text(of(0x6A0)),'0726',text(of(0x726)),'-> fits',good if good else 'none; nearest %d lacks %d: %s'%(best[1],len(best[0]),'; '.join(best[0][:3])))
