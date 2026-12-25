"""join.py CHAIN.json look | build | table: the 1-1 chain as ONE call of the checker: prefix, one segment table, one gate for each book. Private, never publish; proves nothing, the checker decides.
CHAIN.json: out (folder on the network share), image, before/after (arguments of the prefix), parts and plain (segs.py), books [{name, path}] in any form (cut into frames or in one piece; compact or old; format 2 or 3; d = 1 becomes d = 24 if no step is counted in it),
 enter [[end of the segment, book]], bridge [{from, when, to, gain}], plain_ends [{from, when}], h_cap.
How exits find their way: an exit that the book itself sent to one of its rows stays; one to a member of the hand-over book H stays; every other exit goes to the best row, in any book, that takes it by the checker's rule (gates.crosses).
 If none does: the first plain_ends rule that fits (promise 0 behind it), then the first bridge rule, else it is reported. when: {cell: "00,03-05"}: the exit may only allow these values.
bridge = STAND-IN for a border that isn't closed: a contract that NOBODY has proved, from `anything at 8057` to the start row of the next book, without counting a step (gain: steps on top). The checker refuses it; the program BORDERS-ONLY, which doesn't check contracts, lets it pass. No bridge may be left in a real chain.
Numbers: U(row) = claim - g: a state of the row is safe for h steps if 24 h + price < U. All U and all promises of the ends are the greatest that every exit and every entrance allows, in one computation over all books, members and loops (a lost life leads back to the start).
look: table of the pieces, what goes where, what doesn't fit, the number. build: the files and cases.json for chk.py."""
import json,struct,copy,sys
from fit import *
from segs import Segs
import hand as HAND
from chainfile import table_bytes
from gatefile import GATE,name,packed,gates_bytes
D=24;BIG=1<<60;P32=HAND.P32;P16=HAND.P16
def values(t): return sum(1<<v for z in t.split(',') for a,b in [(z.split('-')*2)[:2]] for v in range(int(a,16),int(b,16)+1))
class Piece:
    def __init__(s,k,nm,path):
        s.k,s.name,s.path,s.B=k,nm,path,opened(os.path.expanduser(path));B=s.B;s.bridge=False
        if B.d!=D: assert B.d==1 and not B.terms and all(p[0].g==0 for p in B.pacts) and all(x.g==0 for r,_ in B.bonds.values() for x in B.exits(r)),nm+': steps are counted, but not with 24';s.patched=True
        else: s.patched=False
        n=sum(m>=GATE for m in B.bonds);s.rows=[None]*n;s.bonds=[]
        for m,(r,to) in B.bonds.items():
            if m>=GATE: i=m-GATE;s.rows[i]=B.pacts[r][0]
            else: i=len(s.rows);s.rows.append(B.pacts[r][0])
            s.bonds.append((i,r,B.exits(r),to))
        s.terms=added(B.terms);s.at=collections.defaultdict(list)
        for i,r in enumerate(s.rows):
            q={}
            for c,p in r.ones: q[c]=q.get(c,FULL)&B.set(p)
            for c in r.st.ram: q[c]=q.get(c,FULL)&r.st.can(c)
            for c in range(2048):
                if B.kind(c)!=FULL: q[c]=q.get(c,FULL)&B.kind(c)
            s.at[r.st.pc].append((i,r,sorted(((c,m) for c,m in q.items() if m!=FULL),key=lambda t:bin(t[1]).count('1'))))
    def table(s):
        if s.B.fmt==3: return table_bytes(s.B)
        B=s.B;a=4+4+2+1026*len(B.terms)+4;b=a+4+32*len(B.sets)+4+8192*B.nrel+8192+2+8*len(B.pairs);return bytes(B.b[a:b])+P32(0)+P32(0)
    def low(s,x): return s.B.low(x.st,x.ones)
