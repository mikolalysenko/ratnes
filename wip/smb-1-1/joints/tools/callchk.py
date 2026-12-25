"""callchk.py BOOK-frames.rltj CONTRACT ROW: why the checker refuses a call ("contract call or return stack"): the called contract's writes that the caller doesn't list, what its entry asks for and the row lacks, and for every exit of the called contract the nearest row to go on in.
A helper after typed_side::call_ok; proves nothing."""
import sys,collections
sys.path.insert(0,'$WORK/tools')
from fit import *
from join import Piece
import links,struct
def inner(B,i):
    """the rows inside contract i: (row, called contract + 1 or 0, split bytes)"""
    at=B.at;B.at=B.end
    for k in range(i):
        n=B.u(4)
        for _ in range(n): B.skip();B.at+=4;c=B.b[B.at];B.at+=1+2*c
    n=B.u(4);old=B.pacts[i][0].st.ram;out=[]
    for _ in range(n):
        r=B.row(old);old=r.st.ram;call=B.u(4);k=B.u(1);cuts=[B.u(2) for _ in range(k)];out.append((r,call,cuts))
    B.at=at;return out
def view(B,r,c):
    m=B.view(r.st,r.ones,c)
    return m&B.kind(c) if c<2048 and r.st.bits(c)[1]!=255 else m
def asks(B,e,r,known=None):
    """what row e asks for and the state r doesn't give (bits, sets, pairs, limits)"""
    bad=lacks(e.st,r.st)
    for c,p in e.ones:
        x=view(B,r,c)&~B.set(p)
        if x: bad.append('%s has to be in %s, also %s'%(cellname(c),text(B.set(p))[:60],text(x)[:60]))
    have={(c,d,q) for c,d,q in r.twos}|{(c,d,q) for c,d,q in B.pairs}
    for c,d,q in e.twos:
        if (c,d,q) in have or e.st.bits(c)[1]==255 and e.st.bits(d)[1]==255: continue
        x=B.open_pair(q,view(B,r,c),view(B,r,d))
        if x: bad.append('link %s %s no. %d: %02X %02X is open (the row has %s)'%(cellname(c),cellname(d),q,*x,[z for z in r.twos if z[:2]==(c,d)]))
    for q,most in e.caps:
        k=B.peak(q,r.st,r.ones);w=[m for s,m in r.caps if s==q]
        if k>most and not any(m<=most for m in w): bad.append('limit on sum %d: at most %d, the sets allow %d, the row has %s'%(q,most,k,w))
    return bad
if __name__=='__main__':
    P=Piece(0,'b',sys.argv[1]);B=P.B;i,j=int(sys.argv[2]),int(sys.argv[3]);R=inner(B,i);print('contract',i,'%04X'%B.pacts[i][0].st.pc,len(R),'rows:',' '.join('%d:%s%s'%(k,'%04X'%r.st.pc,'>%d'%(c-1) if c else '') for k,(r,c,_) in enumerate(R[:24])))
    r,call,cuts=R[j]
    if not call: sys.exit('row %d is no call'%j)
    q=call-1;e,w,_=B.pacts[q];W=set(struct.unpack('<%dH'%(len(w)//2),w));Wp=set(struct.unpack('<%dH'%(len(B.pacts[i][1])//2),B.pacts[i][1]))
    print('row',j,'at %04X'%r.st.pc,'calls contract',q,'at %04X'%e.st.pc,'| writes not listed by the caller:',' '.join('%03X'%c for c in sorted(W-Wp)) or 'none')
    b=asks(B,e,r);print('entry lacks',len(b));[print('   ',t) for t in b[:12]]
    n=0
    for k,x in enumerate(B.exits(q)):
        # after the return: bytes the called contract writes as the exit says, the others as the row knew them
        ram={c:v for c,v in r.st.ram.items() if c not in W};ram.update({c:v for c,v in x.st.ram.items()})
        st=links.State(ram,x.st.regs,x.st.pc,x.st.flags,x.st.shifts,x.st.dmc,x.st.tick)
        ones=[(c,p) for c,p in r.ones if c not in W and c<2048]+[(c,p) for c,p in x.ones]
        twos=[t for t in r.twos if t[0] not in W and t[1] not in W and t[0]<2048 and t[1]<2048]+list(x.twos)
        z=links.Row(st,r.g+x.g-e.g,ones,twos,[c for c in x.caps]+[c for c in r.caps if not any(a in W for a,_ in B.sums[c[0]])])
        cand=[('row',a,y) for a,(y,_,_) in enumerate(R) if y.st.pc==x.st.pc]+[('exit',a,y) for a,y in enumerate(B.exits(i)) if y.st.pc==x.st.pc]
        best=None
        for kind,a,y in cand:
            m=asks(B,y,z)
            if y.g>z.g: m.append('price: there %d, here %d'%(y.g,z.g))
            if best is None or len(m)<len(best[0]): best=(m,kind,a)
            if not m: break
        if best is None: print('exit',k,'at %04X'%x.st.pc,'no row with that address');n+=1
        elif best[0]:
            n+=1
            if n<=6: print('exit',k,'at %04X'%x.st.pc,'nearest',best[1],best[2],'lacks',len(best[0]));[print('     ',t) for t in best[0][:8]]
    print('exits without a row',n,'of',len(B.exits(q)))
