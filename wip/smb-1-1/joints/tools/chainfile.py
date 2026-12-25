"""chainfile.py: makes the file of the gates for several books in a row, one gate per book, and the books' bonds to go with it. Proves nothing: the checker decides. Private, never publish.
Books compact or old, cut into frames by the writer (word "frames"): every head is a row of its book's gate. Layout: crates/lift/src/ring_gate.rt, read() ("RLTG", format 1).
Use: python3 chainfile.py OUT SEGMENT.rlft BOOK.rltj BOOK2.rltj .. [end=MEMBER] [frames=N] [spare] [check]
  First book: a bond of an ordinary member m becomes one more row and an entrance m -> row. Later books: such bonds are dropped, their gate is only reached from other gates.
  An exit that the writer sent to a head stays in its book. Any other exit goes to the row of a later or earlier gate that it satisfies by the rule (gates.py) at the best price; if there is none, to the member
  that the writer named, or to MEMBER if given. An exit at an address where some other gate has rows, but which fits none of them, is reported with what it lacks.
  g and claims: all rows of all gates are settled in one scale, as the shortest ways from the entrances: exit x of the contract with entry e, served for row r, may lead to row t if
  g(t) <= g(r) + x.g - e.g - highest (new price - old price). Then each gate is moved so that its lowest g is 0, with its claim. A circle that gains is reported: then no prices exist.
  claim: the least with which the entrances get the h of their members; frames=N asks for N at every entrance instead; spare takes the highest that the exits to members leave.
Writes OUT.rlg, OUT-0.rltj, OUT-1.rltj, ..; the call is: liftcheck .. --segment SEGMENT.rlft --remaining N --gates 0 OUT.rlg --gate-joint OUT-0.rltj --gate-joint OUT-1.rltj .."""
import struct,sys,collections
sys.path.insert(0,'$WORK/tools')
from links import *
from gatefile import GATE,name,packed,with_g,gates_bytes,bond_bytes
from gates import crosses,difference,added,value_sets,stray
from slimbook import opened
def table_bytes(B):
    """sets, relations, kinds, pairs, weights and sums, as they stand in the file"""
    if B.fmt!=3: raise ValueError('the book has format %d; a gate has the layout of format 3'%B.fmt)
    a=4+4+2+1026*len(B.terms)+4;at=a;u=lambda n:int.from_bytes(B.b[at:at+n],'little')
    at+=4+32*u(4);at+=4+8192*u(4);at+=8192;at+=2+8*u(2);at+=4+1024*u(4);k=u(4);at+=4
    for _ in range(k): at+=2+6*u(2)
    return bytes(B.b[a:at])
class Gate:
    """book number k with its rows, bonds (row, contract, exits as (gate, row) or a member) and prices"""
    def __init__(s,k,path,enter):
        s.k,s.path,s.B=k,path,opened(path);B=s.B;n=sum(m>=GATE for m in B.bonds);s.rows=[None]*n;s.bonds=[];s.enters=[];s.dropped=0;s.prices=added(B.terms)
        for m,(root,to) in B.bonds.items():
            if m>=GATE:
                if m>=name(0,n) or s.rows[m-GATE] is not None: raise ValueError('heads are not numbered 0, 1, 2, ..')
                i=m-GATE;s.rows[i]=B.pacts[root][0]
            elif enter: i=len(s.rows);s.rows.append(B.pacts[root][0]);s.enters.append((m,i))
            else: s.dropped+=1;continue
            s.bonds.append((i,root,[(k,t-GATE) if t>=GATE else t for t in to]))
        s.at=collections.defaultdict(list)
        for i,r in enumerate(s.rows):
            q={}
            for c,p in r.ones: q[c]=q.get(c,FULL)&B.set(p)
            for c in r.st.ram: q[c]=q.get(c,FULL)&r.st.can(c)
            s.at[r.st.pc].append((i,r,q))
