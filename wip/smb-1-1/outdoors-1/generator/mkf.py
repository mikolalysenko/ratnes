"""mkf.py IN.cfg OUT.cfg [split=0]: the config of piece O1 from one of coarse.py (cut=66): start row = row 0 of the gate file after the first step of play (page 0, interrupt not pending); map cells: the table comes from coarse.py o1=1 (w/tiles-o1.txt), the start row from w/start-map.txt; ends: pipe touched (000E = 03), dying (000E = 0B), below the picture (00B5 = 02-7F)"""
import sys,os
P='$WORK/gen/scouts/sub4k/wf/one-one-failures/proof/'
sys.dont_write_bytecode=True;sys.path.insert(0,P+'start')
import startcmp as C,gaterows as G
F=C.FULL;H='%064x';mk=lambda *v:sum(1<<x for x in v)
opt=dict(x.split('=',1) for x in sys.argv[3:]);L=[l for l in open(sys.argv[1]).read().split('\n') if l]
L=[('forget '+' '.join(w for w in l.split()[1:] if not 0x3F9<=int(w)<0x400)) if l.startswith('forget ') else l for l in L]      # the colour bytes are followed: the config of e83 forgets every store to them
DIG={c:mk(*range(0xB),0xFE,0xFF) for c in range(0x133,0x13A)}      # what waits to be added to the digits: one carry or borrow more than in e83, because the digits of score and coins (07DD-07F4) are 00-0F here (start/FACTS.md part 5)
L=[l for l in L if not(l.startswith('top ') and int(l.split()[1]) in DIG)]+['top %d '%c+H%z for c,z in DIG.items()]
M={int(l.split()[0],16):1<<int(l.split()[1],16) for l in open(P+'first/w/start-map.txt')}      # the map at loader 01/08/00 as the columns 0-23 leave it (RUN); the gate row of the start doesn't know the map cells yet
assert len(M)==416
T=[F]*2048
for l in L:
    if l.startswith('top '): w=l.split();T[int(w[1])]=int(w[2],16)
g=G.read(P+'start/rows/after-first-step-gate.rltj')[0];T0,_,_=C.cfg(P+'start/s0c.cfg');f={}
OLD={};OP={}      # the generator's own start row (as e83 had it): sets for Mario, timers, pictures
for l in L:
    if l.startswith('alsofirst 0 '): w=l.split();OLD[int(w[2])]=int(w[3],16)
    if l.startswith('alsopair 0 '): w=l.split();OP[int(w[2]),int(w[3])]={int(w[i]):int(w[i+1],16) for i in range(4,len(w)-1,2)}
EXACT=set(range(0x500,0x6A0))|{0x6A0,0x71F,0x720,0x721,0x74E,0xE7,0xE8}|set(range(0x725,0x739))|set(range(0x741,0x746))|set(range(0x6A1,0x6AE))|set(range(0x3F9,0x400))|set(range(0xF,0x15))|set(range(0x16,0x1C))|set(range(0x1E,0x24))|{0x739,0x73A,0x73B,0x6D3}|set(range(0x110,0x116))|set(range(0x12C,0x132))      # taken from the gate row; all others: gate row or the old start row (wide=1), so that his speed (009F) doesn't grow value by value round the waiting loop (e86, f1)
f1={}
for c in range(2048):
    v=g['f'].get(c,T0[c])&T0[c]
    if 0x3F9<=c<0x400: v=1      # colour bytes at loader 01/08/00: 00 [RUN, colsmap.txt]; the gate row doesn't know them yet
    if 0x500<=c<0x6A0: v=M[c]
    if 0x133<=c<0x13A: v=1      # nothing waits to be added to the digits between two steps (as in e83's start row); the gate row doesn't know it yet
    f[c]=v;f1[c]=v if c in EXACT else OLD.get(c,T[c])
f1[0x340]=1;f1[0xB5]=mk(0,1);f1[0xE]=mk(7,8,9,0xA,0xC)      # 06 (a life is lost) comes only after 0B or below the picture, and both end the piece
out=[];nk=0;CARRY=[]
for l in L:
    w=l.split(None,4)
    if w[0]=='class': nk+=1
    if w[0]=='carry': CARRY.append((int(w[1]),int(w[2])))
    if w[0] in('alsofirst','alsopair') and w[1]=='0': continue
    out.append(l)
