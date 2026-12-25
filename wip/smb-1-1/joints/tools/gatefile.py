"""gatefile.py: makes the file of the gates for a chain of books, and the books' bonds to go with it. Proves nothing: the checker decides. Private, never publish.
Books in the old form only (gen-fast/bw/oldform IN OUT converts). Layout of the file: crates/lift/src/ring_gate.rt, read() ("RLTG", format 1).
Use: python3 gatefile.py OUT SEGMENT.rlft BOOK.rltj [frames=N] [claim=N] [check]
  A book that the writer has cut into frames (word "frames"): gate 0 has the book's own table and prices, and one row for each head, which is the entry of its contract.
  A bond of an ordinary member m gets one more row (the entry of its contract) and an entrance m -> row, because in a file of --gate-joint every contract starts at a row.
  Each contract has its own scale for g, so a row of a gate gets its g in one scale for all: the exit x of a contract with entry e, served for row r, may lead to row t if
  g(t) <= g(r) + x.g - e.g. The greatest such g are the shortest ways from the rows where members enter; a circle that gains is reported, because no g exist then.
  claim: the least with which the members fit (d*h + g + highest price + 1). check: compares every exit with its target by the rule (gates.py), which takes a while.
Writes OUT.rlg and OUT.rltj; the call is: liftcheck IMAGE SEGMENT.rlft --gates 0 OUT.rlg --gate-joint OUT.rltj"""
import struct,sys,collections
sys.path.insert(0,'$WORK/tools')
from links import *
GATE=1<<31
def name(q,i): return GATE+65536*q+i
class Raw(Book):
    """a book whose rows keep the bytes they had in the file, but for the list of changes"""
    def __init__(s,path): Book.__init__(s,path);s.end=s.at      # the bonds end here; the rows of the contracts come after them
    def row(s,old):
        b=s.b;h=bytes(b[s.at:s.at+27]);n=b[s.at+27]|b[s.at+28]<<8;t=s.at+29+4*n;r=Book.row(s,old);r.head=h;r.tail=bytes(b[t:s.at]);return r
def packed(r,old):
    """a row, told by its changes from the bytes old"""
    new=r.st.ram;ch=[(c,)+new.get(c,(0,0)) for c in sorted(set(old)|set(new)) if old.get(c,(0,0))!=new.get(c,(0,0))]
    return r.head+struct.pack('<H',len(ch))+b''.join(struct.pack('<HBB',*z) for z in ch)+r.tail
def table_bytes(B):
    """sets, relations, kinds, pairs, weights and sums, as they stand in the file"""
    if B.fmt!=3: raise ValueError('the book has format %d; a gate has the layout of format 3'%B.fmt)
    a=4+4+2+1026*len(B.terms)+4;at=a;u=lambda n:int.from_bytes(B.b[at:at+n],'little')
    at+=4+32*u(4);at+=4+8192*u(4);at+=8192;at+=2+8*u(2);at+=4+1024*u(4);k=u(4);at+=4
    for _ in range(k): at+=2+6*u(2)
    return bytes(B.b[a:at])
def settle(B,rows,bonds,enters):
    """g for each row in one scale: the shortest ways from the rows where members enter, moved up until none is below 0. (list, or a circle that gains)"""
    ways=[(m-GATE,t-GATE,x.g-B.pacts[root][0].g) for m,root,to in bonds for x,t in zip(B.exits(root),to) if t>=GATE];G=[None]*len(rows);by=[None]*len(rows)
    for _,k in enters: G[k-GATE]=0
    for turn in range(len(rows)+1):
        last=None
        for a,t,w in ways:
            if G[a] is not None and (G[t] is None or G[a]+w<G[t]): G[t]=G[a]+w;by[t]=a;last=t
        if last is None: break
    else:
        for _ in rows: last=by[last]
        ring=[last]
        while by[ring[-1]]!=last: ring.append(by[ring[-1]])
        return None,ring[::-1]
    if None in G: print('rows that no way leads to:',[i for i,g in enumerate(G) if g is None]);G=[0 if g is None else g for g in G]
    low=min(G);return [g-low for g in G],None
def with_g(r,g):
    n=Row(r.st,g,r.ones,r.twos,r.caps);n.head=r.head;n.tail=struct.pack('<I',g)+r.tail[4:];return n
