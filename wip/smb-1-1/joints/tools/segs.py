"""segs.py: several member files as ONE segment table for a chain with gates. Private, never publish; proves nothing.
CONFIG "parts": [{"name": "cut", "path": .., "last": 2, "map": {"3": "way:1", "4": "way:2"}}, {"name": "way", "path": .., "ends": ["1:10", ..]}, {"name": "s3", "path": .., "last": 527, "end": "end-s3.rlft"}]
 name:number is member number of that file. last: members behind it are left out. map: a target that is another part's member. ends "a:b": a is an end where books take over, b its twin with the interrupt pending.
 end: the last member of a loading chain ran a whole step into `all states`; here it runs to 8057 and has to arrive in the end state (new members NAME.end, NAME.endp).
Member 0 is `all states` for all parts; the last member, "plain", is a started one with promise 0: plain end of a book's exit.
Promises: a member keeps the distances to its targets that its own file had (accepted there), so new promises at the ends only move it: by the smallest move among the ends it can reach; `all states` counts as an end that can't move."""
import sys,os,json,struct,collections
REC='<IBBHHBB14B6BIIHHIII';NONE=2**32-1
def opened(path):
    b=open(os.path.expanduser(path),'rb').read();h=struct.unpack_from('<4sHHIIIIIIIIII16s',b,0);assert h[0]==b'RLFT' and h[1]==3,path
    at=64+4*h[7];n=h[8];r0=at+56*n;t0=r0+4*h[9];return dict(b=b,h=h,goals=b[64:at],rec=[list(struct.unpack_from(REC,b,at+56*i)) for i in range(n)],ram=(r0,4*h[9]),to=list(struct.unpack_from('<%dI'%h[11],b,t0)),pots=(t0+4*h[11],len(b)))
def opened_less(path,less):
    """the file with fewer known bits: less = {cell hex: mask of the bits that stay known}. A member that knows less is a stronger claim; the checker has to accept it anew."""
    F=opened(path)
    if not less: return F
    more={c:tuple(int(z,16) for z in v.split('/')) for q,v in less.items() if q[0]=='+' for a,b in [(q[1:].split('-')*2)[:2]] for c in range(int(a,16),int(b,16)+1)};less={q:v for q,v in less.items() if q[0]!='+'}      # '+757': '00/FF' = one fact more in every member: the file then asks it at its start and hands it on
    m={int(c,16):int(v,16) for q,v in less.items() if '@' not in q for a,b in [(q.split('-')*2)[:2]] for c in ['%X'%z for z in range(int(a,16),int(b,16)+1)]};b=F['b'];a0=F['ram'][0];out=[];n=0;seen={}
    for r in F['rec']:
        f=tuple((c,v&k,w&k) for c,v,w in struct.iter_unpack('<HBB',b[a0+4*r[28]:a0+4*(r[28]+r[29])]) for k in [m.get(c,255)] if w&k)
        if more and r is not F['rec'][0]:      # member 0 is `all states`
            g={c:(v,w) for c,v,w in f}
            for c,(v,w) in more.items(): z=g.get(c,(0,0));assert (z[0]^v)&z[1]&w==0,(path,'%04X'%c,z,(v,w));g[c]=(z[0]|v,z[1]|w)
            f=tuple((c,)+g[c] for c in sorted(g))
        if f not in seen: seen[f]=n;n+=len(f);out.append(b''.join(struct.pack('<HBB',*z) for z in f))
        r[28],r[29]=seen[f],len(f)
        for q,v in less.items():      # a register that holds such a byte at this address: 'A@F2D0'
            if '@' in q and r[3]==int(q.split('@')[1],16): k=8+2*'AXYSP'.index(q[0]);r[k]&=int(v,16);r[k-1]&=r[k]
    q=b''.join(out);F['b']=b+q;F['ram']=(len(b),len(q));return F