class Bridge(Piece):
    """a book without proof: one contract per rule, `anything at 8057` -> start row of the next book"""
    def __init__(s,k,T,rules,X):
        B=T.B;C=copy.copy(B);sets=[B.set(i) for i in range(len(B.sets))];full=len(sets);C.sets=sets+[FULL];C.kinds=[full]*2048;C.pairs=[];C.terms=[(c,f) for c,f in B.terms if c in (0x7F8,0x7F9,0x7FA)];keep={c for c,_ in C.terms};kinds=[(c,B.kinds[c]) for c in range(2048) if B.kind(c)!=FULL];held=[(c,q) for c,q in kinds if c in keep]      # the clock passes through a bridge as it is, with its price, so that the count behind it stays right
        inside=[c for c in range(2048) if c not in keep];pacts=[];lists=[];old={};bonds=[];s.exit=[]
        h=lambda ones,twos,caps,g:P32(g)+P16(len(ones))+b''.join(struct.pack('<HI',*z) for z in ones)+P16(len(twos))+b''.join(struct.pack('<HHI',*z) for z in twos)+P16(len(caps))+b''.join(struct.pack('<II',*z) for z in caps)
        for n,(j,gain) in enumerate(rules):
            r=T.rows[j];e=HAND.state(0x8057,255,(1,2,2,0,2))+P16(0);ram=sorted(r.st.ram.items());ones=kinds+list(r.ones);twos=list(B.pairs)+list(r.twos)
            x=r.head+P16(len(ram))+b''.join(struct.pack('<HBB',c,v,m) for c,(v,m) in ram)+h(ones,twos,r.caps,D*gain)
            pacts.append(e+h(held,[],[],0)+P16(len(inside))+P16(*inside)+P16(0)+P16(1)+x);lists.append(P32(1)+e+h(held,[],[],0)+P32(0)+bytes([0]));bonds.append(P32((1<<31)+n,n)+P16(1)+P32(0))
        head=b'RLTJ'+P32(3)+P16(len(C.terms))+b''.join(struct.pack('<H256I',c,*f) for c,f in C.terms)+P32(D)+P32(len(C.sets))+b''.join(z.to_bytes(32,'little') for z in C.sets)+P32(B.nrel)+b''.join(B.rel(i).to_bytes(8192,'little') for i in range(B.nrel))+P32(*C.kinds)+P16(0)
        if B.fmt==3: q=T.table();a=4+32*len(B.sets)+4+8192*B.nrel+8192+2+8*len(B.pairs);head+=q[a:]
        else: head+=P32(0)+P32(0)
        p=X+'bridge-%s.rltj'%T.name;open(p,'wb').write(head+P16(1)+b'\xff'*256+P32(len(pacts))+b''.join(pacts)+P32(len(bonds))+b''.join(bonds)+b''.join(lists));Piece.__init__(s,k,'bridge-'+T.name,p);s.bridge=True;s.rules=rules;s.to=T
