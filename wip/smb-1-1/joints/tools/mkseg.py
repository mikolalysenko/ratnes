"""mkseg.py CONFIG.json OUT.rlft [PROMISES.json]: puts several member files into ONE segment table, as a chain with gates needs it. Private, never publish; proves nothing.
CONFIG: {"parts": [{"name": "way", "path": .., "promise": {"1": 1, ..}}, {"name": "s3", "path": .., "last": 527, "end": "end-s3.rlft"}]}
 last/end: the last member of a loading chain ran a whole step into `all states`; here it runs to 8057 instead and has to arrive in the end state, once with and once without a pending interrupt (two new members, NAME.end and NAME.endp).
Member 0 is `all states`; 0 of every part becomes this one. Members behind `last` are left out.
Promises: every member keeps its distance to its targets as in its own file (h_new(m) - h_new(t) = h_old(m) - h_old(t), which the checker accepted there), so a new promise at an end only moves everything that leads there: by the smallest move among the ends it can reach.
PROMISES: {"way:1": 632, "s3.end": 300, ..} = steps promised at the ends (default 1; the twin with a pending interrupt gets one less). Writes OUT.rlft and OUT.json (names -> numbers)."""
import sys,os,json,struct,collections
REC='<IBBHHBB14B6BIIHHIII';NONE=2**32-1
def parts(path):
    b=open(os.path.expanduser(path),'rb').read();h=struct.unpack_from('<4sHHIIIIIIIIII16s',b,0);assert h[0]==b'RLFT' and h[1]==3,path
    at=64+4*h[7];n=h[8];r0=at+56*n;t0=r0+4*h[9]
    # header: magic, version, flags, .., goals, members, facts, _, targets, prg length
    nt=h[11];return dict(b=b,h=h,goals=b[64:at],rec=[list(struct.unpack_from(REC,b,at+56*i)) for i in range(n)],ram=(r0,4*h[9]),to=list(struct.unpack_from('<%dI'%nt,b,t0)),pots=(t0+4*nt,len(b)))
def main():
    P=json.load(open(sys.argv[1]));out=sys.argv[2];want=json.load(open(sys.argv[3])) if len(sys.argv)>3 else {}
    recs=[];rams=[];tos=[];names={};pot=None;goals=None;facts=0;heads=None
    for k,p in enumerate(P['parts']):
        F=parts(p['path']);goals=goals or F['goals'];assert goals==F['goals'],'different goals';heads=heads or F['h'];size=(F['pots'][1]-F['pots'][0])//len(F['rec']);one=F['b'][F['pots'][0]:F['pots'][0]+size];assert F['b'][F['pots'][0]:F['pots'][1]]==one*len(F['rec']),'members with a potential';assert pot in(None,one);pot=one
        last=p.get('last',len(F['rec'])-1);base=len(recs)-(1 if k else 0);first=1 if k else 0;num=lambda t:0 if t==0 else t+base;tb=len(tos)
        for i in range(first,last+1):
            r=list(F['rec'][i]);kind=r[1]
            if kind in(1,2,3): a,n=r[32],r[30];r[32]=len(tos);tos+=[num(t) for t in F['to'][a:a+n]]
            elif kind==4: r[31],r[32]=num(r[31]),num(r[32])
            r[28]+=facts;r.append((p['name'],i));recs.append(r)
        rams.append(F['b'][F['ram'][0]:F['ram'][0]+F['ram'][1]]);facts+=F['ram'][1]//4
        for i in range(1,last+1): names['%s:%d'%(p['name'],i)]=i+base
        if 'end' in p:
            E=parts(p['end']);q=E['rec'][1];assert q[3]==0x8057 and q[21:26]==[1,2,0,0,2],q[21:26];a=E['ram'][0]+4*q[28];rams.append(E['b'][a:a+4*q[29]])
            for t,pend in (('.end',0),('.endp',1)):
                r=list(q);r[0]=1-pend;r[1]=1;r[23]=pend;r[28]=facts;r[30],r[31],r[32]=1,NONE,len(tos);tos.append(0);names[p['name']+t]=len(recs);r.append((p['name']+t,0));recs.append(r)
            facts+=q[29];r=recs[last+base];assert r[1]==1 and r[30]==1,'the last member has another form';r[1]=3;r[4]=0x8057;r[30],r[32]=2,len(tos);tos+=[names[p['name']+'.end'],names[p['name']+'.endp']]
    N=len(recs);ends={}
    for p in P['parts']:
        for i,v in p.get('ends',{}).items(): ends[names['%s:%s'%(p['name'],i)]]=want.get('%s:%s'%(p['name'],i),v)
        if 'end' in p: h=want.get(p['name']+'.end',1);ends[names[p['name']+'.end']]=h;ends[names[p['name']+'.endp']]=h-1
    back=collections.defaultdict(list)
    for i,r in enumerate(recs):
        t=tos[r[32]:r[32]+r[30]] if r[1] in(1,2,3) else [r[31],r[32]] if r[1]==4 else []
        if i in ends: continue
        for q in t:
            if q: back[q].append(i)
    move={e:h-recs[e][0] for e,h in ends.items()};todo=collections.deque(sorted(move,key=move.get))
    while todo:
        q=todo.popleft()
        for i in back[q]:
            if i not in move or move[q]<move[i]: move[i]=move[q];todo.append(i)
    # the first run of a loading chain said 24 for the way to the end with promise 1 or 0: the distances stay
    for i,m in move.items(): recs[i][0]+=m;assert recs[i][0]>=0,(i,recs[i][-1])
    n=len(goals)//4;hd=list(heads);hd[2:6]=[3,0,0,0];hd[7],hd[8],hd[9],hd[11]=n,N,facts,len(tos)      # flags and `all states` = member 0, as in way7
    with open(out,'wb') as f:
        f.write(struct.pack('<4sHHIIIIIIIIII16s',*hd)+goals+b''.join(struct.pack(REC,*r[:-1]) for r in recs))
        for r in rams: f.write(r)
        f.write(struct.pack('<%dI'%len(tos),*tos)+pot*N)
    json.dump({'names':names if len(names)<2000 else {k:v for k,v in names.items() if not k.startswith('way:') or int(k[4:])<200},'members':N,'ends':{str(e):h for e,h in ends.items()}},open(out[:-5]+'.json','w'))
    print('%s: %d members, %d facts, %d bytes; ends %d, moved %d'%(out.split('/')[-1],N,facts,os.path.getsize(out),len(ends),len(move)))
if __name__=='__main__': main()