class Segs:
    def __init__(s,parts):
        s.recs=[];s.rams=[];s.tos=[];s.names={};s.first={};s.ends={};s.facts=0;pot=goals=head=None;late=[]
        for k,p in enumerate(parts):
            F=opened_less(p['path'],p.get('less'));goals=goals or F['goals'];assert goals==F['goals'];size=(F['pots'][1]-F['pots'][0])//len(F['rec']);one=F['b'][F['pots'][0]:F['pots'][0]+size];assert F['b'][F['pots'][0]:F['pots'][1]]==one*len(F['rec']) and pot in(None,one),'members with a potential';pot=one
            if head is None: head=list(F['h'])
            last=p.get('last',len(F['rec'])-1);base=len(s.recs)-(1 if k else 0);m=p.get('map',{});nm=p['name'];s.first[nm]=(base,last)
            def num(t,where):
                if str(t) in m: late.append((where,m[str(t)]));return 0
                if t>last and 'end' in p: return 0        # only the last member, which gets new targets below
                assert t<=last,(nm,t);return 0 if t==0 else t+base
            for i in range(1 if k else 0,last+1):
                r=list(F['rec'][i]);j=len(s.recs)
                if r[1] in(1,2,3): a,n=r[32],r[30];r[32]=len(s.tos);[s.tos.append(num(F['to'][a+q],('to',len(s.tos)))) for q in range(n)]
                elif r[1]==4: r[31],r[32]=num(r[31],('rec',j,31)),num(r[32],('rec',j,32))
                r[28]+=s.facts;s.recs.append(r)
            s.rams.append(F['b'][F['ram'][0]:F['ram'][0]+F['ram'][1]]);s.facts+=F['ram'][1]//4
            for e in p.get('ends',[]): a,b=e.split(':');s.ends[s.num(nm+':'+a)]=s.num(nm+':'+b)
            if 'end' in p: a=s.state(p['end'],1,nm+'.end',0,1,p.get('less'));b=s.state(p['end'],1,nm+'.endp',1,0,p.get('less'));s.ends[a]=b;r=s.recs[last+base];assert r[1]==1 and r[30]==1;r[1]=3;r[4]=0x8057;r[30],r[32]=2,len(s.tos);s.tos+=[a,b]
        for w,t in late:
            if w[0]=='to': s.tos[w[1]]=s.num(t)
            else: s.recs[w[1]][w[2]]=s.num(t)
        s.pot,s.goals,s.head=pot,goals,head;s.old=[r[0] for r in s.recs]
    def num(s,n):
        if n in s.names: return s.names[n]
        a,i=n.split(':');base,last=s.first[a];assert 0<int(i)<=last,n;return int(i)+base
    def state(s,path,i,name,pend,h,less=None):
        """member i of another small file as an end of its own, run for one step"""
        E=opened_less(path,less);q=E['rec'][i];assert q[3]==0x8057 and q[21:26]==[1,2,0,0,2];a=E['ram'][0]+4*q[28];s.rams.append(E['b'][a:a+4*q[29]]);r=list(q);r[0]=h;r[1]=1;r[23]=pend;r[28]=s.facts;s.facts+=q[29];r[30],r[31],r[32]=1,NONE,len(s.tos);s.tos.append(0);s.names[name]=len(s.recs);s.recs.append(r);return s.names[name]
    def plain(s,path,i=2):
        """a started member without any facts, promise 0"""
        r=list(opened(path)['rec'][i]);assert r[0]==0 and r[6]==1 and r[29]==0 and r[2]==0,r;r[28]=0
        if r[1] in(1,2,3): r[32]=len(s.tos);s.tos+=[0]*r[30]
        s.names['plain']=len(s.recs);s.recs.append(r);s.old.append(0);return s.names['plain']
    def targets(s,i): r=s.recs[i];return s.tos[r[32]:r[32]+r[30]] if r[1] in(1,2,3) else [r[31],r[32]] if r[1]==4 else []
    def back(s):
        s.into=collections.defaultdict(list);twins=set(s.ends)|set(s.ends.values())
        for i in range(len(s.recs)):
            if i not in twins:
                for q in s.targets(i): s.into[q].append(i)
    def move(s,h):
        """h: {end: steps}; the new promise of every member that reaches an end"""
        mv={0:0}
        for e,p in s.ends.items(): mv[e]=mv[p]=h[e]-s.old[e]
        todo=collections.deque(sorted(mv,key=mv.get))
        while todo:
            q=todo.popleft()
            for i in s.into[q]:
                if i not in mv or mv[q]<mv[i]: mv[i]=mv[q];todo.append(i)
        return mv
    def write(s,out,h):
        mv=s.move(h);R=[list(r) for r in s.recs]
        for i,m in mv.items():
            if i: R[i][0]=s.old[i]+m;assert R[i][0]>=0,(i,m)
        hd=list(s.head);hd[2:6]=[3,0,0,0];hd[7],hd[8],hd[9],hd[11]=len(s.goals)//4,len(R),s.facts,len(s.tos)
        with open(out,'wb') as f:
            f.write(struct.pack('<4sHHIIIIIIIIII16s',*hd)+s.goals+b''.join(struct.pack(REC,*r) for r in R))
            for r in s.rams: f.write(r)
            f.write(struct.pack('<%dI'%len(s.tos),*s.tos)+s.pot*len(R))
        return len(R),os.path.getsize(out)