class Join:
    def __init__(s,P):
        s.P=P;s.X=os.path.expanduser(P['out'])+'/x/';os.makedirs(s.X,exist_ok=True);s.G=Segs(P['parts']);P['enter']=[[z,b] for e,b in P['enter'] for z in (['%s:%d'%(e[:-2],m-s.G.first[e[:-2]][0]) for m in s.G.ends if s.G.first[e[:-2]][0]<m<=s.G.first[e[:-2]][0]+s.G.first[e[:-2]][1]] if e.endswith('.*') else [e])];s.plain=s.G.plain(P['plain']);s.G.back();s.pieces=[Piece(k,b['name'],b['path']) if 'path' in b else None for k,b in enumerate(P['books'])]      # the entry without a path is the place of the hand-over book
        s.hand();s.by={p.name:p for p in s.pieces};s.search();s.solve()
    def hand(s):
        """H for the segment of this chain"""
        t=s.X+'names.rlft';s.G.write(t,{e:s.G.old[e] for e in s.G.ends});S=Seg(t);s.S=S
        if None not in s.pieces: os.remove(t);return      # a chain without the hand-over book
        T=CH.targets(t);nm=[('life %02X %02X %02X'%k,s.G.num('way:%d'%(19+i))) for i,k in enumerate(HAND.ENT)]+[('over %02X %02X %02X'%k,s.G.num('way:%d'%(27+i))) for i,k in enumerate(HAND.ENT)]+[(n,s.G.num(n+':1')) for n in s.G.first if n[:2] in ('s3','u3')]
        os.remove(t);s.S=S;b,rows=HAND.book(S,HAND.made(S,T,nm));open(s.X+'hand.rltj','wb').write(b);k=s.pieces.index(None);H=Piece(k,'hand',s.X+'hand.rltj');H.names=[n for n,_ in rows];s.pieces[k]=H
    def rows_for(s,A,x,V):
        out=[]
        if stray(A.B,x): return out
        for G in s.pieces:
            for i,r,q in G.at.get(x.st.pc,()):
                if any(f!=2 and f!=y for f,y in zip(r.st.flags,x.st.flags)) or any(V[c]&~m for c,m in q) or crosses(A.B,x,G.B,r)[0]: continue
                out.append((G.k,i,difference(V,A.terms,G.terms)))
        return out
    def search(s):
        """for every exit the places where it can go"""
        s.ways={};s.open=[];s.used=collections.Counter();want={}
        for A in list(s.pieces):
            for i,r,X,to in A.bonds:
                e=A.B.pacts[r][0]
                for j,(x,t) in enumerate(zip(X,to)):
                    k=(A.k,i,j)
                    if A.name=='hand': s.ways[k]=[('m',t,x.g-e.g+A.low(x))];continue
                    if t>=GATE: s.ways[k]=[('r',(A.k,t-GATE),x.g-e.g)];continue
                    V=value_sets(A.B,x);w=[('r',(b,n),x.g-e.g-d) for b,n,d in s.rows_for(A,x,V)]
                    if w: s.ways[k]=w;s.used[A.name,'row of '+s.pieces[w[0][1][0]].name]+=1;continue
                    fits=lambda q:A.name in q['from'].split() and all(not V[int(c,16)]&~values(z) for c,z in q.get('when',{}).items())
                    q=next((q for q in s.P.get('plain_ends',[]) if fits(q)),None)
                    if q: s.ways[k]=[('m',s.plain,x.g-e.g+A.low(x))];s.used[A.name,'plain end']+=1;continue
                    q=next((q for q in s.P.get('bridge',[]) if fits(q)),None)
                    if q: want.setdefault(q['to'],[]).append((k,x,e,V,A,q.get('gain',0)));s.used[A.name,'BRIDGE to '+q['to']]+=1;continue
                    s.open.append((A.name,i,j,x,V));s.used[A.name,'NOWHERE']+=1
        s.enter=[]
        for e,b in s.P['enter']:
            for m,t in ((s.G.num(e),e),(s.G.ends[s.G.num(e)],e+' (pending)')):
                fit=[];near=[]
                for B in [s.by[z] for z in b.split()]:
                    for i,r in enumerate(B.rows): bad=entrance(B.B,s.S.rows[m]['st'],r)[0];near.append((len(bad),B.name,bad[:3]));fit+=[] if bad else [(B.k,i,B.B.high(s.S.rows[m]['st'],r.ones))]
                if fit: s.enter.append((m,)+fit[0]);s.used['entrance '+t,'row of '+s.pieces[fit[0][0]].name]+=1
                else: n=min(near);want.setdefault(n[1],[]).append((('enter',m),None,None,None,None,0));s.used['entrance '+t,'BRIDGE to %s, lacks %s'%(n[1],'; '.join(n[2]))]+=1
        for T in list(s.pieces):
            mine=[t for t in want if t.split(':')[0]==T.name]
            if not mine: continue
            row=lambda t:0 if ':' not in t else T.names.index(t.split(':')[1]) if hasattr(T,'names') else int(t.split(':')[1]);rules=sorted({(row(t),z[5]) for t in mine for z in want[t]});Q=Bridge(len(s.pieces),T,rules,s.X);s.pieces.append(Q)
            for n,(j,gain) in enumerate(rules):
                x=Q.bonds[n][2][0];bad=crosses(Q.B,x,T.B,T.rows[j])[0];assert not bad,(T.name,j,bad[:3]);s.ways[Q.k,n,0]=[('r',(T.k,j),x.g-Q.rows[n].g-difference(value_sets(Q.B,x),Q.terms,T.terms))]
            for t in mine:
                for k,x,e,V,A,gain in want[t]:
                    if k[0]=='enter': s.enter.append((k[1],Q.k,rules.index((row(t),gain)),0));continue
                    s.ways[k]=[('r',(Q.k,rules.index((row(t),gain))),x.g-e.g-difference(V,A.terms,Q.terms))]
    def solve(s):
        G=s.G
        # an end without a book behind it keeps the promise of its own file
        cap=s.P.get('h_cap',100000);U={(p.k,i):BIG for p in s.pieces for i in range(len(p.rows))};led={m for m,_,_,_ in s.enter};h={e:cap if e in led or p in led else G.old[e] for e,p in G.ends.items()};by={(k,i):[s.ways[k,i,j] for j in range(len(X)) if (k,i,j) in s.ways] for p in s.pieces for k in [p.k] for i,_,X,_ in p.bonds};s.why={}
        for turn in range(20000):
            mv=G.move(h) if turn==0 or change_h else mv;change=False;H=lambda t:G.old[t]+mv.get(t,0)        # a member that reaches no end keeps the promise of its own file
            for a,L in by.items():
                for n,w in enumerate(L):
                    v,z=max((U[t]+c if k=='r' else D*H(t)+D+c,(k,t)) for k,t,c in w)
                    if v<U[a]: U[a]=v;s.why[a]=(n,z);change=True
            change_h=False;at={m:(k,i,p) for m,k,i,p in s.enter}
            for e,p in G.ends.items():
                q=[(U[at[m][0],at[m][1]]-1-at[m][2])//D+o for m,o in ((e,0),(p,1)) if m in at]
                if q and min(q)<h[e]: h[e]=min(q);change_h=True
            if min(h.values())<0: sys.exit('a loop that loses: some promise falls below 0')
            if not change and not change_h: break
        s.U,s.h,s.mv=U,h,mv;s.number=min(h[G.num('way:1')],h[G.num('way:2')])
    def show(s):
        for p in s.pieces: print('%-16s gate %d: format %d, %d rows, %d exits, %d contracts, %.1f MB, %d price bytes%s; U/24 of its rows %s'%(p.name,p.k,p.B.fmt,len(p.rows),sum(len(b[2]) for b in p.bonds),len(p.B.pacts),os.path.getsize(os.path.expanduser(p.path))/1e6,len(p.terms),', d 1 -> 24' if p.patched else '',' '.join(str(z) for z in sorted({s.U[p.k,i]//D if s.U[p.k,i]<BIG//2 else 'never ends' for i in range(len(p.rows))},key=str)[:6])))
        print('where the exits go:');[print('  %-12s %5d -> %s'%(a,n,b)) for (a,b),n in sorted(s.used.items())]
        for a,i,j,x,V in s.open[:12]: print('  NOWHERE: %s row %d exit %d: %s'%(a,i,j,' '.join('%X=%s'%(c,text(V[c])) for c in (0x770,0x772,0xE,0x725,0x750,0x751,0x752,0x75B,0x762))))
        rest={};
        for (k,i,j),w in s.ways.items():
            f,t=s.best((k,i,j));v=max((s.U[t2]+c if a2=='r' else D*(s.G.old[t2]+s.mv.get(t2,0))+D+c) for a2,t2,c in w);q=(s.pieces[k].name,s.pieces[t[0]].name if f=='r' else 'plain end' if t==s.plain else 'member');z=(v-s.U[k,i])/D
            if s.U[k,i]<BIG//2 and z<rest.get(q,(1e18,))[0]: rest[q]=(z,i,j)
        print('smallest rest in steps at each border (0 = it limits the row in front):',', '.join('%s -> %s %.1f'%(a,b,v[0]) for (a,b),v in sorted(rest.items(),key=lambda z:z[1][0])))
        for m,k,i,p in s.enter:
            if m not in (s.G.num('way:1'),s.G.num('way:6')): continue
            a=(k,i);way=[];seen=set()
            while a in s.why and a not in seen:
                seen.add(a);n,(f,t)=s.why[a];way.append((s.pieces[a[0]].name,a[1],n,s.U[a]/D));
                if f!='r': way.append(('member',t,0,s.G.old[t]+s.mv.get(t,0)));break
                a=t
            out=[]
            for j,(z,i,n,u) in enumerate(way):
                if j==0 or j==len(way)-1 or way[j-1][0]!=z or way[j+1][0]!=z: out.append('%s %d/%d %.1f'%(z,i,n,u))
            print('what limits way:%d (book row/exit promise):'%(1 if m==s.G.num('way:1') else 6),' > '.join(out))
        N={v:k for k,v in s.G.names.items()};print('promises:',{e:s.h[s.G.num(e)] for e,_ in s.P['enter']});print('members %d; way back after a lost life %s'%(len(s.G.recs),[s.G.old[s.G.num('way:%d'%i)]+s.mv.get(s.G.num('way:%d'%i),0) for i in range(19,35)]));print('NUMBER: 152 + %d = %d%s'%(s.number,152+s.number,'   (with stand-ins: means nothing)' if any(p.bridge for p in s.pieces) else ''))
    def files(s):
        X=s.X;n,size=s.G.write(X+'chain.rlft',s.h);out=[];s.heads=[];lim=lambda p:max([s.U[p.k,i] for i in range(len(p.rows)) if s.U[p.k,i]<BIG//2] or [D])
        for p in s.pieces:
            c=lim(p);rows=[];old={};s.heads.append((P16(len(p.B.terms))+b''.join(struct.pack('<H256I',a,*f) for a,f in p.B.terms),c))
            for i,r in enumerate(p.rows): g=c-min(s.U[p.k,i],c);rows.append(packed(regrown(r,g),old));old=r.st.ram
            out.append(P16(len(p.B.terms))+b''.join(struct.pack('<H256I',a,*f) for a,f in p.B.terms)+struct.pack('<IQ',D,c)+p.table()+P32(len(rows))+b''.join(rows));s.book(p)
        s.out=out;open(X+'chain.rlg','wb').write(gates_bytes(out,[(m,name(k,i)) for m,k,i,_ in s.enter]));return n,size
    def false_claim(s,book):
        """the gate of one book claims one step more than its exits allow"""
        k=s.by[book].k;h,c=s.heads[k];o=list(s.out);assert o[k].startswith(h+struct.pack('<IQ',D,c));o[k]=h+struct.pack('<IQ',D,c+D)+o[k][len(h)+12:];open(s.X+'false-claim.rlg','wb').write(gates_bytes(o,[(m,name(k,i)) for m,k,i,_ in s.enter]));return k
    def false_hand(s,a,b):
        """the row a of the hand-over book leads to the entrance of row b"""
        H=s.by['hand'];i,j=H.names.index(a),H.names.index(b);t=s.ways[H.k,j,0];q=s.ways[H.k,i,0];s.ways[H.k,i,0]=[('m',t[0][1],q[0][2])];s.book(H,'false-hand');s.ways[H.k,i,0]=q;return H.k
    def false_fact(s,book,row,cell,value):
        """the gate row of one book says a value of one byte that is not there"""
        import copy
        p=s.by[book];k=p.k;h,c=s.heads[k];rows=[];old={}
        for i,r in enumerate(p.rows):
            if i==row: r=copy.copy(r);r.st=copy.copy(r.st);r.st.ram=dict(r.st.ram);r.st.ram[cell]=(value,255);r.ones=[z for z in r.ones if z[0]!=cell]
            g=c-min(s.U[k,i],c);rows.append(packed(regrown(r,g),old));old=r.st.ram
        o=list(s.out);o[k]=h+struct.pack('<IQ',D,c)+p.table()+P32(len(rows))+b''.join(rows);open(s.X+'false-fact.rlg','wb').write(gates_bytes(o,[(m,name(k2,i)) for m,k2,i,_ in s.enter]));return k
    def best(s,k): return max((s.U[t]+c if a=='r' else D*(s.G.old[t]+s.mv.get(t,0))+D+c,a,t) for a,t,c in s.ways[k])[1:]
    def book(s,p,as_=None):
        B=p.B;old=P32(len(B.bonds))+b''.join(P32(m,r)+P16(len(to))+P32(*to) for m,(r,to) in B.bonds.items());a=B.end-len(old);assert bytes(B.b[a:B.end])==old,p.name;new=[P32(len(p.bonds))]
        for i,r,X,to in p.bonds: z=[s.best((p.k,i,j)) if (p.k,i,j) in s.ways else ('m',0) for j in range(len(X))];new.append(P32(name(p.k,i),r)+P16(len(z))+P32(*[name(*t) if k=='r' else t for k,t in z]))
        q=4+4+2+1026*len(B.terms)
        with open(s.X+(as_ or 'book-%d'%p.k)+'.rltj','wb') as f: f.write(B.b[:q]+P32(D)+B.b[q+4:a]+b''.join(new));f.write(B.b[B.end:])
def regrown(r,g): n=Row(r.st,g,r.ones,r.twos,r.caps);n.head=r.head;f=lambda t,l:P16(len(l))+b''.join(struct.pack(t,*z) for z in l);n.tail=P32(g)+f('<HI',r.ones)+f('<HHI',r.twos)+f('<II',r.caps);return n
def differs(J,a,b):      # a control that equals the accepted file tests nothing
    if open(J.X+a,'rb').read()==open(J.X+b,'rb').read(): sys.exit('control %s is the accepted %s, byte for byte: it tests nothing'%(a,b))
def false(P,J,args):
    q=P.get('controls',{});out=[];im=os.path.expanduser(P['image']);sw=lambda A,a,b:[b if z==a else z for z in A];F=lambda n:'file:'+J.X+n
    if 'claim' in q: J.false_claim(q['claim']);differs(J,'false-claim.rlg','chain.rlg');out.append(dict(name='claim',image=im,args=sw(args(J.number),F('chain.rlg'),F('false-claim.rlg')),want='refuse',why='the gate of %s claims one step more'%q['claim']))
    if 'hand' in q: k=J.false_hand(*q['hand']);differs(J,'false-hand.rltj','book-%d.rltj'%k);out.append(dict(name='hand',image=im,args=sw(args(J.number),F('book-%d.rltj'%k),F('false-hand.rltj')),want='refuse',why='hand-over row %s leads to the entrance of %s'%tuple(q['hand'])))
    if 'fact' in q: b,r,c,v=q['fact'];J.false_fact(b,r,int(c,16),int(v,16));differs(J,'false-fact.rlg','chain.rlg');out.append(dict(name='fact',image=im,args=sw(args(J.number),F('chain.rlg'),F('false-fact.rlg')),want='refuse',why='gate row %d of %s says %s = %s'%(r,b,c,v)))
    return out
def build(P):
    J=Join(P);J.show();n,size=J.files();F=lambda q:'file:'+J.X+q;K=len(J.pieces);order=[p.k for p in J.pieces if not p.bridge]+[p.k for p in J.pieces if p.bridge]
    args=lambda R:list(P['before'])+['--segment',F('chain.rlft'),'--remaining',str(R),'--gates','0',F('chain.rlg')]+[w for k in order for w in ('--gate-joint',F('book-%d.rltj'%k))]+list(P['after'])
    json.dump([dict(name='chain',image=os.path.expanduser(P['image']),args=args(J.number),want='refuse' if any(p.bridge for p in J.pieces) else 'accept',why='152 + %d'%J.number),dict(name='more',image=os.path.expanduser(P['image']),args=args(J.number+1),want='refuse',why='one step more than the segment promises')]+false(P,J,args),open(J.X+'cases.json','w'),indent=1)
    print('segment %d members, %.0f MB; %d gates; written to %s'%(n,size/1e6,K,J.X))
if __name__=='__main__':
    P=json.load(open(sys.argv[1]));w=sys.argv[2]
    if w=='look': Join(P).show()
    elif w=='build': build(P)