def find(gates,a,x):
    """the rows of other gates that exit x of gate a satisfies: [(price difference, gate, row)], and what the nearest one lacks"""
    A=gates[a].B;ok=[];near=None;V=None
    for b,G in enumerate(gates):
        if b==a or x.st.pc not in G.at: continue
        if V is None: V=value_sets(A,x)
        for i,r,q in G.at[x.st.pc]:
            miss=sum(1 for c,m in q.items() if V[c]&~m)
            if miss:
                if near is None or (miss,0)<near[0]: near=((miss,0),b,i,None)
                continue
            bad,_=crosses(A,x,G.B,r)
            if not bad: ok.append((r.g-x.g+difference(V,gates[a].prices,G.prices),b,i))
            elif near is None or (0,len(bad))<near[0]: near=((0,len(bad)),b,i,bad)
    if not ok and near and near[3] is None: near=(near[0],near[1],near[2],crosses(A,x,gates[near[1]].B,gates[near[1]].rows[near[2]])[0])
    return ok,near
def settle(gates,ways,start={}):
    """g for all rows of all gates in one scale; None for a row that nothing leads to; or a circle that gains. start: {(gate, row): price of an entrance that asks for fewer steps}"""
    G={};by={}
    for g in gates:
        for _,i in g.enters: G[g.k,i]=min(G.get((g.k,i),1<<60),start.get((g.k,i),0))
    out=collections.defaultdict(list)
    for a,t,w in ways: out[a].append((t,w))
    todo=collections.deque(G);left=collections.Counter();n=sum(len(g.rows) for g in gates);inside=set(todo)
    while todo:
        a=todo.popleft();inside.discard(a);left[a]+=1
        if left[a]>n+1:
            ring=[a]
            while by[ring[-1]] not in ring: ring.append(by[ring[-1]])
            return None,ring[ring.index(by[ring[-1]]):][::-1]
        for t,w in out[a]:
            if t not in G or G[a]+w<G[t]:
                G[t]=G[a]+w;by[t]=a
                if t not in inside: todo.append(t);inside.add(t)
    return G,None