def gate_bytes(B,claim,rows):
    out=[struct.pack('<H',len(B.terms))]+[struct.pack('<H256I',c,*f) for c,f in B.terms]+[struct.pack('<IQ',B.d,claim),table_bytes(B),struct.pack('<I',len(rows))];old={}
    for r in rows: out.append(packed(r,old));old=r.st.ram
    return b''.join(out)
def gates_bytes(gates,enters): return struct.pack('<4sII',b'RLTG',1,len(gates))+b''.join(gates)+struct.pack('<I',len(enters))+b''.join(struct.pack('<II',*e) for e in enters)
def bond_bytes(bonds): return struct.pack('<I',len(bonds))+b''.join(struct.pack('<IIH%dI'%len(to),m,r,len(to),*to) for m,r,to in bonds)
def with_bonds(B,bonds):
    """the bytes of the book with other bonds"""
    old=bond_bytes([(m,r,to) for m,(r,to) in B.bonds.items()]);a=B.end-len(old);assert bytes(B.b[a:B.end])==old;return bytes(B.b[:a])+bond_bytes(bonds)+bytes(B.b[B.end:])
def cut(B):
    """(rows of gate 0, bonds with ordinary members renamed, entrances)"""
    n=sum(m>=GATE for m in B.bonds);rows=[None]*n;bonds=[];enters=[]
    for m,(root,to) in B.bonds.items():
        if m>=GATE:
            if m>=name(0,n) or rows[m-GATE] is not None: raise ValueError('heads are not numbered 0, 1, 2, ...')
            rows[m-GATE]=B.pacts[root][0]
        else: rows.append(B.pacts[root][0]);enters.append((m,name(0,len(rows)-1)));m=enters[-1][1]
        bonds.append((m,root,to))
    return rows,bonds,enters
def claims(B,S,rows,bonds,enters):
    """(least claim that the entering members need, highest that the exits to members leave)"""
    need=max(B.d*S.rows[m]['h']+rows[k-GATE].g+B.high(S.rows[m]['st'],rows[k-GATE].ones)+1 for m,k in enters);most=None
    for m,root,to in bonds:
        for x,t in zip(B.exits(root),to):
            if t<GATE: v=B.d*S.rows[t]['h']+B.d+x.g+B.low(x.st,x.ones)+rows[m-GATE].g-B.pacts[root][0].g;most=v if most is None else min(most,v)
    return need,most
if __name__=='__main__':
    out,seg,book=sys.argv[1:4];opt=dict(z.split('=') for z in sys.argv[4:] if '=' in z);B=Raw(book);S=Seg(seg);rows,bonds,enters=cut(B);G,ring=settle(B,rows,bonds,enters)
    if ring: sys.exit('no prices: the circle of rows %s gains'%ring)
    rows=[with_g(r,g) for r,g in zip(rows,G)];need,most=claims(B,S,rows,bonds,enters);claim=int(opt.get('claim',need))
    print('gate 0: %d rows, table with %d sets, %d relations, %d pairs, %d sums; d %d'%(len(rows),len(B.sets),B.nrel,len(B.pairs),len(B.sums),B.d))
    print('entrances',[(m,hex(k)) for m,k in enters],'| claim: members need %d, exits to members leave %s; taken %d; one frame more needs %d; the books allow %d frames more'%(need,most,claim,need+B.d,(most-need)//B.d))
    g=gates_bytes([gate_bytes(B,claim,rows)],enters);open(out+'.rlg','wb').write(g);k=with_bonds(B,bonds);open(out+'.rltj','wb').write(k);print('written: %s.rlg %d bytes, %s.rltj %d bytes'%(out,len(g),out,len(k)))
    if 'check' in sys.argv:
        from gates import crosses
        n=collections.Counter();lack=collections.Counter()
        for m,root,to in bonds:
            for i,(x,t) in enumerate(zip(B.exits(root),to)):
                if t<GATE: n['to members']+=1;continue
                bad,how=crosses(B,x,B,rows[t-GATE]);n['cross' if not bad else 'FAIL']+=1
                if rows[t-GATE].g-x.g>rows[m-GATE].g-B.pacts[root][0].g: n['price FAILS']+=1
                for z in bad: lack[z.split(', open')[0].split(': with')[0]]+=1
        print('exits:',dict(n));[print('  %4d'%c,t) for t,c in lack.most_common(20)]
