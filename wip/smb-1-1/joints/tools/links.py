"""links.py: the links of a chain, checked in seconds here, without a container. A copy of the rules of the checker (typed_law::lawful, typed_edge::enters, typed_sum::cap_in, typed_price::high/low, typed_pass::leaves,
cert::member_subsumes_state_raw), read from main 728e0611. It proves nothing and says nothing about the rows of the book; it says which demand of a link fails, and by how much. Reads only the head, the contracts and the bonds of the book. Private, never publish.
Use: from links import Book, Seg, link   or   python3 links.py BOOK.rltj SEGMENT.rlft [exits]"""
import struct,mmap,sys,collections
FULL=(1<<256)-1;_C={}
def cube(v,m):
    """the values that the known bits allow, as a set of 256 flags"""
    k=(v,m)
    if k not in _C: _C[k]=sum(1<<x for x in range(256) if x&m==v)
    return _C[k]
def vals(s): return [x for x in range(256) if s>>x&1]
def text(s):
    if s==FULL: return 'all'
    x=vals(s);out=[];i=0
    while i<len(x):
        j=i
        while j+1<len(x) and x[j+1]==x[j]+1: j+=1
        out.append('%02X'%x[i] if i==j else '%02X-%02X'%(x[i],x[j]));i=j+1
    return '{'+','.join(out[:14])+(',..' if len(out)>14 else '')+'}'
REG=('A','X','Y');FLAGS=('nmi_enabled','vblank','nmi_pending','nmi_inhibit','strobe')
class State:
    """known bits: ram {cell: (value, mask)}, regs a x y s p as (value, mask), pc, flags, shift registers, dmc, min_until_tick"""
    def __init__(s,ram,regs,pc,flags,shifts,dmc,tick): s.ram,s.regs,s.pc,s.flags,s.shifts,s.dmc,s.tick=ram,regs,pc,flags,shifts,dmc,tick
    def bits(s,c): return s.ram.get(c,(0,0)) if c<2048 else s.regs[min(c-2048,2)]
    def can(s,c): return cube(*s.bits(c))
def lacks(sup,sub):
    """what the state sup demands and sub doesn't have: a list of texts, empty if sup covers sub"""
    out=[]
    for n,a,b in zip(('A','X','Y','S','P'),sup.regs,sub.regs):
        if b[1]&a[1]!=a[1] or b[0]&a[1]!=a[0]: out.append('%s=%02X/%02X, has %02X/%02X'%(n,*a,*b))
    if sup.pc is not None and sup.pc!=sub.pc: out.append('pc=%04X, has %s'%(sup.pc,sub.pc))
    for n,a,b in zip(FLAGS+('dmc_active',),sup.flags+(sup.dmc,),sub.flags+(sub.dmc,)):
        if a!=2 and a!=b: out.append('%s=%d, has %d'%(n,a,b))
    for n,a,b in zip(('shift0','shift1'),sup.shifts,sub.shifts):
        if b[1]&a[1]!=a[1] or b[0]&a[1]!=a[0]: out.append('%s=%02X/%02X, has %02X/%02X'%(n,*a,*b))
    if sup.tick>sub.tick: out.append('min_until_tick %d, has %d'%(sup.tick,sub.tick))
    for c,(v,m) in sorted(sup.ram.items()):
        w,k=sub.ram.get(c,(0,0))
        if k&m!=m or w&m!=v: out.append('%04X=%02X/%02X, has %02X/%02X'%(c,v,m,w,k))
    return out
class Row:
    def __init__(s,st,g,ones,twos,caps): s.st,s.g,s.ones,s.twos,s.caps=st,g,ones,twos,caps
