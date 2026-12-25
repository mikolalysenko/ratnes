"""mkp.py IN.cfg OUT.cfg part=a|b|c [seed=1]: start rows and ends for one piece of O1 (coarse.py part=..). For development the start is wide: Mario standing on any platform or in the air, no enemy yet (they load by themselves), the loader at the first state of the piece (seed=1: at every state, one row for each phase); the real start rows come from the gate file of the piece before (BWFROM=NAME-gate.rltj BWSTARTROWS=1)"""
import sys
F=(1<<256)-1;H='%064x';mk=lambda *v:sum(1<<x for x in v);vals=lambda m:[v for v in range(256) if m>>v&1]
opt=dict(x.split('=',1) for x in sys.argv[3:]);P=opt['part'];L=[l for l in open(sys.argv[1]).read().split('\n') if l]
L=[('forget '+' '.join(w for w in l.split()[1:] if not 0x3F9<=int(w)<0x400)) if l.startswith('forget ') else l for l in L]      # the colour bytes are followed
DIG={c:mk(*range(0xB),0xFE,0xFF) for c in range(0x133,0x13A)}      # what waits to be added to the digits (see mkf.py)
L=[l for l in L if not(l.startswith('top ') and int(l.split()[1]) in DIG)]+['top %d '%c+H%z for c,z in DIG.items()]
TOP2={0x75B:1,0x759:mk(0,1),0x779:mk(*range(0,256,2)),0x6DE:mk(0,0x30)}      # 06DE: the counter of the sinking, 30 at the touch (joining lane, 02:22)
#      # what the loading behind the pipe needs in the ways out (joining lane, 25 December 01:40): 075B = 00 (05 only after a start on page 5), 0779 even; 0759 = 01 only together with 000E = 0B (B7A0, time up; joining lane, 01:39)
L=[l for l in L if not(l.startswith('top ') and int(l.split()[1]) in TOP2)]+['top %d '%c+H%z for c,z in TOP2.items()]
T=[F]*2048;OLD={};S={};CARRY=[];CAN={};out=[];nk=0
for l in L:
    w=l.split()
    if w[0]=='top': T[int(w[1])]=int(w[2],16)
    elif w[0]=='class': nk+=1
    elif w[0]=='carry': CARRY.append((int(w[1]),int(w[2])))
    elif w[0]=='canon': CAN.setdefault((int(w[1]),int(w[2])),[]).append({int(w[i]):int(w[i+1],16) for i in range(3,len(w)-1,2)})
    elif w[0]=='strict': S.setdefault(int(w[1]),{})[int(w[4])]={int(w[i]):int(w[i+1],16) for i in range(5,len(w)-1,2)}
    elif w[0]=='alsofirst' and w[1]=='0': OLD[int(w[2])]=int(w[3],16)
    if w[0] in('alsofirst','alsopair') and w[1]=='0': continue
    out.append(l)
own=[l for l in out if l.startswith('own ')]
out[out.index(own[0])]='own '+' '.join(map(str,sorted({int(x) for x in own[0].split()[1:]}|{c for c in range(2048) if T[c]!=F and not 0x100<=c<0x200})))
sys.path.insert(0,'$WORK/gen/scouts/sub4k/wf/one-one-failures/proof/first/w');sys.dont_write_bytecode=True;import coltiles;PLO,PHI=coltiles.PIECES[P]
GATE=coltiles.state(PHI)[2:]      # 06A0 and label of the state where the piece ends: never a start row (c1: a start row isn't split by the gate's class and ran on behind the end)
START=coltiles.state(PLO)[2:]      # 06A0 and label (phases (3)(2,7)(1,6)(0,4)(5,8)) of the piece's first loader state
R=lambda a,b:mk(*range(a,b+1))
BASE={c:OLD.get(c,T[c])&T[c] for c in range(2048)}
BASE.update({c:1 for c in (*range(0xF,0x15),0x26,0x27,0x3EC,0x3ED,0x747,0x70B,0x70D,0x340,0x300,0x301,*range(0x12C,0x132),*range(0x133,0x13A),0x784)})
BASE.update({0xE:1<<8,0xB5:2,0x759:1,0x6DE:1,0x739:mk(3,5,7)&T[0x739],0x73B:mk(0,1),0x9F:1,0x433:T[0x433],0x416:F,0x709:T[0x709]&~1,0x70A:T[0x70A]&~1,0x791:1,0x79E:T[0x79E],0x3E4:T[0x3E4],0x3E5:T[0x3E5],0x3E6:T[0x3E6],0x3E7:T[0x3E7],0x3E8:T[0x3E8],0x3E9:T[0x3E9]})
BASE.update({c:T[c] for c in range(0x500,0x6A0)})
for X in CAN.get((0x6D,0x86),[])[1:2]:      # his place: anywhere in the picture, one pixel more at both ends (second common form, coarse.py cam=1)
    BASE[0x6D]=mk(*X);BASE[0x86]=0
    for z in X.values(): BASE[0x86]|=z
