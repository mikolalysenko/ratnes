"""chain_i.py: COPY of gen/book-death/links/chain.py of 24 December for the piece intro, with five changes: no wrong start without "wrong_start" in the settings, no search for a limit to falsify in a book without sums, "remaining" in CHAIN.json (what the prefix is asked for; here 0, the member in enter has the steps), "links" (folder of the original, for ends.cpp), and the case "member" (wrong start) also where the start row lists no set.
chain.py: a whole chain of books and gates in one go. Proves nothing: the checker decides. Private, never publish.
Use: python3 chain.py CHAIN.json look             only compares and prints what every gate needs and carries; writes nothing
     python3 chain.py CHAIN.json build            joins the books, prints what every gate needs and carries, writes all files and cases.json, each case with the place where it has to be refused
     python3 chain.py CHAIN.json run BIN [NAME ..]  sends the cases to chk.py (BIN: number of a hosted run, or a path): first "chain" and "more", then the falsified ones, at_once (3) at a time, and stops as soon as one
                                                  does not come out as expected. With names: only these, at_once at a time as well
     python3 chain.py CHAIN.json rehearse [NAME ..]  PROVES NOTHING: all cases through a checker without proofs that doesn't check the contracts of the books, only what comes after them: gates, table, members, entrances, prefix.
                                                  A minute or two for each case instead of the whole chain; the contracts are for `survey`. Its log is out-rehearse.txt
     python3 chain.py CHAIN.json table              the table of the last run: what was expected, what came out, seconds, memory
     python3 chain.py CHAIN.json quick [BOOK ..]    needs no build and no diagnosis, PROVES NOTHING, about a minute: bytes with a set but without an owner, and for each book how many of the contracts that return from the interrupt
                                                  hold a state for which no exit fits by known bits and listed sets (rows that mix the end of the section with earlier columns). Both have to be none
     python3 chain.py CHAIN.json survey [BOOK ..]   DIAGNOSIS, PROVES NOTHING: after build, each book by itself through a checker without proofs that notes every refused contract and goes on. For each book: how many
                                                  contracts are refused, by address and kind (s outside the table, p successor without a row, o a fact that the book owns, l link, e entry, c call or return, f first row,
                                                  i interrupt, $ price), the seconds for them, then its exits against the gates (the first refusal, or all fit). A book needs no exits that carry a claim: use h 1.
                                                  It makes the quick test first, counts the combinations of values and leaves out a book that would take longer than survey_sec, with the address that costs most.
                                                  survey_sec (600) seconds of CPU and survey_mb (3000) at most for each book, survey_once (2) books at a time
CHAIN.json: out (folder), h, segment, more (the same segment with h + 1), image, books [{name, path, to}] in any order but the first one is entered by the members (to, if needed: {"10": 4} sends the exits that this book sends to member 10 to member 4 instead), before / after (arguments around the segment),
  accept (what the checker says when all gates pass: "" for a real acceptance, "table=prefix" on a stub image), end (member for all exits that fit no gate; without it the one that the writer named), mb, sec,
  enter ([member ..]: members that enter gate 0 besides those that the first book names; the row is looked up. They may promise fewer steps, e.g. the start of play with the interrupt pending),
  missing_border ({"Cb": ["Ca", "0026 0027 .."]}: the exits of Ca do not fit Cb yet, because these bytes are open in them. Each exit is compared again as if they were as the row wants them, `look` says if anything else is missing.
  The rows of Cb get the prices that they would have, the rest of the chain is made with the full number of steps, and the checker has to refuse it at the first of these exits,
  after everything else, since Ca goes last. For a rehearsal while a border is missing; such a chain proves nothing),
  only_enter (true: nobody but the members in enter goes into gate 0; those that the first book names stay out if they are not in the list),
  cases ("few", for a publication: one kind of fact and the price at every gate, another kind at each; "all": every kind at every gate), changed [[name, book, address, old bytes, new bytes, why] ..] (a changed game, refused at that address in that book), counter (true: for every book one such case is made by itself, an instruction of one of its first routines overwritten.
  Besides, one false fact in one row inside every book: a limit, a listed set or the price in turn, all three with cases = all [another lane's inner.py].
  These are the only cases that depend on the contracts inside the books; without them a run of the rehearsal program instead of the proved checker would go unnoticed [lane start, 23 December]. A rehearsal has to get past them).
What is made for every gate, at the first exit that leads from one book into another: one falsified version for each kind of fact (state of the console, known bits, listed set, set of the table, pair of the table, pair of
  the row, limit by peaks, limit from a limit, price) and one row that promises less than its contract needs. For the chain: one step more, the largest book left out, an entrance that a member does not fit, a stray exit into
  a gate, and where books lead to members that promise steps: a member that wants one bit more, and one that has a step too few. Before a file is written, the rule in Python (gates.py) has to find exactly the one falsified fact. The book concerned goes first, so a refusal costs one book and not the chain."""