class Book:
    def __init__(s,path,contracts=True):
        f=open(path,'rb');s.b=b=mmap.mmap(f.fileno(),0,access=mmap.ACCESS_READ);s.at=4;assert b[:4]==b'RLTJ','not a book of the long form';u=s.u;s.fmt=u(4);assert s.fmt in(2,3),'a compact book (formats 5 to 7), this tool only knows the old form: $WORK/other/gen-fast/bw/oldform IN OUT'
        s.terms=[]
        for _ in range(u(2)): c=u(2);s.terms.append((c,struct.unpack_from('<256I',b,s.at)));s.at+=1024
        s.d=u(4);n=u(4);s.sets=[int.from_bytes(b[s.at+32*i:s.at+32*i+32],'little') for i in range(n)];s.at+=32*n
        n=u(4);s.rel0=s.at;s.nrel=n;s.at+=8192*n;s._r={};s.kinds=struct.unpack_from('<2048I',b,s.at);s.at+=8192
        n=u(2);s.pairs=[struct.unpack_from('<HHI',b,s.at+8*i) for i in range(n)];s.at+=8*n;s.weights=[];s.sums=[]
        if s.fmt==3:
            n=u(4);s.w0=s.at;s.nw=n;s.at+=1024*n;s._w={}
            for _ in range(u(4)): k=u(2);s.sums.append([struct.unpack_from('<HI',b,s.at+6*i) for i in range(k)]);s.at+=6*k
        s.sides=u(2);assert s.sides==1,'several books in one file: not written';s.at+=256+(len(s.pairs)+7)//8
        s.pacts=[];s.npacts=u(4);old={}
        if not contracts: return
        for _ in range(s.npacts):
            e=s.row(old);old=e.st.ram;n=u(2);w=b[s.at:s.at+2*n];s.at+=2*n;n=u(2);s.at+=6*n;s.pacts.append((e,w,s.at));n=u(2)
            for _ in range(n): s.skip()
        s.bonds={}
        for _ in range(u(4)): m=u(4);r=u(4);n=u(2);s.bonds[m]=(r,struct.unpack_from('<%dI'%n,b,s.at));s.at+=4*n
    def u(s,n): v=int.from_bytes(s.b[s.at:s.at+n],'little');s.at+=n;return v
    def skip(s):
        b=s.b;a=s.at+27;n=b[a]|b[a+1]<<8;a+=2+4*n+4;n=b[a]|b[a+1]<<8;a+=2+6*n;n=b[a]|b[a+1]<<8;a+=2+8*n
        if s.fmt==3: n=b[a]|b[a+1]<<8;a+=2+8*n
        s.at=a
    def row(s,old):
        b=s.b;h=b[s.at:s.at+27];s.at+=27;q=lambda i:(h[i],h[i+1]);n=s.u(2);ram=dict(old)
        for i in range(n):
            c,v,m=struct.unpack_from('<HBB',b,s.at+4*i)
            if m: ram[c]=(v,m)
            else: ram.pop(c,None)
        s.at+=4*n;g=s.u(4);n=s.u(2);ones=[struct.unpack_from('<HI',b,s.at+6*i) for i in range(n)];s.at+=6*n;n=s.u(2);twos=[struct.unpack_from('<HHI',b,s.at+8*i) for i in range(n)];s.at+=8*n;caps=[]
        if s.fmt==3: n=s.u(2);caps=[struct.unpack_from('<II',b,s.at+8*i) for i in range(n)];s.at+=8*n
        return Row(State(ram,(q(0),q(2),q(4),q(6),q(8)),(h[10]|h[11]<<8) if h[12]==1 else None,tuple(h[13:18]),(q(18),q(20)),h[22],struct.unpack('<I',h[23:27])[0]),g,ones,twos,caps)
    def exits(s,i):
        e,_,s.at=s.pacts[i];return [s.row(e.st.ram) for _ in range(s.u(2))]
    def set(s,p): return s.sets[p] if p<len(s.sets) else 0
    def kind(s,c): return s.set(s.kinds[c]) if c<2048 else FULL
    def rel(s,r):
        if r not in s._r: s._r[r]=int.from_bytes(s.b[s.rel0+8192*r:s.rel0+8192*r+8192],'little') if r<s.nrel else 0
        return s._r[r]
    def table(s,f):
        if f not in s._w: s._w[f]=struct.unpack_from('<256I',s.b,s.w0+1024*f) if f<s.nw else (0,)*256
        return s._w[f]
    def view(s,st,ones,c):      # the values that the known bits and the listed sets allow
        v=st.can(c)
        for x,p in ones:
            if x==c: v&=s.set(p)
        return v
    def open_pair(s,f,x,y):     # a pair of values that the relation doesn't have, or None
        r=s.rel(f)
        for v in vals(x):
            bad=y&~(r>>(256*v)&FULL)
            if bad: return v,vals(bad)[0]
    def peak(s,q,st,ones): return sum(max((s.table(f)[v] for v in vals(s.view(st,ones,a))),default=0) for a,f in s.sums[q])
    def high(s,st,ones): return sum(max((f[v] for v in vals(s.view(st,ones,c))),default=0) for c,f in s.terms)
    def low(s,st,ones): return sum(min((f[v] for v in vals(s.view(st,ones,c))),default=2**32-1) for c,f in s.terms)
class Member(dict):
    """a member of a segment; its state is decoded when somebody asks for it"""
    def __missing__(s,k):
        if k!='st': raise KeyError(k)
        s['st']=s['make']();return s['st']
class Members:
    """the members of a segment one at a time (after another lane's lean.py): the way back has 15 million facts, too many to decode them all"""
    def __init__(s,b): h=struct.unpack_from('<4sHHIIIIIIIIII16s',b,0);s.b,s.at,s.n,s.kept=b,64+4*h[7],h[8],{};s.r0=s.at+56*s.n
    def __len__(s): return s.n
    def __iter__(s): return (s.row(i) for i in range(s.n))
    def __getitem__(s,i):
        if isinstance(i,slice): return [s[k] for k in range(*i.indices(s.n))]
        i=i+s.n if i<0 else i
        if not 0<=i<s.n: raise IndexError(i)
        if i not in s.kept: s.kept[i]=s.row(i)
        return s.kept[i]
    def row(s,i):
        q=struct.unpack_from('<IBBHHBB14B6BIIHHIII',s.b,s.at+56*i)
        def make():
            t=q[7:21];p=lambda j:(t[j],t[j+1]);ram={}
            for k in range(q[29]): c,v,m=struct.unpack_from('<HBB',s.b,s.r0+4*(q[28]+k));ram[c]=(v,m)
            return State(ram,(p(0),p(2),p(4),p(6),p(8)),q[3] if q[2] else None,q[21:26],(p(10),p(12)),q[26],q[27])
        return Member(h=q[0],kind=q[1],started=q[6],stop=q[4],make=make)
