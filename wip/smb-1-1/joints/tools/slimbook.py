"""slimbook.py: Slim(PATH), a compact book (formats 5 to 7) with the same members as links.Book, so that the tools for the old form work without unpacking the file. Reads the head, the contracts and the bonds; the
listings only on request (rows(i)). Layout: docs/semantics-lift.md, "Compact files". Proves nothing. Private, never publish.
Use: from slimbook import opened   (opened(PATH) gives a Slim or a gatefile.Raw)   or   python3 slimbook.py COMPACT.rltj OLD.rltj (compares the two readings)"""
import struct,mmap,sys
sys.path.insert(0,'$WORK/tools')
from links import Book,Row,State
START=bytes(13)+bytes([2,2,2,2,2,0,0,0,0,2])+bytes(4)
class Slim(Book):
    def __init__(s,path,contracts=True):
        f=open(path,'rb');s.b=b=mmap.mmap(f.fileno(),0,access=mmap.ACCESS_READ);s.at=4;assert b[:4]==b'RLTJ';u=s.u;k=u(4);assert k in(6,7),'format %d is not a compact book with a list of prices'%k;s.fmt=k-4;s.terms=[]
        for _ in range(u(2)): c=u(2);s.terms.append((c,struct.unpack_from('<256I',b,s.at)));s.at+=1024
        s.d=u(4);n=u(4);s.sets=[int.from_bytes(b[s.at+32*i:s.at+32*i+32],'little') for i in range(n)];s.at+=32*n
        n=u(4);s.rel0=s.at;s.nrel=n;s.at+=8192*n;s._r={};s.kinds=struct.unpack_from('<2048I',b,s.at);s.at+=8192
        n=u(2);s.pairs=[struct.unpack_from('<HHI',b,s.at+8*i) for i in range(n)];s.at+=8*n;s.weights=[];s.sums=[]
        if s.fmt==3:
            n=u(4);s.w0=s.at;s.nw=n;s.at+=1024*n;s._w={}
            for _ in range(u(4)): k=u(2);s.sums.append([struct.unpack_from('<HI',b,s.at+6*i) for i in range(k)]);s.at+=6*k
        s.sides=u(2);assert s.sides==1,'several books in one file: not written';s.at+=256+(len(s.pairs)+7)//8
        s.pacts=[];s.outs=[];s.npacts=u(4);old=s.start()
        for _ in range(s.npacts):
            e=old=s.slim(old);w=[];at=0
            for _ in range(s.v()): at+=s.v();n=s.v();w+=range(at,at+n);at+=n
            s.puts=s.change([],1);last=e;x=[]
            for _ in range(s.v()): last=s.slim(last);x.append(last)
            s.pacts.append((e,w,None));s.outs.append(x)
        s.bonds={}
        for _ in range(u(4)): m=u(4);r=u(4);n=u(2);s.bonds[m]=(r,struct.unpack_from('<%dI'%n,b,s.at));s.at+=4*n
        s.end=s.at
    def start(s): r=Row(None,0,[],[],[]);r.head=START;r.ram={};return r
    def v(s):
        b=s.b;x=b[s.at]
        if x<192: s.at+=1;return x
        if x<255: s.at+=2;return 192+(x-192)*256+b[s.at-1]
        s.at+=5;return struct.unpack_from('<I',b,s.at-4)[0]
    def change(s,old,keys):
        out=[];i=0
        for _ in range(s.v()):
            v=s.v();out+=old[i:i+v//4];i+=v//4;v%=4
            if v==0: out.append(old[i][:-1]+(s.v(),));i+=1
            elif v==1: i+=1
            else: out.append(tuple(s.v() for _ in range(keys+1)))
        return out+old[i:]
    def slim(s,was):
        b=s.b;head=b[s.at];s.at+=1;h=was.head;g=was.g;ram=was.ram
        if head&1:
            regs=b[s.at];s.at+=1;h=bytearray(h)
            for k in range(6):
                if regs>>k&1: h[2*k:2*k+2]=b[s.at:s.at+2];s.at+=2
            if regs&64: h[12:23]=b[s.at:s.at+11];s.at+=11
            if regs&128: h[23:27]=struct.pack('<I',(struct.unpack('<I',bytes(h[23:27]))[0]-s.v())%2**32)
            h=bytes(h)
        if head&2:
            ram=dict(ram)
            for _ in range(s.v()):
                c,v,m=struct.unpack_from('<HBB',b,s.at);s.at+=4
                if m: ram[c]=(v,m)
                else: ram.pop(c,None)
        if head&4: g+=s.v()
        if head&8: g-=s.v()
        ones=s.change(was.ones,1) if head&16 else was.ones;twos=s.change(was.twos,2) if head&32 else was.twos;caps=s.change(was.caps,1) if head&64 else was.caps
        q=lambda i:(h[i],h[i+1]);r=Row(State(ram,(q(0),q(2),q(4),q(6),q(8)),(h[10]|h[11]<<8) if h[12]==1 else None,tuple(h[13:18]),(q(18),q(20)),h[22],struct.unpack('<I',h[23:27])[0]),g,ones,twos,caps);r.head=h;r.ram=ram
        r.tail=struct.pack('<IH',g,len(ones))+b''.join(struct.pack('<HI',*z) for z in ones)+struct.pack('<H',len(twos))+b''.join(struct.pack('<HHI',*z) for z in twos)
        if s.fmt==3: r.tail+=struct.pack('<H',len(caps))+b''.join(struct.pack('<II',*z) for z in caps)
        return r
    def exits(s,i): return s.outs[i]
    def rows(s,want):
        """the rows of contract number want: (row, call, cells to split); hops over the listings before it"""
        at=s.end
        for i in range(want): at+=8+struct.unpack_from('<I',s.b,at+4)[0]
        n=struct.unpack_from('<I',s.b,at)[0];s.at=at+8;last=s.pacts[want][0]
        for _ in range(n): last=s.slim(last);call=s.v();yield last,call,[s.v() for _ in range(s.v())]
def opened(path):
    k=struct.unpack('<I',open(path,'rb').read(8)[4:])[0]
    if k>4: return Slim(path)
    from gatefile import Raw
    return Raw(path)
if __name__=='__main__':
    import time
    t=time.time();A=Slim(sys.argv[1]);print('compact: %d contracts, %d bonds, %.1f s'%(len(A.pacts),len(A.bonds),time.time()-t));B=opened(sys.argv[2]);bad=0
    same=lambda x,y:(x.head,x.st.ram,x.tail)==(y.head,y.st.ram,y.tail)
    assert (A.fmt,A.terms,A.d,A.sets,A.nrel,A.kinds,A.pairs,A.sums,A.bonds,len(A.pacts))==(B.fmt,B.terms,B.d,B.sets,B.nrel,B.kinds,B.pairs,B.sums,B.bonds,len(B.pacts)),'the heads differ'
    for i in range(len(A.pacts)):
        x,y=A.exits(i),B.exits(i);bad+=not(same(A.pacts[i][0],B.pacts[i][0]) and len(x)==len(y) and all(map(same,x,y)))
    print('contracts that differ:',bad,'of',len(A.pacts))