import struct,sys,json,os,copy,collections,subprocess,re,time,hashlib
sys.dont_write_bytecode=True;sys.path.insert(0,'$WORK/tools')
from links import *
from gatefile import GATE,name,packed,with_g,gates_bytes,bond_bytes
from gates import crosses,difference,value_sets,stray,allowed,loads
import gates as gates_
from chainfile import Gate,settle,table_bytes
CHK=os.path.expanduser('$WORK/chk.py')
SURVEY=os.path.expanduser('$WORK/other/survey/liftcheck-SURVEY-2-NO-PROOF')      # another lane's, with threads (cce975a7c835); the same lists as the first one (797ee41cdb30) on B4, B3 and Dt1b, 12, 78 and 148 refusals, 23 December
BORDERS=os.path.expanduser('$WORK/other/survey/liftcheck-BORDERS-ONLY-NO-PROOF')      # reads the contracts of the books and does not check them; everything after them is the checker's own code
full=lambda p:os.path.abspath(os.path.expanduser(p))
size=lambda m:bin(m).count('1')
cut=lambda x:'%.1f'%(int(x*10//1)/10)      # never rounded up: 90.998 steps are 90
def narrowed(A,x,V):
    """the values that are left when the limits of row x cut them: what a split of the row before the exit could leave out"""
    W=list(V);L=[(most,loads(A,q)) for q,most in x.caps];turn=True
    while turn:
        turn=False
        for most,l in L:
            low={a:min((f[v] for v in vals(W[a])),default=0) for a,f in l.items()};rest=sum(low.values())
            for a,f in l.items():
                m=sum(1<<v for v in vals(W[a]) if f[v]+rest-low[a]<=most)
                if m!=W[a]: W[a]=m;turn=True
    return W
def wants(G):
    """for each address the rows of the gate with the values they allow, the narrowest byte first"""
    out=collections.defaultdict(list)
    for i,r in enumerate(G.rows):
        q={}
        for c,p in r.ones: q[c]=q.get(c,FULL)&G.B.set(p)
        for c in r.st.ram: q[c]=q.get(c,FULL)&r.st.can(c)
        out[r.st.pc].append((i,r,sorted(((c,m) for c,m in q.items() if m!=FULL),key=lambda t:size(t[1]))))
    return out
def targets(path):
    """the members that each member of a segment leads to"""
    b=open(path,'rb').read();h=struct.unpack_from('<4sHHIIIIIIIIII16s',b,0);at=64+4*h[7];t=at+56*h[8]+4*h[9];out=[]
    for i in range(h[8]):
        kind=b[at+56*i+4];dt,x,y=struct.unpack_from('<IBBHHBB14B6BIIHHIII',b,at+56*i)[30:33];out.append([] if kind==0 else [x,y] if kind==4 else list(struct.unpack_from('<%dI'%dt,b,t+4*y)))
    return out
class Chain:
    def __init__(s,P,h=None):
        s.P=P;s.S=Seg(full(P['segment']));s.S.to=targets(full(P['segment']));s.h=h or P['h'];s.names=[b['name'] for b in P['books']];s.gates=[Gate(k,full(b['path']),k==0 or bool(b.get('first'))) for k,b in enumerate(P['books'])];s.d=s.gates[0].B.d;s.memo={};s.ways=[];s.members=[];s.cross=collections.defaultdict(list);s.lost=collections.Counter();s.ex={};s.floors={};s.near=[]
        assert all(g.B.d==s.d for g in s.gates),'the books have different steps'
        for g in s.gates: g.wants=wants(g);g.table=table_bytes(g.B)
        g=s.gates[0]
        if P.get('only_enter'): g.enters=[(m,i) for m,i in g.enters if m in P['enter']]
        for m in P.get('enter',[]):
            if m in [a for a,i in g.enters]: continue
            fit=[(g.B.high(s.S.rows[m]['st'],r.ones),i) for i,r in enumerate(g.rows) if not entrance(g.B,s.S.rows[m]['st'],r)[0]]
            if fit: g.enters.append((m,min(fit)[1]));continue
            near=min(((len(b),i,b) for i,r in enumerate(g.rows) for b in [entrance(g.B,s.S.rows[m]['st'],r)[0]]),key=lambda z:z[:2]);sys.exit('member %d fits no row of gate 0; nearest is row %d: %s'%(m,near[1],'; '.join(near[2][:8])))
        top=max(s.S.rows[m]['h'] for m,i in g.enters);s.late={m:top-s.S.rows[m]['h'] for m,i in g.enters}
        for g in s.gates:
            for n,(i,root,to) in enumerate(g.bonds):
                e=g.B.pacts[root][0]
                for j,(x,t) in enumerate(zip(g.B.exits(root),to)):
                    if isinstance(t,tuple): s.ways.append(((g.k,i),t,x.g-e.g));continue
                    if (g.k,root,j) not in s.memo: s.memo[g.k,root,j]=s.find(g.k,x)
                    ok,near=s.memo[g.k,root,j]
                    if ok: rise,b,r=min((rise+s.gates[b].rows[r].g,b,r) for rise,b,r in ok);rise-=s.gates[b].rows[r].g;to[j]=(b,r);w=x.g-e.g-rise;s.ways.append(((g.k,i),(b,r),w));s.cross[g.k,b].append((n,j,x,r,w,rise));continue
                    to[j]=P['books'][g.k].get('to',{}).get(str(t),P['end'] if P.get('end') is not None else t)
                    s.members.append((g.k,i,x.g-e.g+g.B.low(x.st,x.ones),to[j],n,j))
                    if near: s.lost[g.k,near[1]]+=1;s.ex.setdefault((g.k,near[1]),(n,j,x,near));s.near.append((g.k,i,near[1],x,e.g,n,j))
        s.guess=[];s.more_missing=collections.Counter()
        for b,(a,cells) in P.get('missing_border',{}).items():
            b,a,M=s.names.index(b),s.names.index(a),[int(c,16) for c in cells.split()]
            for k,i,q,x,eg,n,j in s.near:
                if (k,q)!=(a,b): continue
                ok,least=s.find_if(a,x,b,M)
                if ok: rise,g,z=min((rise+s.gates[b].rows[z].g,s.gates[b].rows[z].g,z) for rise,z in ok);s.guess.append(((a,i),(b,z),x.g-eg-rise+g))
                else: s.more_missing[a,b,least]+=1
        s.G,ring=settle(s.gates,s.ways+s.guess,{(0,i):s.d*s.late[m] for m,i in s.gates[0].enters})
        if ring: sys.exit('no prices: the circle of rows %s gains'%ring)
        for g in s.gates: g.keep=[i for i in range(len(g.rows)) if (g.k,i) in s.G];g.no={i:q for q,i in enumerate(g.keep)};g.low=min((s.G[g.k,i] for i in g.keep),default=0);g.out=[with_g(g.rows[i],s.G[g.k,i]-g.low) for i in g.keep]
        s.need=lambda h:max(s.d*(h-s.late[m])+s.G[0,i]+s.gates[0].B.high(s.S.rows[m]['st'],s.gates[0].rows[i].ones)+1 for m,i in s.gates[0].enters);s.claim=s.need(s.h);s.leave=lambda k,i,v,t:s.d*s.S.rows[t]['h']+s.d+v+s.G[k,i];s.most=min((s.leave(k,i,v,t) for k,i,v,t,n,j in s.members if (k,i) in s.G),default=0);s.back()
    def floor(s,k,n,j,x):
        """the lowest price of exit j of bond n: by its sets, as at an exit to a member, and with its limits; and the values for both"""
        key=(k,s.gates[k].bonds[n][1],j)
        if key not in s.floors: B=s.gates[k].B;V=value_sets(B,x);W=narrowed(B,x,V);s.floors[key]=tuple(sum(min((f[v] for v in vals(U[c])),default=0) for c,f in s.gates[k].prices.items()) for U in (V,W))+(V,W)
        return s.floors[key]
    def find(s,a,x):
        """the rows of other gates that exit x of gate a satisfies, as (rise of the price, gate, row), and the most similar row if x could be one of its states but does not say so"""
        A=s.gates[a].B;ok=[];near=None;V=value_sets(A,x)
        if stray(A,x): return ok,near
        for b,G in enumerate(s.gates):
            if b==a: continue
            for i,r,q in G.wants.get(x.st.pc,()):
                if any(f!=2 and f!=y for f,y in zip(r.st.flags,x.st.flags)): continue
                if all(not V[c]&~m for c,m in q):
                    bad,_=crosses(A,x,G.B,r)
                    if not bad: ok.append((difference(V,s.gates[a].prices,G.prices),b,i));continue
                    miss=len(bad)
                elif any(not V[c]&m for c,m in q): continue
                else: miss=1000+sum(1 for c,m in q if V[c]&~m)
                if near is None or miss<near[0]: near=(miss,b,i)
        return ok,near if not ok else None
    def find_if(s,a,x,b,M):
        """the rows of gate b that exit x of gate a would satisfy if the bytes M were as the row wants them, as (rise of the price, row); and the first thing that is still missing at the most similar row"""
        A,G=s.gates[a].B,s.gates[b];real=gates_.value_sets;V0=real(A,x);ok=[];least=None
        for i,r,q in G.wants.get(x.st.pc,()):
            if any(f!=2 and f!=y for f,y in zip(r.st.flags,x.st.flags)) or any(V0[c]&~m for c,m in q if c not in M): continue
            V=list(V0)
            for c in M:
                V[c]&=G.B.kind(c)&r.st.can(c)
                for d,p in r.ones:
                    if d==c: V[c]&=G.B.set(p)
            if not all(V[c] for c in M): continue
            gates_.value_sets=lambda *_:V
            try: bad,_=crosses(A,x,G.B,r)
            finally: gates_.value_sets=real
            if not bad: ok.append((difference(V,s.gates[a].prices,G.prices),i))
            elif least is None or len(bad)<least[0]: least=(len(bad),i,bad[0][:120])
        return ok,least
    def back(s):
        """for every row the greatest claim, in its own scale from 0, that the books behind it leave"""
        s.C={(g.k,i):float('inf') for g in s.gates for i in range(len(g.rows))};by=collections.defaultdict(list)
        for a,t,w in s.ways: by[t].append((a,w))
        todo=collections.deque()
        for k,i,v,t,n,j in s.members:
            c=s.d*s.S.rows[t]['h']+s.d+v
            if c<s.C[k,i]: s.C[k,i]=c;todo.append((k,i))
        while todo:
            t=todo.popleft()
            for a,w in by[t]:
                if s.C[t]+w<s.C[a]: s.C[a]=s.C[t]+w;todo.append(a)
    def missing(s):
        """the exits at a missing border, (gate, bond, exit): they lead to a member that can't carry the claim, so the checker has to refuse the chain at the first of them"""
        pair={(s.names.index(a),s.names.index(b)) for b,(a,_) in s.P.get('missing_border',{}).items()};return sorted({(k,n,j) for k,i,q,x,eg,n,j in s.near if (k,q) in pair})
    def show(s):
        for b,(a,cells) in s.P.get('missing_border',{}).items():
            k,q=s.names.index(a),s.names.index(b);z=[(kk,i,x,eg,n,j) for kk,i,qq,x,eg,n,j in s.near if (kk,qq)==(k,q) and (kk,i) in s.G];t=min(((s.G[kk,i]+x.g-eg+s.floor(kk,n,j,x)[1]-s.need(0)+1)/s.d for kk,i,x,eg,n,j in z),default=0);used=[r for (aa,r) in [y[1] for y in s.guess] if aa==q]
            print('*** MISSING BORDER %s -> %s: %d exits do not fit and end at a member (reached after %s steps). If the bytes %s were as %s wants them, %d of them would fit, into %d of its %d rows. Those rows get the prices that they would have then.'%(a,b,len(z),cut(t),cells,b,len(used),len(set(used)),len(s.gates[q].rows)))
            for (aa,bb,least),c in s.more_missing.items():
                if (aa,bb)==(k,q): print('***      %d exits lack more than these bytes: %s'%(c,least))
            print('***      This chain can prove nothing; the checker has to refuse it at the first of these exits')
        for g in s.gates: print('gate %d, %s: %d rows, %d contracts, %d rows left out; %s'%(g.k,s.names[g.k],len(g.keep),len(g.B.pacts),len(g.rows)-len(g.keep),s.P['books'][g.k]['path'].split('/')[-1]))
        for m,i in s.gates[0].enters: hi=s.gates[0].B.high(s.S.rows[m]['st'],s.gates[0].rows[i].ones);print('entrance: member %d at row %d; asked %d steps, the books carry %d'%(m,s.gates[0].no[i],s.h-s.late[m],(s.most-1-hi-s.G[0,i])//s.d))
        for m,z in enumerate(s.S.rows):          # a member that promises more than its targets leave needs an entrance, or a contract of a book outside the chain
            most=1+max((s.S.rows[t]['h'] for t in s.S.to[m]),default=0)
            if z['h']>most and m not in s.late: print('note: member %d promises %d steps and its targets leave %d; it does not enter gate 0, so it needs a contract of a book outside this chain'%(m,z['h'],most))
        print('| Gate | From -> into | Exits | NMI | Reached after | Needs | Carries |\n|---|---|---|---|---|---|---|');start=s.need(0)-1
        for (p,q),l in sorted(s.cross.items()):
            for f in (0,1):
                T=[]
                for n,j,x,r,w,rise in l:
                    i=s.gates[p].bonds[n][0]
                    if x.st.flags[2]!=f or (p,i) not in s.G: continue
                    e=s.gates[p].B.pacts[s.gates[p].bonds[n][1]][0];low=s.floor(p,n,j,x)[1];cost=s.G[p,i]+x.g-e.g+low;T.append(((cost-start)/s.d,(s.claim-1-cost)/s.d,(s.C[q,r]+w-1-(x.g-e.g+low))/s.d))
                if T: print('| %d | %s -> %s | %d | %s | %s | %s | %s |'%(q,s.names[p],s.names[q],len(T),'pending' if f else 'not pending',cut(min(t[0] for t in T)),cut(max(t[1] for t in T)),cut(min(t[2] for t in T))))
        # Rows that nothing leads to from the entrance have no price, but their exits are compared all the same: a border can be looked at before the books in front of it are ready
        apart=[(k,i) for g in s.gates for k in [g.k] for i in range(len(g.rows)) if (k,i) not in s.G]
        if apart:
            lone=set(apart);print('not reached from the entrance: '+', '.join('%d of %d rows of %s'%(sum(1 for k,i in apart if k==g.k),len(g.rows),s.names[g.k]) for g in s.gates if any(k==g.k for k,i in apart))+'. Their exits, without prices:')
            for (p,q),l in sorted(s.cross.items()):
                z=[(n,r) for n,j,x,r,w,rise in l if (p,s.gates[p].bonds[n][0]) in lone]
                if z: print('     %s -> %s: %d exits of %d rows fit, into %d different rows'%(s.names[p],s.names[q],len(z),len({n for n,r in z}),len({r for n,r in z})))
            z=collections.Counter((k,t) for k,i,v,t,n,j in s.members if (k,i) in lone)
            for (k,t),c in sorted(z.items()): print('     %s -> member %d (h %d): %d exits'%(s.names[k],t,s.S.rows[t]['h'],c))
        # Between two gates only the difference of the price lists counts (0 for the same list, whatever is open). At an exit to a member the price is the lowest of its sets, and limits don't count
        for (p,q),l in sorted(s.cross.items()):
            C=collections.Counter()
            for n,j,x,r,w,rise in l:
                V,W=s.floor(p,n,j,x)[2:];a,b=(difference(U,s.gates[p].prices,s.gates[q].prices) for U in (V,W))
                if a>b: C[cut((a-b)/s.d)]+=1
            if C: print('*** exits %s -> %s lose price because their two price lists differ at bytes that only limits hold (steps: exits): %s'%(s.names[p],s.names[q],dict(C)))
        C=collections.defaultdict(list)
        for k,i,v,t,n,j in s.members:
            if (k,i) not in s.G: continue
            x=s.gates[k].B.exits(s.gates[k].bonds[n][1])[j];a,b,V,W=s.floor(k,n,j,x)
            if b>a and s.leave(k,i,v,t)-s.claim<s.d: C[k,t].append(((b-a)/s.d,[(cellname(c),text(V[c])[:24],text(W[c])[:24]) for c in s.gates[k].prices if V[c]!=W[c]][:2]))
        for (k,t),l in sorted(C.items()): print('*** %d exits %s -> member %d are short or tight and give away up to %s steps: the limits know more of the price than the sets, %s. Split the row before the exit on it'%(len(l),s.names[k],t,cut(max(z[0] for z in l)),max(l,key=lambda z:z[0])[1]))
        bad=collections.Counter()
        for k,i,v,t,n,j in s.members:
            for z in lacks(s.S.rows[t]['st'],s.gates[k].B.exits(s.gates[k].bonds[n][1])[j].st)[:1]: bad[s.names[k],t,z]+=1
        for m,i in s.gates[0].enters:
            st=s.S.rows[m]['st'];e=s.gates[0].rows[i];B=s.gates[0].B
            for z in (lacks(e.st,st)+['%s in %s'%(cellname(c),text(B.set(z))[:40]) for c,z in e.ones if c<2048 and st.can(c)&~B.set(z)]+['table: %s in %s'%(cellname(c),text(B.kind(c))[:40]) for c in range(2048) if st.can(c)&~B.kind(c)])[:3]: bad['entrance',m,z]+=1
        for z,c in bad.items(): print('*** %d x %s, member %d: does not fit, %s'%(c,*z))
        ends=collections.defaultdict(list);[ends[k,t].append((s.leave(k,i,v,t)-s.claim)/s.d) for k,i,v,t,n,j in s.members if (k,i) in s.G];[print('ends: %s -> member %d (h %d): %d exits, at least %.1f steps to spare'%(s.names[k],t,s.S.rows[t]['h'],len(v),min(v))) for (k,t),v in sorted(ends.items())]
        for (a,b),c in s.lost.items(): n,j,x,near=s.ex[a,b];print('%d exits of %s could lead to %s but do not say enough. Bond %d exit %d against row %d lacks:'%(c,s.names[a],s.names[b],n,j,near[2]));[print('    ',t[:200]) for t in crosses(s.gates[a].B,x,s.gates[b].B,s.gates[b].rows[near[2]])[0][:12]]
    def block(s,k,claim,rows=None,table=None):
        g=s.gates[k];rows=g.out if rows is None else rows;b=[struct.pack('<H',len(g.B.terms))]+[struct.pack('<H256I',c,*f) for c,f in g.B.terms]+[struct.pack('<IQ',s.d,claim-g.low),table or g.table,struct.pack('<I',len(rows))];old={}
        for r in rows: b.append(packed(r,old));old=r.st.ram
        return b''.join(b)
    def write(s,path,change={},claim=None):
        """the file of the gates; change: {gate: (rows, table)}"""
        c=claim or s.claim;open(path,'wb').write(gates_bytes([s.block(g.k,c,*change.get(g.k,(None,None))) for g in s.gates],[(m,name(0,s.gates[0].no[i])) for m,i in s.gates[0].enters]))
    def book(s,k,path,other={}):
        """book k with its bonds renamed; other: {(bond, exit): destination}"""
        g=s.gates[k];B=g.B;was=bond_bytes([(m,r,to) for m,(r,to) in B.bonds.items()]);a=B.end-len(was);assert bytes(B.b[a:B.end])==was,'bonds not found';num=lambda t:name(t[0],s.gates[t[0]].no[t[1]]) if isinstance(t,tuple) else t
        new=bond_bytes([(name(k,g.no[i]),root,[num(other.get((n,j),t)) for j,t in enumerate(to)]) for n,(i,root,to) in enumerate(g.bonds) if i in g.no])
        with open(path,'wb') as f:
            for x,y in ((0,a),(B.end,len(B.b))):
                for z in range(x,y,1<<26): f.write(B.b[z:min(y,z+(1<<26))])
                if x==0: f.write(new)
def made(r,ones=None,twos=None,caps=None,ram=None,flags=None):
    """row r with other parts"""
    ones=r.ones if ones is None else ones;twos=r.twos if twos is None else twos;caps=r.caps if caps is None else caps;st=r.st;h=bytearray(r.head)
    if flags: h[13:18]=bytes(flags)
    n=Row(State(dict(st.ram if ram is None else ram),st.regs,st.pc,tuple(h[13:18]),st.shifts,st.dmc,st.tick),r.g,ones,twos,caps);n.head=bytes(h);f=lambda t,l:struct.pack('<H',len(l))+b''.join(struct.pack(t,*z) for z in l);n.tail=struct.pack('<I',r.g)+f('<HI',ones)+f('<HHI',twos)+f('<II',caps);return n
class Table:
    """a copy of a book's table to which sets and relations can be added, in the file and for the rule in Python"""
    def __init__(s,g): s.C=copy.copy(g.B);s.C.sets=list(g.B.sets);s.C.kinds=list(g.B.kinds);s.C.pairs=list(g.B.pairs);s.C._r=dict(g.B._r);s.raw=g.table;s.n,s.k=len(g.B.sets),g.B.nrel;s.news=[];s.newr=[]
    def set(s,m): s.C.sets.append(m);s.news.append(m.to_bytes(32,'little'));return len(s.C.sets)-1
    def rel(s,v): z=s.C.nrel;s.C.nrel+=1;s.C._r[z]=v;s.newr.append(v.to_bytes(8192,'little'));return z
    def bytes(s):
        a=4+32*s.n;b=a+4+8192*s.k;tail=s.raw[b:];return struct.pack('<I',s.n+len(s.news))+s.raw[4:a]+b''.join(s.news)+struct.pack('<I',s.k+len(s.newr))+s.raw[a+4:b]+b''.join(s.newr)+struct.pack('<2048I',*s.C.kinds)+tail[8192:8194]+b''.join(struct.pack('<HHI',*z) for z in s.C.pairs)+tail[8194+8*len(s.C.pairs):]
def without(rel,c,d,V,A,x):
    """relation rel less one combination of c and d that exit x allows; None if it allows only one"""
    ok=allowed(A,x,V,c,d)
    if sum(size(m) for m in ok.values())<2: return None
    v=max(ok);w=max(vals(ok[v]));assert rel>>(256*v+w)&1;return rel&~(1<<(256*v+w)),'%02X with %02X'%(v,w)
def falsified(ch,p,q):
    """the falsified versions for the gate q at the first exit that leads there from book p: (kind, rows, table, first book, place, why)"""
    n,j,x,r,w,rise=next(z for z in ch.cross[p,q] if ch.gates[p].bonds[z[0]][0] in ch.gates[p].no);A,g=ch.gates[p].B,ch.gates[q];B=g.B;t=g.no[r];row=g.out[t];V=value_sets(A,x);i=ch.gates[p].bonds[n][0];at='gate=%d row=%d exit=%d'%(p,ch.gates[p].no[i],j);out=[];put=lambda l,z:[z if k==t else y for k,y in enumerate(l)];listed=dict(row.ones);how=crosses(A,x,B,row)[1]
    def add(kind,new,T,begins,place,why):
        C=T.C if T else B;bad=crosses(A,x,C,new)[0];assert len(bad)==1 and bad[0].startswith(begins),(kind,bad[:4]);out.append((kind,put(g.out,new),T.bytes() if T else None,p,at+place,why))
    f=x.st.flags[1];add('machine',made(row,flags=row.st.flags[:1]+(0 if f==1 else 1,)+row.st.flags[2:]),None,'hardware',': registers','the row wants another state of the vblank flag than the exit promises')
    c,b=next(((c,b) for full_ in (True,False) for c in range(2048) if (V[c]==FULL)==full_ and c not in listed for b in (1,2,4,8,16,32,64,128) if not row.st.bits(c)[1]&b and any(v&b for v in vals(V[c])) and any(not v&b for v in vals(V[c]))),(None,None))
    if b: v,m=row.st.bits(c);add('bits',made(row,ram={**row.st.ram,c:(v|b,m|b)}),None,'bits',' byte=$%04X: the next row knows more'%c,'the row knows bit %02X of %s, the exit does not'%(b,cellname(c)))
    c=next((c for c,z in row.ones if c<2048 and size(V[c])>1),None)
    if c is not None: T=Table(g);z=T.set(B.set(listed[c])&~(1<<max(vals(V[c]))));add('set',made(row,ones=[(a,z if a==c else y) for a,y in row.ones]),T,'row set',' byte=$%04X: a set that the next row lists'%c,'the listed set of %s lacks %02X, which the exit can have'%(cellname(c),max(vals(V[c]))))
    c=next((c for c in range(2048) if B.kind(c)!=FULL and c not in listed and size(V[c])>1),None)
    if c is not None: T=Table(g);T.C.kinds[c]=T.set(B.kind(c)&~(1<<max(vals(V[c]))));add('table',row,T,'table: ',' byte=$%04X: the set in the next table'%c,'the set of the table for %s lacks %02X, which the exit can have'%(cellname(c),max(vals(V[c]))))
    for kind,pairs,begins,text_ in (('pair',B.pairs,'table pair','a pair of the next table'),('rowpair',row.twos,'row pair','a pair of the next row')):
        z=next(((k,less) for k,(c,d,y) in enumerate(pairs) for less in [without(B.rel(y),c,d,V,A,x)] if less),None)
        if z is None: continue
        k,(rel,what)=z;c,d,_=pairs[k];T=Table(g);y=T.rel(rel);new=pairs[:k]+[(c,d,y)]+pairs[k+1:]
        if kind=='pair': T.C.pairs=new;add(kind,row,T,begins,' byte=$%04X: %s'%(c,text_),'the pair (%s, %s) of the table lacks %s, which the exit allows'%(cellname(c),cellname(d),what))
        else: add(kind,made(row,twos=new),T,begins,' byte=$%04X: %s'%(c,text_),'the pair (%s, %s) of the row lacks %s, which the exit allows'%(cellname(c),cellname(d),what))
    for kind,begins in (('peaks','peaks'),('limit','from limit')):
        z=next((z for z in sorted(how) if z[4].startswith(begins) and z[2]>0),None)
        if z: k=next(k for k,(y,m) in enumerate(row.caps) if (y,m)==(z[1],z[3]));add(kind,made(row,caps=[(y,z[2]-1) if a==k else (y,m) for a,(y,m) in enumerate(row.caps)]),None,'sum',' limit=%d: a limit'%k,'the limit on %s is %d, the exit gives %d by %s'%('+'.join(cellname(a) for a,_ in B.sums[z[1]])[:40],z[2]-1,z[2],z[4]))
    slack=ch.G[p,i]+w-ch.G[q,r];out.append(('price',put(g.out,with_g(row,row.g+slack+1)),None,p,at+': the price','the row counts %d unit(s) dearer, so the gate answers for less than the exit needs'%(slack+1)))
    root=next(root for a,root,to in g.bonds if a==r);e=B.pacts[root][0];c=next((c for c,z in row.ones if c<2048 and B.kind(c)&~B.set(z)),None)
    if c is not None:
        T=Table(g);v=min(vals(B.kind(c)&~B.set(listed[c])));new=made(row,ones=[(a,T.set(B.set(z)|1<<v) if a==c else z) for a,z in row.ones]);bad=crosses(T.C,new,B,e)[0];assert len(bad)==1 and bad[0].startswith('row set'),('wider',bad[:4])
        out.append(('wider',put(g.out,new),T.bytes(),q,'gate=%d row=%d byte=$%04X: a set that the next row lists'%(q,t,c),'the row also lets in %s = %02X, which its contract does not know'%(cellname(c),v)))
    return out
KINDS=['set','rowpair','limit','bits','pair','peaks','table','machine','wider']
def members(ch,X,few):
    """exits that lead to a member with steps of its own: the member wants a bit that the exit does not have, or has one step too few. (name, segment, first book, place, why)"""
    seg=open(full(ch.P['segment']),'rb').read();nm=struct.unpack_from('<4sHHIIIIIIIIII16s',seg,0);at=64+4*nm[7];r0=at+56*nm[8];seen=set();out=[]
    for k,i,v,t,n,j in ch.members:
        if t in seen or not ch.S.rows[t]['h'] or (k,i) not in ch.G or few and seen: continue
        seen.add(t);g=ch.gates[k];x=g.B.exits(g.bonds[n][1])[j];st=ch.S.rows[t]['st'];q=struct.unpack_from('<IBBHHBB14B6BIIHHIII',seg,at+56*t);place='gate=%d row=%d exit=%d'%(k,g.no[i],j);assert not lacks(st,x.st),('exit and member do not fit',lacks(st,x.st)[:3])
        z=next(((e,c,a,m,b) for e in range(q[29]) for c,a,m in [struct.unpack_from('<HBB',seg,r0+4*(q[28]+e))] for b in (8,4,2,1,16,32,64,128) if not m&b and not x.st.bits(c)[1]&b),None);new=bytearray(seg)
        if z: e,c,a,m,b=z;struct.pack_into('<HBB',new,r0+4*(q[28]+e),c,a,m|b);what='bit %02X of %s, which the exit does not know'%(b,cellname(c))
        else: c,a,m=struct.unpack_from('<HBB',seg,r0+4*q[28]);b=m&-m;struct.pack_into('<HBB',new,r0+4*q[28],c,a^b,m);what='%s = %02X, the exit has %02X'%(cellname(c),a^b,a)
        f='member%d-bit.rlft'%t;open(X+f,'wb').write(new);out.append(('member%d-bit'%t,X+f,k,place+': a member of the certificate','member %d also wants %s'%(t,what)))
        need=lambda z:-((ch.leave(z[0],z[1],z[2],z[3])-ch.d*ch.S.rows[t]['h']-ch.claim)//ch.d);L=[z for z in ch.members if z[3]==t and (z[0],z[1]) in ch.G];h=max(map(need,L))
        if h<1: print('  member %d: its exits need no steps, no case made'%t);continue
        z=next(z for z in L if need(z)==h);g=ch.gates[z[0]];y=min(((w[4],w[5]) for w in L if w[0]==z[0] and need(w)==h));new=bytearray(seg);struct.pack_into('<I',new,at+56*t,h-1);f='member%d-steps.rlft'%t;open(X+f,'wb').write(new)
        out.append(('member%d-steps'%t,X+f,z[0],'gate=%d row=%d exit=%d: the price'%(z[0],g.no[g.bonds[y[0]][0]],y[1]),'member %d has %d steps, its exits need %d (it really has %d)'%(t,h-1,h,ch.S.rows[t]['h'])))
    return out
def breakable(g,image):
    """an instruction that the first contracts of this book go through: (address, its three bytes). With NOPs instead of it the way goes on in the middle of it, where no row is, so a checker that reads the contracts has to refuse the book there. No jumps, no calls"""
    for k in range(1,len(g.B.pacts)):
        R=[(r.st.pc,call) for r,call,_ in g.B.rows(k)];there={a for a,_ in R}
        for a,call in R:
            old=image[a+16-0x8000:a+19-0x8000]
            if a>=0x8000 and not call and old[0]&31 in(12,13,14,25,28,29,30) and old[0] not in(0x4C,0x6C) and not there&{a+1,a+2}: return '%04X'%a,old.hex()
    sys.exit('no instruction to change in the book of gate %d'%g.k)
def needed(A,a,c,kind,B):
    """what row c takes over from row a, the only one before it, and could not have from elsewhere: [(how clearly, sum, byte)] for one kind of fact"""
    if kind=='price': return [(1,None,None)] if a.g==c.g else []
    V=value_sets(A,a);now=dict(c.caps);out=[]
    if kind=='limit':
        for q,most in a.caps:
            if now.get(q)==most: over=sum(max(f[v] for v in vals(V[x])) for x,f in loads(A,q).items())-most;out+=[(over,q,None)] if over>=0 else []
        return out
    tied={x for q,_ in a.caps for x,_ in A.sums[q]}|{x for t in list(a.twos)+list(A.pairs) for x in t[:2]};was=dict(a.ones)
    return [(size(B.set(z)),None,x) for x,z in c.ones if was.get(x)==z and x<2048 and x not in tied and size(B.set(z))>1 and V[x]>>max(vals(B.set(z)))&1]
def inside(g,book,kind,path):
    """writes a false version of a book: ONE fact in ONE row in the middle of a contract (another lane's inner.py; limit: one lower, set: without its largest value, price: one unit more). The row before is the only way in, its instruction stores
    nothing and it has the fact itself, so the checker has to refuse the book there. Returns the place and what was changed. The clearest row of the first contracts that have one, so that the refusal comes early"""
    sys.path.insert(0,full('$WORK/other/gen/book-limits/bump/s1/case'));import inner
    B=inner.Slim(book);best=None
    for k in range(1,len(B.pacts)):
        _,R=inner.rows(B,k)
        for j in range(1,len(R)):
            if inner.straight(R,j):
                for how,q,x in needed(g.B,R[j-1][0],R[j][0],kind,B): best=max(best or (0,),(how,-k,-j,q,x),key=lambda z:z[:3])
        if best and k>=40: break
    if not best: return None
    _,k,j,q,x=best;t=inner.make(B,kind,-k,-j,path,q,x);return re.search(r'row=\d+ pc=\$\w+',t)[0],t.split('; refused')[0]
def build(P,only=None):
    X=full(P['out'])+'/x/';os.makedirs(X,exist_ok=True);t0=time.time();ch=Chain(P);ch.show();K=len(ch.gates);cases=[];F=lambda n:'file:'+X+n;print('joined after %.0f s'%(time.time()-t0),flush=True)
    for g in ch.gates: ch.book(g.k,X+'book-%d.rltj'%g.k)
    seg=lambda h:P['segment'] if h==P['h'] else P['more'];few=P.get('cases','few')=='few'
    def case(n,rlg,at,why,first=0,h=P['h'],left=(),books={},image=None,segment=None,last=None):
        order=[first]+[k for k in range(K) if k!=first];order=[k for k in order if k!=last]+[k for k in order if k==last];a=list(P['before'])+['--segment','file:'+full(segment or seg(h)),'--remaining',str(P.get('remaining',h)),'--gates','0',F(rlg)]
        for k in order:
            if k not in left: a+=['--gate-joint',F(books.get(k,'book-%d.rltj'%k))]
        cases.append(dict(name=n,image=full(image or P['image']),args=a+list(P['after']),want='refuse' if at else 'accept',at=at,why=why));print('  %-22s %-62s %s'%(n,at[:62],why[:120]),flush=True)
    ch.write(X+'chain.rlg');gap=ch.missing();over=lambda c:[(k,n,j) for k,i,v,t,n,j in ch.members if (k,i) in ch.G and c>ch.leave(k,i,v,t)]
    if gap:
        bad=over(ch.claim);rest=[z for z in bad if z not in gap];k,n,j=min(bad)
        if rest: sys.exit('%d exits that have nothing to do with the missing border do not carry %d steps either, the first is gate %d bond %d exit %d'%(len(rest),P['h'],*min(rest)))
        case('chain','chain.rlg','gate=%d row=%d exit=%d: the price'%(k,ch.gates[k].no[ch.gates[k].bonds[n][0]],j),'the whole chain with %d steps and one missing border. The book in front of it goes last, so all other books and borders are checked before the refusal'%P['h'],first=next(q for q in range(K) if q!=k),last=k)
    else: case('chain','chain.rlg',P['accept'],'the whole chain with %d steps'%P['h']+(' (stub image: all gates pass, then the prefix runs through the stub)' if P['accept'] else ''))
    if P.get('more'):
        c=ch.need(P['h']+1);bad=[z for z in over(c) if z not in gap]
        if bad: k,n,j=min(bad,key=lambda z:(-sum(y[0]==z[0] for y in bad),z));ch.write(X+'more.rlg',claim=c);case('more','more.rlg','gate=%d row=%d exit=%d: the price'%(k,ch.gates[k].no[ch.gates[k].bonds[n][0]],j),'one step more than asked; the exit is the first that does not leave it',first=k,h=P['h']+1)
        else: print('  more: %d steps would pass as well, no case made'%(P['h']+1))
    for turn,(p,q) in enumerate(sorted(ch.cross)):
        F_=falsified(ch,p,q);have=[f[0] for f in F_];one=next(k for k in KINDS[turn%len(KINDS):]+KINDS if k in have);none=[k for k in KINDS+['price'] if k not in have]
        if none: print('  %s -> %s: nothing to falsify of the kinds %s'%(ch.names[p],ch.names[q],none))
        for kind,rows,table,first,at,why in F_:
            if few and kind not in (one,'price'): continue
            n='%s-%s-%s'%(ch.names[p],ch.names[q],kind);ch.write(X+n+'.rlg',{q:(rows,table)});case(n,n+'.rlg',at,why,first=first)
    for n,f,first,at,why in members(ch,X,few): case(n,'chain.rlg',at,why,first=first,segment=f)
    for g in ch.gates:          # a stray exit of each book that has one, sent into a gate
        if few: break
        z=next(((n,j) for k,i,v,t,n,j in ch.members if k==g.k and i in g.no and stray(g.B,g.B.exits(g.bonds[n][1])[j])),None);to=next((b for a,b in ch.cross if a==g.k),None)
        if z and to is not None: n='%s-stray'%ch.names[g.k];ch.book(g.k,X+n+'.rltj',{z:(to,ch.cross[g.k,to][0][3])});case(n,'chain.rlg','gate=%d row=%d exit=%d: the exit is outside'%(g.k,g.no[g.bonds[z[0]][0]],z[1]),'an exit outside the table of its book is sent into a gate',first=g.k,books={g.k:n+'.rltj'})
    if K>1: big=max(range(1,K),key=lambda k:len(ch.gates[k].B.b));case('missing','chain.rlg','gate=%d row=0: no contract starts'%big,'the book "%s" is left out'%ch.names[big],left=(big,))
    g=ch.gates[0];aim={b[1] for a,b,w in ch.ways if b[0]==0}      # exits are looked at before the members, so the entrance has to be at a row that no exit leads to (found by another lane on j4)
    free=[(m,i) for m,i in g.enters if i not in aim]
    if not free: print('no case for the entrance: exits lead to all of its rows, the refusal would come there')
    for m,i in free[-1:] if P.get('wrong_start') else []:
      r=g.out[g.no[i]];st=ch.S.rows[m]['st'];c=next((c for c,z in r.ones if c<2048 and st.bits(c)[1]==255 and size(g.B.set(z))>1),None);T=Table(g);rows=list(g.out)
      if c is not None: z=T.set(g.B.set(dict(r.ones)[c])&~(1<<st.bits(c)[0]));rows[g.no[i]]=made(r,ones=[(a,z if a==c else y) for a,y in r.ones])
      else: c=P['wrong_start'];c=int(c,16);assert c not in dict(r.ones) and st.bits(c)[1]==255 and size(r.st.can(c)&g.B.kind(c))>1;z=T.set(g.B.kind(c)&~(1<<st.bits(c)[0]));rows[g.no[i]]=made(r,ones=sorted(r.ones+[(c,z)]))
      ch.write(X+'member.rlg',{0:(rows,T.bytes())});case('member','member.rlg','gate=0 row=%d: a member of the certificate'%g.no[i],'the entrance does not take %s = %02X, which member %d has'%(cellname(c),st.bits(c)[0],m))
    own=[]
    if P.get('counter',True):
        im=open(full(P['image']),'rb').read()
        for g in ch.gates: a,old=breakable(g,im);own.append((ch.names[g.k],ch.names[g.k],a,old,'eaeaea','one instruction of a routine that the book "%s" has a contract for. Only a checker that checks the contracts sees it'%ch.names[g.k]))
    for n,b,a,old,new,why in P.get('changed',[])+own:
        im=bytearray(open(full(P['image']),'rb').read());o=int(a,16)+16-0x8000;old,new=bytes.fromhex(old),bytes.fromhex(new);assert len(old)==len(new) and im[o:o+len(old)]==old,('the game has other bytes at',a,im[o:o+len(old)].hex());im[o:o+len(new)]=new;open(X+'game-%s.nes'%n,'wb').write(im);case('game-'+n,'chain.rlg','pc=$'+a.upper(),'CHANGED GAME: '+why,first=ch.names.index(b),image=X+'game-%s.nes'%n);cases[-1]['blob']=hashlib.sha256(open(X+'book-%d.rltj'%ch.names.index(b),'rb').read()).hexdigest()
    for g in ch.gates:
        if not P.get('counter',True): break
        for kind in (['limit','set','price'][g.k%3],) if few else ('limit','set','price'):
            n='fact-%s-%s'%(ch.names[g.k],kind);z=None if kind=='limit' and not g.B.sums else inside(g,X+'book-%d.rltj'%g.k,kind,X+n+'.rltj')
            if z: case(n,'chain.rlg',z[0],'ONE FALSE FACT INSIDE THE BOOK, '+z[1],first=g.k,books={g.k:n+'.rltj'});cases[-1]['blob']=hashlib.sha256(open(X+n+'.rltj','rb').read()).hexdigest()
            else: print('  %s: no row to falsify a %s'%(ch.names[g.k],kind))
    json.dump(cases,open(X+'cases.json','w'),indent=1);open(X+'stubs.json','w').write('[]');print('%d cases, %d gates, %.0f s'%(len(cases),K,time.time()-t0))
def verdict(c,l,dry=False):
    """(as expected?, what the checker said, seconds, MB) for case c and its line from chk.py. Expected means: the exit code fits, the checker's own words name the place, the whole number of it, and chk.py put no *** on the line.
    The words come after the bracket with the CPU time; the place that chk.py says it expected stands before it and doesn't count.
    A case with a changed game ("blob") depends on a contract: the checker also has to name the file of that book. A rehearsal (dry) doesn't check contracts, so there it has to get past that place; if it doesn't, the wrong program ran"""
    code=int(l.split('exit')[1].split()[0]);sec=float(l.split('exit')[1].split()[1]);m=re.search(r'\[cpu ([\d.]+) s, (\d+) of (\d+) MB[^\]]*\](.*)$',l);said=m[4].strip().replace('rejected: ','') if m else ''
    place=not c['at'] or re.search(re.escape(c['at'])+r'(?!\d)',said) is not None
    if c.get('blob'):
        hit=place and c['blob'] in said
        if dry: return m is not None and code in(0,1) and not hit,said or l.strip()[-300:],code,sec,m[2] if m else ''
        place=hit
    return m is not None and code in(0,1) and (code==0)==(c['want']=='accept') and place and '***' not in l[:m.start()],said or l.strip()[-300:],code,sec,m[2] if m else ''
def joined(path):
    """the lines of a log; what a program wrote over several lines goes on its first one"""
    out=[]
    for l in open(path):
        if re.match(r'\S+ +(accept|refuse) +exit|not as expected|\[liftcheck',l) or not out: out.append(l.rstrip('\n'))
        else: out[-1]+=' '+l.strip()
    return out
def rehearsed(l):
    """a line of the program without proofs as the proved checker would have written it: it always leaves with 1 and says at the end how it came out"""
    m=re.search(r'SURVEY, no proof, end: (ok )?(.*)$',l);
    if not m: return l
    a=l[:l.index(']',l.index('[cpu'))+1] if '[cpu' in l else l[:m.start()];return re.sub(r'exit -?\d+','exit %d'%(0 if m[1] else 1),re.sub(r'\*\*\*[^|]*','',a),count=1)+' rejected: '*(not m[1])+m[2]
def table(P,names=(),log='out.txt'):
    X=full(P['out']);C=[c for c in json.load(open(X+'/x/cases.json')) if not names or c['name'] in names];T={l.split()[0]:l for l in joined(X+'/'+log) if re.match(r'\S+ +(accept|refuse) +exit',l)};bad=[];rows=[]
    if log!='out.txt': T={k:rehearsed(l) for k,l in T.items()};print('NOT PROVED: a rehearsal by a program without proofs; the contracts of the books were not checked.')
    for c in C:
        l=T.get(c['name'])
        if not l: bad.append((c['name'],'no verdict'));rows.append((c['name'],c['why'],c['at'] or 'accepted','**no verdict**','',''));continue
        ok,said,code,sec,mb=verdict(c,l,log!='out.txt')
        if not ok: bad.append((c['name'],said[:300]))
        rows.append((c['name'],c['why'],c['at'] or 'accepted',('got past it, as a rehearsal has to' if c.get('blob') and log!='out.txt' else 'as expected') if ok else '**'+(said[:160] if code else 'accepted')+'**','%.0f'%sec,mb))
    print('| Case | What is false | Expected | Came out | s | MB |\n|---|---|---|---|---|---|');[print('| %s |'%' | '.join(r)) for r in rows];print('\nnot as expected: %d of %d'%(len(bad),len(C)));[print('  ',*b) for b in bad];return not bad
PACK=os.path.expanduser('$WORK/other/gen-fast/bw/pack/')
def program(path):
    """a helper of ours in C++, compiled once for each state of its source and of pack.h"""
    e=os.path.expanduser('$WORK/other/bin/%s-%s'%(os.path.basename(path).split('.')[0],hashlib.sha256(b''.join(open(f,'rb').read() for f in (PACK+'pack.h',path))).hexdigest()[:12]))
    if not os.path.exists(e): subprocess.run(['clang++','-std=c++20','-O2','-w','-I'+PACK,'-o',e,path],check=True)
    return e
def dear(book,image):
    """(seconds of the diagnosis, text), from the rows, the combinations and the states on the way (rltjcost; its formula is another lane's, fitted on 23 December, 19:09, for a SLOW core of the containers; a fast one needs a bit more than half).
    Threads never help below the dearest contract. The diagnosis (SURVEY-2) takes about as long as the checker [MEASURED: o19p 40 s, tq-ng-Ca 127 s, the formula gives 43 and 139]"""
    t=subprocess.run([program(PACK+'rltjcost.cpp'),book,image,'3'],stdout=subprocess.PIPE,universal_newlines=True).stdout;r_,c=map(int,re.search(r'(\d+) rows, (\d+) cases',t).groups());real=float(re.search(r'about (\d+) s on one thread',t).group(1));sec=real
    top=re.search(r'^(\d+) cases in (\d+) rows: ([0-9A-F]{4}) split(.*)$',t,re.M);m=re.search(r'^contract (\d+) \(\w+\): ([\d.]+)% of the time',t,re.M);one=real*float(m.group(2))/100 if m else real;row=re.search(r'^(\d+) cases: contract (\d+) \(\w+\) row (\d+)',t,re.M)
    return sec,'%d rows, %.1f M combinations; checker and diagnosis about %.0f s on one slow thread, %.0f s on eight (contract %s alone %.0f s)%s%s'%(r_,c/1e6,real,max(real/8,one),m.group(1) if m else '?',one,'; most at %s, %s rows cut by%s: %.0f %%'%(top.group(3),top.group(2),top.group(4),100*int(top.group(1))/max(c,1)) if top else '','; dearest row %s of contract %s: %.1f %%'%(row.group(3),row.group(2),100*int(row.group(1))/max(c,1)) if row else '')
def lacking(book):
    """the bytes that have a set in the table of a book but no owner: the checker refuses such a book at once (fact without an owner)"""
    b=open(book,'rb').read();at=4;u=lambda n:int.from_bytes(b[at:at+n],'little');form=u(4);at+=4;kd=form-4 if form>4 else form;at+=2+1026*u(2);at+=4;n=u(4);at+=4;sets=[int.from_bytes(b[at+32*i:at+32*i+32],'little') for i in range(n)];at+=32*n;at+=4+8192*u(4);kinds=struct.unpack_from('<2048I',b,at);at+=8192;at+=2+8*u(2)
    if kd==3:
        at+=4+1024*u(4);q=u(4);at+=4
        for _ in range(q): at+=2+6*u(2)
    assert u(2)==1;at+=2;return [c for c in range(2048) if kinds[c]<len(sets) and sets[kinds[c]]!=FULL and not b[at+(c>>3)]>>(c&7)&1]
def quick(books,image,once=3):
    """[(name, path)] -> all well? What can be seen without a diagnosis, no proof: bytes without an owner (lacking), and contracts that return from the interrupt in a state for which no exit fits (ends.cpp). Both have to be none"""
    from concurrent.futures import ThreadPoolExecutor
    e=program(os.path.join('$WORK/tools','ends.cpp'));t0=time.time();well=True
    def one(b): l=lacking(b[1]);q=subprocess.run(['nice','-n','10',e,b[1],image,'1'],stdout=subprocess.PIPE,universal_newlines=True);return l,q.returncode,q.stdout.strip()
    with ThreadPoolExecutor(once) as pool:
        for b,(l,code,t) in zip(books,pool.map(one,books)): well&=not l and code==0;print('%-8s %s\n         %s'%(b[0],'*** bytes without an owner: '+' '.join('%04X'%c for c in l) if l else 'every set has an owner',t.replace('\n','\n         ')[:1500]),flush=True)
    print('quick test, no proof: %s [%.0f s]'%('nothing found; pairs, limits and all other addresses are left to survey' if well else '*** THE CHECKER WOULD REFUSE THESE BOOKS',time.time()-t0),flush=True);return well
def survey(P,names):
    X=full(P['out']);C=json.load(open(X+'/x/cases.json'));A=C[0]['args'];g=A.index('--gates');k0=A.index('--gate-joint');end=k0
    while end<len(A) and A[end]=='--gate-joint': end+=2
    want=[b['name'] for b in P['books'] if not names or b['name'] in names];cases=[dict(C[0],name='survey-'+b['name'],args=A[:k0]+['--gate-joint','file:%s/x/book-%d.rltj'%(X,k)]+A[end:],want='refuse',at='',why='diagnosis, no proof') for k,b in enumerate(P['books']) if b['name'] in want]
    json.dump(cases,open(X+'/x/cases-survey.json','w'),indent=1);n=P.get('survey_once',2)
    print('NOT PROVED: a diagnosis by a program without proofs, never a verdict.',flush=True);most=P.get('survey_sec',600);go=[]
    for k,b in enumerate(P['books']):
        if b['name'] not in want: continue
        sec,text_=dear('%s/x/book-%d.rltj'%(X,k),full(P['image']));late=sec*.7>most;print('%-8s %s%s'%(b['name'],text_,'; LEFT OUT, more than the %d s of survey_sec'%most if late else ''),flush=True)
        if not late: go.append(b['name'])
    want=go;quick([(b['name'],'%s/x/book-%d.rltj'%(X,k)) for k,b in enumerate(P['books']) if not names or b['name'] in names],full(P['image']),n)
    for i in range(0,len(want),n):
        q=subprocess.run(['python3',CHK,X,*['survey-'+w for w in want[i:i+n]],'--cases',X+'/x/cases-survey.json','--bin',SURVEY,'--mb',str(P.get('survey_mb',3000)),'--sec',str(P.get('survey_sec',600)),'--nice','10','--cpu'],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,universal_newlines=True).stdout
        q=re.sub(r'SURVEY, no proof, end: gate=\d+ row=\d+: no contract starts at the row \[\S+\]','all its exits fit (the other books are not there, so the run ends here)',q).replace(' as expected | diagnosis, no proof |','');print('\n'.join(l for l in q.split('\n') if l.strip() and not l.startswith('not as expected')),flush=True)
if __name__=='__main__':
    P=json.load(open(sys.argv[1]));what=sys.argv[2]
    if what=='build': build(P)
    elif what=='look': Chain(P).show()
    elif what=='quick': sys.exit(not quick([(b['name'],full(b['path'])) for b in P['books'] if not sys.argv[3:] or b['name'] in sys.argv[3:]],full(P['image'])))
    elif what=='survey': survey(P,sys.argv[3:])
    elif what in('run','rehearse'):
        X=full(P['out']);C=[c['name'] for c in json.load(open(X+'/x/cases.json'))];n=P.get('at_once',3);rest=[c for c in C if c not in('chain','more')];dry=what=='rehearse';BIN=BORDERS if dry else sys.argv[3];only=sys.argv[3 if dry else 4:];log='out-rehearse.txt' if dry else 'out.txt';steps=[only[i:i+n] for i in range(0,len(only),n)] if only else [[c for c in C if c in('chain','more')]]+[rest[i:i+n] for i in range(0,len(rest),n)];done=[]
        if [x for x in only if x not in C]: sys.exit('no such case: '+' '.join(x for x in only if x not in C)+'; there are '+' '.join(C))
        if not only: open(X+'/'+log,'w').close()
        for names in steps:
            q=subprocess.run(['python3',CHK,X,*names,'--cases',X+'/x/cases.json','--bin',BIN,'--mb',str(P.get('mb',2600)),'--sec',str(P.get('sec',1500)),'--nice','10','--cpu'],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,universal_newlines=True).stdout
            open(X+'/'+log,'a').write(q);done+=names;print(time.strftime('%H:%M:%S'),', '.join(names),'|',q.strip().split('\n')[-1][:200],flush=True)
            if not table(P,names,log): print('STOPPED: not as expected, %d cases not sent'%(sum(map(len,steps))-len(done)));sys.exit(1)
        print();sys.exit(not table(P,done,log))
    else: sys.exit(not table(P,sys.argv[3:]))