def camera(f,o):      # the camera cells at loader state o, end of a step (coltiles.cam): between them a slack of at most `more` (2 at phase 7), which the limits see from the sets alone
    c,more=coltiles.cam(o);z=[c+i for i in range(more+1)];f=dict(f)
    f[0x71A]=mk(*{v>>8 for v in z});f[0x71C]=mk(*{v&255 for v in z});f[0x71B]=mk(*{(v+255)>>8 for v in z});f[0x71D]=mk(*{(v+255)&255 for v in z});f[0x73D]=mk(*range(more+1));f[0x57]=(mk(*range(0x29))|mk(*range(0xD8,0x100)))
    return f
CAMON=T[0x73D]!=F
GROUND={0xCE:mk(*range(0,0xC0,16)),0x1D:1,0x9F:1,0x433:1}
AIR={0xCE:R(0,0xAF),0x1D:mk(1,2),0x9F:R(0xFB,0xFF)|R(0,4)}
n_=0
def add(f,what):
    global n_
    f=dict(f)
    for c in range(2048):
        if 0x140<=c<0x200: continue
        f[c]&=T[c];assert f[c],(what,'%03X has no value left'%c)
        if f[c]!=T[c]: out.append('alsofirst %d %d '%(n_,c)+H%f[c])
    for p,q in CARRY:
        if p==0x6A0: continue
        C=(CAN.get((p,q)) or [{v:F for v in range(256)}])
        if p==0x6D: C=C[1:]      # his place between two steps: the second form (coarse.py, `low`)
        for X in C:      # the first common form that leaves something for every value
            Q={v:X.get(v,0)&f[q] for v in vals(f[p])}
            if all(Q.values()) : break
        else: raise SystemExit('%s: no common form of the pair %03X %03X fits'%(what,p,q))
        out.append('alsopair %d %d %d '%(n_,p,q)+' '.join('%d %s'%(v,H%z) for v,z in sorted(Q.items())))
    n_+=1
def loader(f,lab,keys):
    f=dict(f);f[0x6A0]=mk(*keys);pr=[]
    for c,Q in S[lab].items():
        z=0
        for k in keys: z|=Q[k]
        f[c]=z&T[c];assert f[c],(lab,hex(c))
        if len(keys)>1 and bin(f[c]).count('1')>1: pr.append((c,{k:Q[k]&T[c] for k in keys}))
    return f,pr
k0,l0=START
for m_,W in (('ground',GROUND),('air',AIR)):
    f,pr=loader({**BASE,**W},l0,[k0]);add(camera(f,PLO) if CAMON else f,m_)
if opt.get('seed')=='1':
    for lab in S:
        for m_,W in (('ground',GROUND),('air',AIR)):
            f,pr=loader({**BASE,**W},lab,[k_ for k_ in sorted(next(iter(S[lab].values()))) if (k_,lab)!=GATE]);add(f,m_+' label %d'%lab)
            for c,Q in pr: out.append('alsopair %d %d %d '%(n_-1,0x6A0,c)+' '.join('%d %s'%(k,H%z) for k,z in sorted(Q.items())))
if opt.get('pend','1')=='1' and not any(l.startswith('alsowait') for l in out): out+=['beginpe 1','alsowait'] if opt.get('wait')=='1' else []
def newclass(l):
    global nk
    out.append(l);nk+=1;return nk-1
MP=sorted({int(x) for l in out if l.startswith('mainpc ') for x in l.split()[1:]}|{int(l.split()[1]) for l in out if l.startswith('segment ')})
k=newclass('class 181 0 2 %s %s 32855 32855'%(H%mk(*range(2,0x80)),H%(F&~mk(*range(2,0x80)))));out.append('mainclass %d'%k);out.extend('skipk %d %d'%(p,k) for p in MP if p!=32855)
for s in ((14,mk(3)),(14,mk(0xB)),(181,mk(*range(2,0x80)))): out.append('endgate 32855 1 %d '%s[0]+H%s[1])
i=[i for i,l in enumerate(out) if l.startswith('class 7 1 0 58157')]      # must stay the last class line: its number is used nowhere
open(sys.argv[2],'w').write('\n'.join(out)+'\n');print(sys.argv[2],len(out),'lines,',nk,'classes,',n_,'start rows')