own=[l for l in out if l.startswith('own ')]
if own and opt.get('own','1')=='1': out[out.index(own[0])]='own '+' '.join(map(str,sorted({int(x) for x in own[0].split()[1:]}|{c for c in range(2048) if T[c]!=F and not 0x100<=c<0x200})))
for n_,F_ in ((0,f),(1,f1))[:1 if opt.get('wide')=='0' else 2]:      # row 0: the gate row after the first step of play; row 1: Mario anywhere, his timers and pictures as wide as in e83 (else his speed and the timers grow value by value round the waiting loop)
    bad=[c for c in range(2048) if F_[c]&~T[c] and not 0x140<=c<0x200]
    print('start row %d, outside the table and cut:'%n_,' '.join('%03X{%s}'%(c,C.sh(F_[c]&~T[c])) for c in bad) or 'nothing')
    for c in range(2048):
        F_[c]&=T[c]
        if 0x140<=c<0x200: continue
        assert F_[c],'%03X has no value left'%c
        if F_[c]!=T[c]: out.append('alsofirst %d %d '%(n_,c)+H%F_[c])
    rel={(p,q):Q for p,q,Q in g['rel']} if n_==0 else OP
    for p,q in CARRY:
        Q=rel.get((p,q)) or {v:F_[q] for v in range(256)}
        out.append('alsopair %d %d %d '%(n_,p,q)+' '.join('%d %s'%(v,H%(Q.get(v,0)&F_[q])) for v in range(256) if F_[p]>>v&1 and Q.get(v,0)&F_[q]))
if opt.get('seed')=='1':      # start rows 2 to 11, for development only: Mario as in row 1, the loader at every state of the piece (one row for each phase and lap, the state as pairs with 06A0), so that the states need not come round the waiting loop one by one
    S={}
    for l in L:
        if l.startswith('strict '): w=l.split();S.setdefault(int(w[1]),{})[int(w[4])]={int(w[i]):int(w[i+1],16) for i in range(5,len(w)-1,2)}
    n_=2
    for lab in range(10):
        keys=[k for k in next(iter(S[lab].values())) if lab<5 or k>=16 or k<2 or k==2 and lab==8]
        F_=dict(f1);F_[0x6A0]=mk(*keys);ce=[c for c in S[lab] if c<2048]
        for c in ce:
            z=0
            for k in keys: z|=S[lab][c].get(k,F)
            F_[c]=z&T[c]
        for c in range(2048):
            if 0x140<=c<0x200: continue
            assert F_[c],(lab,'%03X has no value left'%c)
            if F_[c]!=T[c]: out.append('alsofirst %d %d '%(n_,c)+H%F_[c])
        for p,q in CARRY:
            if p==0x6A0 or p in S[lab] or q in S[lab]: continue
            Q=OP.get((p,q)) or {v:F_[q] for v in range(256)}
            out.append('alsopair %d %d %d '%(n_,p,q)+' '.join('%d %s'%(v,H%(Q.get(v,0)&F_[q])) for v in range(256) if F_[p]>>v&1 and Q.get(v,0)&F_[q]))
        for c in ce:
            if bin(F_[c]).count('1')>1: out.append('alsopair %d %d %d '%(n_,0x6A0,c)+' '.join('%d %s'%(k,H%(S[lab][c].get(k,F)&T[c])) for k in keys))
        n_+=1
def newclass(l):
    global nk
    out.append(l);nk+=1;return nk-1
MP=sorted({int(x) for l in out if l.startswith('mainpc ') for x in l.split()[1:]}|{int(l.split()[1]) for l in out if l.startswith('segment ')})
if opt.get('split','1')=='1':      # rows below the picture apart from the others, at the waiting loop only
    k=newclass('class 181 0 2 %s %s 32855 32855'%(H%mk(*range(2,0x80)),H%(F&~mk(*range(2,0x80)))));out.append('mainclass %d'%k);out.extend('skipk %d %d'%(p,k) for p in MP if p!=32855)
for s in ((14,mk(3)),(14,mk(0xB)),(181,mk(*range(2,0x80)))): out.append('endgate 32855 1 %d '%s[0]+H%s[1])
if opt.get('page','1')=='1':      # his height's page 00B5 exact in BFD7 (X = 00: Mario): both carries known (BFDC fraction, BFEB height) and the sign of his speed kept. Without it the new page is open at every step, he is "below the picture" from anywhere and a life is lost (000E = 06, B1B8)
    NEG_=mk(*range(0x80,0x100));k=newclass('class 159 0 2 %s %s %d %d'%(H%NEG_,H%(F&~NEG_),0xBFE4,0xBFF5));out.append('only %d 2049 %s'%(k,H%1));out+=['sharpif %d 1 2049 %s'%(p_,H%1) for p_ in (0xBFDC,0xBFEB)]
if opt.get('page0','cut')=='cut': out.append('assumeif %d 181 '%0xBFF5+H%(((1<<256)-1)&~mk(0xFF))+' 159 '+H%mk(*range(0x80,0x100)))      # named assumption: he never rises more than a page above the picture (true: 80 pixels at most; outdoor lane has the sum that shows it)
open(sys.argv[2],'w').write('\n'.join(out)+'\n');print(sys.argv[2],len(out),'lines,',nk,'classes')