def main(args,edit=None):
    """edit(gate number, list of its rows): called before the rows are written, for files that have to be refused"""
    opt=dict(z.split('=') for z in args if '=' in z);flags={z for z in args if z in('check','spare')};out,seg,*paths=[z for z in args if '=' not in z and z not in flags]
    S=Seg(seg);end=int(opt['end']) if 'end' in opt else None;gates=[Gate(k,p,k==0) for k,p in enumerate(paths)];d=gates[0].B.d;ways=[];members=[];n=collections.Counter();lost=collections.Counter()
    if any(g.B.d!=d for g in gates): sys.exit('the books have different steps')
    for g in gates: print('gate %d: %d rows, %d contracts, %d sets, %d relations, %d sums, %d prices; %d bonds dropped  %s'%(g.k,len(g.rows),len(g.B.pacts),len(g.B.sets),g.B.nrel,len(g.B.sums),len(g.B.terms),g.dropped,g.path))
    for g in gates:
        for i,root,to in g.bonds:
            e=g.B.pacts[root][0]
            for j,(x,t) in enumerate(zip(g.B.exits(root),to)):
                if not isinstance(t,tuple):
                    ok,near=find(gates,g.k,x)
                    if ok:
                        w,b,q=min(ok);to[j]=(b,q);n['gate %d to gate %d'%(g.k,b)]+=1
                        for w,b,q in ok:      # all rows that fit are ways only if chosen: the best by the writer's price
                            if (b,q)==to[j]: ways.append(((g.k,i),(b,q),x.g-e.g-(w-(gates[b].rows[q].g-x.g))))
                    else:
                        t=to[j]=t if end is None else end;members.append((g.k,i,x.g-e.g+g.B.low(x.st,x.ones),t));n['gate %d to member %d (h %d) at %04X'%(g.k,t,S.rows[t]['h'],x.st.pc or 0)]+=1
                        if near: lost['gate %d row %d exit %d (%04X), nearest gate %d row %d: %s'%(g.k,i,j,x.st.pc,near[1],near[2],'; '.join(near[3][:4])[:300])]+=1
                else: ways.append(((g.k,i),t,x.g-e.g));n['gate %d to itself'%g.k]+=1
    print('exits:',dict(n))
    if lost: print('%d exits stand where a gate has rows, but fit none:'%sum(lost.values()));[print('  ',t) for t in list(lost)[:12]]
    G,ring=settle(gates,ways)
    if ring: sys.exit('no prices: the circle of rows %s gains'%ring)
    idle=[(g.k,i) for g in gates for i in range(len(g.rows)) if (g.k,i) not in G]
    if idle: print('%d rows left out, with their bonds, because no way leads to them: %s'%(len(idle),idle[:10]))
    for g in gates: g.keep=[i for i in range(len(g.rows)) if (g.k,i) in G];g.no={i:q for q,i in enumerate(g.keep)};g.bonds=[z for z in g.bonds if z[0] in g.no]
    most=min((d*S.rows[t]['h']+d+v+G[k,i] for k,i,v,t in members if (k,i) in G),default=None);by=collections.defaultdict(list);[by[k,t].append(d*S.rows[t]['h']+d+v+G[k,i]) for k,i,v,t in members if (k,i) in G];[print('exits of gate %d to member %d leave at least %d'%(k,t,min(v))) for (k,t),v in sorted(by.items())];high={(m,i):gates[0].B.high(S.rows[m]['st'],gates[0].rows[i].ones) for m,i in gates[0].enters}
    for m,i in gates[0].enters: print('entrance: member %d (h %d) at row %d, highest price %d; the books carry %d frames there'%(m,S.rows[m]['h'],i,high[m,i],(most-1-high[m,i]-G[0,i])//d))
    need=max(d*int(opt.get('frames',S.rows[m]['h']))+G[0,i]+high[m,i]+1 for m,i in gates[0].enters);claim=most if 'spare' in flags else need;print('claim in the common scale: entrances need %d, exits to members leave %s; taken %d'%(need,most,claim))
    blocks=[]
    for g in gates:
        low=min((G[g.k,i] for i in g.keep),default=0);rows=[with_g(g.rows[i],G[g.k,i]-low) for i in g.keep];old={}
        if edit: edit(g.k,rows)
        head=struct.pack('<H',len(g.B.terms))+b''.join(struct.pack('<H256I',c,*f) for c,f in g.B.terms)+struct.pack('<IQ',d,claim-low)+table_bytes(g.B)+struct.pack('<I',len(rows));b=[head]
        for r in rows: b.append(packed(r,old));old=r.st.ram
        blocks.append(b''.join(b));print('gate %d: %d rows, claim %d = %.1f frames, g from 0 to %d'%(g.k,len(rows),claim-low,(claim-low)/d,max((r.g for r in rows),default=0)))
    data=gates_bytes(blocks,[(m,name(0,gates[0].no[i])) for m,i in gates[0].enters]);open(out+'.rlg','wb').write(data);print('written: %s.rlg, %d bytes'%(out,len(data)))
    for g in gates:
        B=g.B;was=bond_bytes([(m,r,to) for m,(r,to) in B.bonds.items()]);a=B.end-len(was);assert bytes(B.b[a:B.end])==was,'bonds not found';new=bond_bytes([(name(g.k,g.no[i]),root,[name(t[0],gates[t[0]].no[t[1]]) if isinstance(t,tuple) else t for t in to]) for i,root,to in g.bonds])
        with open('%s-%d.rltj'%(out,g.k),'wb') as f:
            for x,y in ((0,a),(B.end,len(B.b))):
                for z in range(x,y,1<<26): f.write(B.b[z:min(y,z+(1<<26))])
                if x==0: f.write(new)
        print('written: %s-%d.rltj, %d bonds'%(out,g.k,len(g.bonds)))
    if 'check' in flags:
        n=collections.Counter();lack=collections.Counter()
        for g in gates:
            for i,root,to in g.bonds:
                e=g.B.pacts[root][0]
                for x,t in zip(g.B.exits(root),to):
                    if not isinstance(t,tuple): continue
                    H=gates[t[0]];bad,_=crosses(g.B,x,H.B,H.rows[t[1]]);n['cross' if not bad else 'FAIL']+=1
                    for z in bad: lack[z.split(', open')[0].split(': with')[0]]+=1
        print('exits to gates:',dict(n));[print('  %4d'%c,t) for t,c in lack.most_common(20)]
if __name__=='__main__': main(sys.argv[1:])
