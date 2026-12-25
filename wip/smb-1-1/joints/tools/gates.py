"""gates.py: the rule of notes/CONTINUATION.md, before it is written for the checker: does every state of row r under book A's table satisfy row e under book B's table, and how do the prices differ. Proves nothing. Private, never publish.
Use: from gates import crosses, dearer   or   python3 gates.py A.rltj B.rltj [exits] (entry of A's first bond, or its exits, against the entry of B's first bond)"""
import sys
from links import *
def value_sets(A,r):
    """V(c) for the 2,048 bytes and A, X, Y, as typed_sum::view has it: known bits and row sets, and the table set unless all bits are known"""
    own={}
    for c,p in r.ones: own[c]=own.get(c,FULL)&A.set(p)
    st=r.st;return [A.view(st,(),c)&own.get(c,FULL)&(FULL if c>=2048 or st.bits(c)[1]==255 else A.kind(c)) for c in range(2051)]
def stray(A,r):
    """typed_law::stray: the first listed byte is known and not in the table's set. Then nothing of the table is known to hold"""
    if not r.ones or r.ones[0][0]>=2048: return False
    c=r.ones[0][0];v,m=r.st.bits(c);return m==255 and not A.kind(c)>>v&1
def both(st,c,d): return st.bits(c)[1]==255 and st.bits(d)[1]==255
def allowed(A,r,V,c,d):
    """for each value v of c the values of d that V and the pairs of A's table and of row r on these two bytes allow"""
    R=[(x,y,A.rel(q)) for x,y,q in list(A.pairs)+[t for t in r.twos if not both(r.st,t[0],t[1])] if (x,y) in((c,d),(d,c))];out={}
    for v in vals(V[c]):
        m=V[d]
        for x,y,q in R:
            if x==c: m&=q>>(256*v)&FULL
            else: m&=sum(1<<w for w in vals(m) if q>>(256*w+v)&1)
        if m: out[v]=m
    return out
def difference(V,old,new):
    """sum over the bytes of the highest (new weight - old weight): old and new are {byte: list of 256 weights}"""
    t=0
    for c in set(old)|set(new):
        f=old.get(c);g=new.get(c);t+=max(((g[v] if g else 0)-(f[v] if f else 0) for v in vals(V[c])),default=0)
    return t
def added(pairs):
    """{byte: 256 weights}; a byte may be listed more than once"""
    out={}
    for a,w in pairs: out[a]=[x+y for x,y in zip(out[a],w)] if a in out else list(w)
    return out
def loads(B,q): return added([(a,B.table(f)) for a,f in B.sums[q]])
def crosses(A,r,B,e):
    """(list of failures, how the sums cross)"""
    V=value_sets(A,r);bad=[];how=[]
    if stray(A,r): return ['stray: the row leaves its own table'],[]
    s=State({},e.st.regs,e.st.pc,e.st.flags,e.st.shifts,e.st.dmc,e.st.tick);bad+=['hardware: '+t for t in lacks(s,r.st)]
    for c in range(2048):
        x=V[c]&~B.kind(c)
        if x: bad.append('table: %s in %s, open %s'%(cellname(c),text(B.kind(c)),text(x)))
        x=V[c]&~e.st.can(c)
        if x: bad.append('bits: %s=%02X/%02X, open %s'%(cellname(c),*e.st.bits(c),text(x)))
    for c,p in e.ones:
        x=V[c]&~B.set(p)
        if x: bad.append('row set: %s in %s, open %s'%(cellname(c),text(B.set(p)),text(x)))
    for name,P in (('table pair',B.pairs),('row pair',e.twos)):
        for c,d,q in P:
            if name=='row pair' and both(e.st,c,d): continue
            R=B.rel(q)
            for v,m in allowed(A,r,V,c,d).items():
                x=m&~(R>>(256*v)&FULL)
                if x: bad.append('%s %s %s: with %02X the second is in %s, open %s'%(name,cellname(c),cellname(d),v,text(R>>(256*v)&FULL),text(x)));break
    for q,most in e.caps:
        new=loads(B,q);best=('peaks',difference(V,{},new))
        for p,m in r.caps:
            k=m+difference(V,loads(A,p),new)
            if k<best[1]: best=('from limit %d'%m,k)
        how.append((most-best[1],q,best[1],most,best[0]))
        if best[1]>most: bad.append('sum %d (%s): %d by %s, the limit is %d'%(q,' '.join('%04X'%a for a in new),best[1],best[0],most))
    return bad,sorted(how)
def dearer(A,r,B,e):
    """highest (price of e in B - price of r in A)"""
    if A.d!=B.d: raise ValueError('the step of the price differs: %d and %d'%(A.d,B.d))
    return e.g-r.g+difference(value_sets(A,r),added(A.terms),added(B.terms))
if __name__=='__main__':
    A=Book(sys.argv[1]);B=Book(sys.argv[2]) if sys.argv[2]!=sys.argv[1] else A;top=min(A.bonds.items())[1][0];r=A.pacts[top][0];e=B.pacts[min(B.bonds.items())[1][0]][0]
    if sys.argv[3:4]==['exits']:
        import collections
        X=A.exits(top);n=collections.Counter();k=0
        for x in X:
            bad,how=crosses(A,x,B,e);k+=not bad;n.update({t.split(', open')[0].split(': with')[0] for t in bad})
        print('%d of %d exits cross; what the others lack:'%(k,len(X)));[print('  %3d'%c,t) for t,c in n.most_common(40)];sys.exit()
    bad,how=crosses(A,r,B,e)
    print('crosses' if not bad else 'FAILS at %d places'%len(bad),'| price difference',dearer(A,r,B,e),'| sums (room, sum, there, limit, how):',how[:6])
    for t in bad[:14]: print('  ',t)