class Seg:
    def __init__(s,path):
        b=open(path,'rb').read();h=struct.unpack_from('<4sHHIIIIIIIIII16s',b,0);assert h[0]==b'RLFT' and h[1]==3;s.flags=h[2];s.goals=[struct.unpack_from('<HBB',b,64+4*i) for i in range(h[7])];s.rows=Members(b)
def cellname(c): return '%04X'%c if c<2048 else REG[min(c-2048,2)]
def entrance(B,a,e):
    """everything that a member with the known bits a has to give for the entry row e: (list of failures, counts)"""
    bad=[];n=collections.Counter()
    for c in range(2048):
        n['table sets']+=B.kind(c)!=FULL;x=a.can(c)&~B.kind(c)
        if x: bad.append('table: %04X has to be in %s, the entrance allows %s'%(c,text(B.kind(c)),text(x)))
    for c,d,r in B.pairs:
        n['table pairs']+=1;x=B.open_pair(r,a.can(c),a.can(d))
        if x: bad.append('table pair %s %s: %02X %02X is open'%(cellname(c),cellname(d),*x))
    n['bits']=sum(bin(m).count('1')==8 for v,m in e.st.ram.values());bad+=['entry row: '+t for t in lacks(e.st,a)]
    for c,p in e.ones:
        n['row sets']+=1;x=a.can(c)&~B.set(p)
        if x: bad.append('entry row: %s in %s, the entrance allows %s'%(cellname(c),text(B.set(p)),text(x)))
    for c,d,r in e.twos:
        n['row pairs']+=1
        if e.st.bits(c)[1]==255 and e.st.bits(d)[1]==255: continue
        x=B.open_pair(r,a.can(c),a.can(d))
        if x: bad.append('entry row: pair %s %s: %02X %02X is open'%(cellname(c),cellname(d),*x))
    room=[]
    for q,most in e.caps:
        n['row sums']+=1;k=B.peak(q,a,e.ones);room.append((most-k,q,k,most))
        if k>most: bad.append('entry row: sum %d is up to %d, the limit is %d'%(q,k,most))
    return bad,n,sorted(room)
def link(B,S,out=print,each=False):
    ok=True
    for m,(root,dests) in sorted(B.bonds.items()):
        r=S.rows[m];a=r['st'];e=B.pacts[root][0];bad,n,room=entrance(B,a,e);ok&=not bad and r['started']==1;top=B.high(a,e.ones)
        out('entrance: member %d (claim %d, %d bytes known) -> contract %d: %s; demands: %s; price %d + g %d'%(m,r['h'],sum(k==255 for v,k in a.ram.values()),root,'FAILS' if bad else 'fits',', '.join('%d %s'%(v,k) for k,v in n.items()),top,e.g))
        for t in bad[:40]: out('   '+t)
        if room: out('   tightest sums (room, sum, there, limit): '+' '.join('%d:%d:%d/%d'%z for z in room[:4]))
        G=collections.defaultdict(list)
        for i,(x,j) in enumerate(zip(B.exits(root),dests)):
            t=S.rows[j] if j<len(S.rows) else None;miss=['no such row'] if t is None else lacks(t['st'],x.st)
            if t is not None and t['started']!=1: miss.append('row %d is not started'%j)
            bot=B.low(x.st,x.ones);most=(B.d*(t['h'] if t else 0)+B.d+x.g+bot-e.g-top-1)//B.d;left=B.d*(t['h'] if t else 0)+B.d+x.g+bot-e.g-top-B.d*r['h'];G[(j,x.st.pc,tuple(miss),most,left,x.g)].append(i)
        for (j,pc,miss,most,left,g),k in sorted(G.items(),key=lambda z:(z[0][3],z[0][4])):
            good=not miss and left>0;ok&=good
            if each or not good or most==min(z[3] for z in G): out('   %d exit(s) at %s -> row %d (claim %d): %s, allows at most %d (%s %d units at %d), g %d; first exit %d'%(len(k),'%04X'%pc if pc else '?',j,S.rows[j]['h'] if j<len(S.rows) else -1,'fits' if good else 'FAILS',most,'spare' if left>0 else 'short of',abs(left),r['h'],g,k[0]))
            for t in miss[:16]: out('      misses '+t)
    return ok
if __name__=='__main__':
    B=Book(sys.argv[1]);S=Seg(sys.argv[2]);print('book: format',B.fmt,'d',B.d,'price',' '.join('%03X'%c for c,_ in B.terms),'| sets',len(B.sets),'pairs',len(B.pairs),'sums',len(B.sums),'contracts',B.npacts,'| bonds',{m:(r,len(x)) for m,(r,x) in B.bonds.items()})
    print('LINK',"fits" if link(B,S,each='exits' in sys.argv) else 'FAILS')
