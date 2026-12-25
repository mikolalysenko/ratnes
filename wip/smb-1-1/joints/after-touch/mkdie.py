"""mkdie.py BASE.cfg LANE-frames.rltj OUT.cfg K|F [key=value ..]: dying (K) or falling (F) from the first step on, WITH the loader still at work, until 0772 = 00. Made from the falling lane's dgen.py (its classes, limit "rise" and price for his height); new: BASE is an outdoor config with the real loader and the limits on the lists (f7, p6), its loader stays as it is, and the start rows are the ways out of the outdoor book (as in sink/sink.py), put together by the loader's place.
opts: plant=1 the start rows get what the touch writes (009F = FC, 0057 = 00, 001D = 01, 0747 = FF, 0756 = 00 [READ D92C-D963]) where the outdoor book doesn't say it (stand-ins only); dlist=1 the falling lane's own versions of the point routines (for a base without the limit on 0300; with another lane's limit they break it, since his rules name 8F11's own contract); keepcut=1 keeps the base's own assumptions (trials only); laps=1-16 loader pages of the start rows; top=CELL:SET;.. more table lines
Changes only settings; proves nothing. Private."""
import sys
G_='$WORK/';sys.path[:0]=[G_+'joint',G_+'fall/g']
import cls,collections
from fit import value_sets,text
from join import Piece
a,LANE,b,MODE=sys.argv[1:5];opt=dict(x.split('=',1) for x in sys.argv[5:]);H='%064x';FULL=(1<<256)-1
def cells(s): return [c for w in s.split(',') if w for c in range(int(w.split('-')[0],16),int(w.split('-')[-1],16)+1)]
def S(s): return sum(1<<x for x in cells(s))
FK=MODE=='F';PRICE=opt.get('price','1')=='1'
INNER=(0xB329,0xB36D,0xB376,0xB3AC,0xB3CF,0xB450,0xBCED,0xBD9B,0xBE02,0xBF4D,0xBFAD,0xBFD7,0xC047,0xC8E0,0xD853,0xD931,0xDC64)
MAINM=(0x8212,0xAEDC,0xAEEA,0xAF01,0xB04A,0xB069,0xB0E6,0xB0E9,0xB1E5,0xB213,0xB233,0xB245,0xB269,0xB273,0xB27D,0xB74F,0xBC85)
WMARIO=set(INNER)|set(MAINM);WE={0xC047,0xC8E0,0xD853,0xD931,0xDC64}
# table of D
D={0x752:'0',0x757:'0-1',0x7A2:'0',0x7FC:'0',0x7FD:'0',0x772:'0,3',0x770:'1,3',0x139:'0-9,FF'}
D.update({0x133:'0-1,FF',**{c:'0-9,FF' for c in range(0x134,0x13A)},**{c:'0-F' for c in range(0x7DD,0x7F5)},0x7F8:'0-9',0x7F9:'0-9',0x7FA:'0-9',0x779:','.join('%X'%v for v in range(0,256,2)),0x398:'0,2-FF',**{c:'0-FF' for c in (0x74C,0x74D,0x75D,0x764,0x777,0x7A3,0x7A4,0x7A5,0x7A6,*range(0x7D7,0x7DD))}})      # bytes that nobody writes run through all pieces (proof/joint/BORDERS.md A)
#      # digits: O's own sets (coarse.py FORCE); the way back asks 07DD-07F4 without high half
if FK: D.update({0x723:'1',0xB5:'2-80',0x9F:'0-5',0xE:'0,6,8-A,C'})
else: D.update({0xB5:'0-80,FF',0x9F:'0-4,FC-FF',0xE:'0,6,B',0x57:'0',0x6FF:'0',0x3A1:'0',0x756:'0',0x1D:'0-1'})
D.update({int(x.split(':')[0],16):x.split(':')[1] for x in opt.get('top','').split(';') if x})
out=[];pairs=[];k=-1
for l in open(a):
    l=l.rstrip('\n');w=l.split()
    if not w: continue
    if w[0] in('assume','cutto') and opt.get('keepcut')=='1': out.append(l);continue      # a base that isn't clean itself (f7, p6): only for trials
    if w[0] in('endbits','assume','assumeif','cutto','stub','endat','endgate','alsofirst','alsopair','alsofam','alsocap','alsowait','beginpe','pleak','known','pwidest','price','pay','bondto','endkeep','frames','widen'): continue
    if w[0]=='top' and int(w[1]) in D: continue
    if w[0]=='sharpif' and int(w[1])==0xBFEB: continue      # the outdoor lane's own line for the carry of his height: with it the sum itself (A) is no longer known at BFED, so 00CE says all values beside both carries and the page can't follow; the classes below (as in dgen.py) do it exactly
    if w[0]=='edrop' and int(w[1]) in WMARIO: l=' '.join([w[0],w[1]]+[x for x in w[2:] if x not in('159','181','206','29','1075','1801','1802')])
    if w[0]=='class': k+=1
    out.append(l)
nk=k+1
def newclass(l):
    global nk
    out.append(l);nk+=1;return nk-1
for c,s in D.items(): out.append('top %d '%c+H%S(s))
out+=['pwidest 1000000','known 1887 0 255','own '+' '.join(map(str,D))]
olds=[x for l in out if l.startswith('mainclass') for x in l.split()[1:]]
PLAY=H%S('3');X0=H%1
# main rows apart: 000E = 06 | 0B | rest; used up; what the restart needs exact
K14=newclass('class 14 0 3 %s %s %s'%(H%S('6'),H%S('B'),H%(FULL&~S('6,B'))));out.append('only %d 1906 %s'%(K14,PLAY))
KB=newclass('class 181 0 %d %s'%((3,' '.join(H%x for x in(S('2-2F'),S('30-7F'),FULL&~S('2-7F')))) if FK else (5,' '.join(H%x for x in(S('0,FF'),2,S('2-2F'),S('30-7F'),S('80-FE'))))));out.append('only %d 1906 %s'%(KB,PLAY))      # page 80 apart: an end only counts for a row that lies inside it as a whole
M=[K14,KB]
if not FK:
    KN=newclass('class 159 0 2 %s %s'%(H%S('80-FF'),H%S('0-7F')));out+=['only %d 14 %s'%(KN,H%S('B')),'only %d 1906 %s'%(KN,PLAY)];M.append(KN)
    KS=newclass('class 1863 0 2 %s %s'%(H%S('F0-FF'),H%S('0-EF')));out+=['only %d 14 %s'%(KS,H%S('B')),'only %d 1906 %s'%(KS,PLAY)];M.append(KS)      # he stands still (0747 = FF-F0) apart from moving, with the two sets of `widen`: 2 rounds a row instead of 255
out.append('mainclass '+' '.join(map(str,M)));KR=[]
for c in (0x751,0x75B,0x762): q=newclass('class %d 1 0'%c);out+=['only %d 1906 %s'%(q,X0),'mainclass %d'%q];KR.append(q)
out.append('track %d %d %d %d %d'%(0x751,0x75B,0x762,0x752,0x757))
# his falling speed with its fraction and force
for q in(0x433,0x70A):
    if q==0x70A and not FK: continue
    F_=[{**{v:FULL for v in(*range(0xFB,0x100),*range(4))},4:S('0-7F') if q==0x433 else FULL,5:S('0-F') if q==0x433 else S('90')},{v:FULL for v in range(256)}]
    out+=['carry 159 %d'%q,'track 159 %d'%q]+['canon 159 %d '%q+' '.join('%d %s'%(v,H%m) for v,m in sorted(R.items())) for R in F_]
out.append('keep 159 '+' '.join(map(str,sorted(WMARIO|{0x8057,0x9131}))))
for p in(14,1760,1849): out.append('keep %d %s'%(p,' '.join(str(int(t,16)) for t in open(G_+'fall/g/routines.txt').read().split())))      # as soon as one line `keep` exists, every carried pair needs one
F4=S('4');F5=S('5-7F');f9=(H%S('90'),H%(FULL&~S('90')));K5S=(H%F4,H%F5,H%(FULL&~F4&~F5))
q=newclass('class 159 0 3 %s %s %s'%K5S+' %d %d'*4%(0xB36D,0xB375,0xB376,0xB3AB,0xB3AC,0xB3C6,0xBF4D,0xBF62))
for p in(0xB36D,0xB376,0xB3AC,0xBF4D): out.append('variant %d %d'%(p,q))
q=newclass('class 159 0 3 %s %s %s'%K5S+' %d %d'*2%(0xBFAD,0xBFB3,0xBFD7,0xC018));out.append('only %d 2049 %s'%(q,X0))
for p in(0xBFAD,0xBFD7): out.append('variant %d %d'%(p,q))
q=newclass('class 1802 0 2 %s %s %d %d %d %d'%(f9+(0xB36D,0xB375,0xB378,0xB3AB)));out.append('variant %d %d'%(0xB36D,q))
q=newclass('class 1801 0 2 %s %s %d %d %d %d'%(f9+(0xB3AC,0xB3C6,0xBF4D,0xBF62)))
for p in(0xB3AC,0xBF4D): out.append('variant %d %d'%(p,q))
q=newclass('class 0 0 2 %s %s %d %d %d %d'%(f9+(0xBFAD,0xBFB3,0xBFD7,0xC002)))
for p in(0xBFAD,0xBFD7): out.append('variant %d %d'%(p,q))
q=newclass('class 1075 0 3 %s %s %s %d %d'%(H%S('0-F'),H%S('70-7F'),H%(FULL&~S('0-F,70-7F')),0xBFE4,0xC002));out+=['only %d 2049 %s'%(q,X0),'only %d 159 %s'%(q,H%S('4,5'))]
q=newclass('class 159 0 2 %s %s %d %d'%(H%S('80-FF'),H%S('0-7F'),0xBFE9,0xC002));out.append('only %d 2049 %s'%(q,X0))
# where he is: 03D0 (how much of him is outside the picture) needs his page exact
q=newclass('class 181 1 0 %d %d'%(0xF245,0xF249));out.append('only %d 2049 %s'%(q,X0))
q=newclass('class 2050 1 0 %d %d'%(0xF23D,0xF26A));out.append('only %d 4 %s'%(q,X0))      # lower and upper edge (Y = 01, 00) stay apart
q=newclass('class 2048 1 0 %d %d'%(0xF249,0xF255));out.append('only %d 4 %s'%(q,X0))      # and the difference itself up to the two comparisons (0004 = 00: the test is for Mario)
q=newclass('class 2049 1 0 %d %d'%(0x8F9E,0x8FBB));out.append('variant %d %d'%(0x8F9E,q));newclass('class 2050 1 0 %d %d'%(0x8FA0,0x8FBB))      # the comparison with the top score: both counters exact (as in O)
# list 1 is emptied in every step, so its length 0300 is at most 6 x 14 (one award for each place) + 2 x 10 (put-backs) + 7 (colours). For that the routines that write an award need a version for each place (0008), or the length after place 5 goes back to place 0
if opt.get('dlist')=='1': out.append('inline %d'%0x8F11)      # called once and run into once by 8F06: one version for both would add its own result again and again
for p in(0xBC27,0xBC30,0xBC36,0x8F06,0x8F5F) if opt.get('dlist')=='1' else (): q=newclass('class 8 1 0 %d %d'%(p,p));out+=['only %d 1906 %s'%(q,PLAY),'variant %d %d'%(p,q)]
mp=sorted({int(x) for l in out if l.startswith('mainpc') for x in l.split()[1:]})
for p in mp:
    if p not in MAINM: out.append('skipk %d %s'%(p,' '.join(map(str,M))))
    if p not in(0x8212,0xAEDC): out.append('skipk %d %s'%(p,' '.join(map(str,KR))))
out.append('mainpc '+' '.join(map(str,INNER+(0xB855,))))
for p in INNER+(0xB855,): out.append('skipk %d %s'%(p,' '.join([x for x in olds if x!='75' or p not in WE]+list(map(str,KR+([] if p!=0xB855 else M))))))
out=[' '.join([x for i,x in enumerate(l.split()) if i<5 or x!='75']+list(map(str,KR))) if l.startswith('segment %d '%0xAF01) else l+' '+' '.join(map(str,M+KR)) if l.startswith('segment ') else l for l in out]
out.append('widen 159 6 '+' '.join(H%x for x in(S('FC'),S('0-3'),S('0-5'),S('4'),S('0-5,FB-FF'),FULL)))
out.append('widen 1863 %s'%' '.join(['3',H%1,H%S('0-EF'),H%S('F0-FF')]) if not FK else 'widen 1863 4 %s %s %s %s'%(H%1,H%S('C0-FF'),H%S('0,C0-FF'),H%FULL));out.append('widen 1927 2 %s %s'%(H%S('1-18'),H%S('0-18')));out.append('widen 1924 1 %s'%(H%S('0-10')))
out.append('widen 181 3 %s %s %s'%(H%S('2-2F'),H%S('30-7F'),H%S('0,FF')));out.append('widen 206 1 '+H%FULL)
if PRICE:
    # 4 a line = 1024 a page, as in joint/dying.py (he falls at most 6 lines a step)
    P5=lambda v:(0 if v<2 else 1024*(v-2) if v<6 else 4096 if v<0x30 else 4096+1024*(min(v,0x80)-0x2F)) if FK else 0 if v==255 else 1024*(v+1) if v<4 else 5120 if v<0x30 else 5120+1024*(min(v,0x80)-0x2F)
    out+=['price 181 '+' '.join(str(P5(v)) for v in range(256)),'price 206 '+' '.join(str(4*v) for v in range(256)),'pay 24']
    for c,x,y in((2048,0xBFEB,0xBFEB),(206,0xBFEB,0xBFED),(181,0xBFEF,0xBFF3),(2048,0xBFF3,0xBFF3)): q=newclass('class %d 1 0 %d %d'%(c,x,y));out.append('only %d 2049 %s'%(q,X0))
out+=['sharpif %d 1 2049 %s'%(p,X0) for p in(0xBFDC,0xF241)]      # the carry of the height's fraction, and of 'height above the lower edge', known
if not FK:      # the limit "rise": 65536 for each page above 01, 256 x (255 - 00CE), 43 x 256 x (pixels a step upwards), 43 x (255 - 0433); it never grows while he rises with the force 28
    fB=[0]*256;fB[0]=65536;fB[0xFF]=131072
    for v in range(0x80,0xFF): fB[v]=196608
    fC=[256*(255-v) for v in range(256)];fV=[43*256*(256-v) if v>=0xFB else 43*256*5 if v>=0x80 else 0 for v in range(256)];fQ=[43*(255-v) for v in range(256)]
    for f in([0]*256,fB,fC,fV,fQ): out.append('pfn '+' '.join(map(str,f)))
    for n,t,src in(('rise',(1,2,3,4,0),(0,1,2,3,-1)),('riseH',(1,0,3,4,2),(0,1)),('riseQ',(1,2,3,0,4),(0,2)),('riseV',(1,2,0,4,3),(0,3))): out.append('psum %s 5 1 '%n+' '.join('%d %d'%x for x in zip((181,206,159,1075,2048),t))+' %d '%len(src)+' '.join(map(str,src))+' 14 '+H%S('B'))
    out+=['pat 0 32768 65529','pat 1 %d %d'%(0xBFED,0xBFED),'pat 2 %d %d'%(0xBFFB,0xBFFB),'pat 3 %d %d'%(0xC002,0xC002),'pcarry '+' '.join(map(str,sorted(WMARIO|{0xB855})))]
    out.append('pfirst 0 %d'%(65536+65280+44032+10965))      # what the sets of the start row allow at most: page 00, height 00, speed FC, fraction 00
    B_=[0,0x10,0x20]+list(range(0x28,0x100,0x10))+[0x100]
    for q in(newclass('class 0 1 0 %d %d'%(0xBFE4,0xC002)),newclass('class 1075 0 %d '%(len(B_)-1)+' '.join(H%S('%X-%X'%(x,y-1)) for x,y in zip(B_,B_[1:]))+' %d %d'%(0xBFE4,0xC002))): out+=['only %d 2049 %s'%(q,X0),'only %d 159 %s'%(q,H%S('80-FF'))]
# start rows: the ways out of the outdoor book, those with the same loader place put together
top={};H64=lambda m:'%064x'%m
for l in out:
    if l.startswith('top '): w=l.split();top[int(w[1])]=int(w[2],16)
fams=[l.split()[2] for l in out if l.startswith('famdef ')];carried={(int(l.split()[1]),int(l.split()[2])) for l in out if l.startswith('carry ')}
P=Piece(0,'lane',LANE);B=P.B;G=collections.OrderedDict();n=0;lo,hi=(int(x) for x in opt.get('laps','1-16').split('-'));pages=sum(1<<v for v in range(lo,hi+1))
PLANT={0x9F:S('FC'),0x57:1,0x1D:2,0x747:S('FF'),0x756:1} if opt.get('plant')=='1' and not FK else {}
for i,r,XX,to in P.bonds:
    for x,t in zip(XX,to):
        if t>=2**31 or x.st.flags[2]: continue
        V=value_sets(B,x)
        if not V[0x725]&pages or (V[0xB5]&~S('2-7F') if FK else V[0xE]!=1<<0xB or V[0xB5]&~S('0-1')): continue
        if FK and V[0xE]&~S('7-A,C'): continue
        for c,m in PLANT.items(): V[c]=m
        k=(text(V[0x71F]),text(V[0x725]),text(V[0x726]),text(V[0x773]),tuple(sorted((c,v) for c,v in x.caps)));rel={(p,q):B.rel(z) for p,q,z in x.twos if p not in PLANT and q not in PLANT};n+=1
        if k not in G: G[k]=(list(V),rel)
        else:
            U,Q=G[k]
            for c in range(2048): U[c]|=V[c]
            for z in list(Q):
                if z in rel: Q[z]|=rel[z]
                else: del Q[z]
print(n,'ways out, not pending,',len(G),'start rows');f=[];short={}
for k,(key,(U,Q)) in enumerate(G.items()):
    sums=[c for c,_ in key[4]]
    for c in range(2048):
        if 0x140<=c<0x200: continue
        T=top.get(c,FULL);m=U[c]
        if m&~T: short.setdefault(c,[0,T])[0]|=m&~T;m&=T
        if m!=T: f.append('alsofirst %d %d %s'%(k,c,H64(m)))
    for (p,q),z in Q.items(): f.append('alsopair %d %d %d '%(k,p,q)+' '.join('%d %s'%(v,H64((z>>(256*v))&FULL)) for v in range(256) if (z>>(256*v))&FULL))
    v9=[v for v in range(256) if U[0x9F]>>v&1];f.append('alsopair %d 159 1075 '%k+' '.join('%d %s'%(v,H64(S('0-7F') if v==4 else S('0-F') if v==5 else FULL)) for v in v9))
    if FK: f.append('alsopair %d 159 1802 '%k+' '.join('%d %s'%(v,H64(S('90') if v==5 else U[0x70A])) for v in v9))
    g=[i for i,nm in enumerate(fams) if nm=='rec301' and len(sums)>=1 or nm=='len300' and len(sums)>=2]
    if g: f.append('alsofam %d '%k+' '.join(map(str,g)))
    print(k,key[:4],'limits',[fams[i] for i in g],'links',len(Q),'carried ones missing',len(carried-set(Q)-{(159,1075),(159,1802)}))
for c,(m,T) in sorted(short.items()): print('CUT: a way out says %03X {%s}, the table only {%s}'%(c,text(m)[:60],text(T)[:60]))      # values that the table doesn't have: these ways out will not fit
out+=f+['beginpe 1','alsowait','pleak 24']      # each start row twice: interrupt pending, and not (24 less)
# ends
out+=['endat 32855 1 1906 '+X0,'endat 32855 1 181 '+H%S('80')]
if opt.get('gate')=='1':      # one contract for each row of the idle loop, exits keep pairs and sums, layout for gates (docs/semantics-lift.md)
    ONE=[0xE,0x722,0x747,0x751,0x752,0x757,0x758,0x75B,0x75C,0x760,0x762,0x763,*range(0x766,0x770),0x770,0x771,0x772,*range(0x77B,0x77F),0x7A2,0x7AE,0x7AF,*range(0x7D0,0x7D7),0x7FC,0x7FD]
    out+=['bondto 1 2','endkeep','frames 32855']
    if opt.get('bits','1')=='1': out+=['endbits %d '%0x8178+' '.join(map(str,ONE))]+['endbits %d %s'%z for z in((0x817B,'%d %d'%(0x750,0x753)),(0x817C,'%d %d'%(0x754,0x756)),(0x817E,'%d'%0x776),(0x8181,'%d'%0x77A))]+['known %d 0 240'%c for c in range(0x7DD,0x7F5)]      # an exit to a member (way7's entrances) counts only bits that the row itself knows: split in the five rows before the exit (each of them needs a line, or the bits are forgotten again); 24 digits are too many for a split, so their high half is a known bit everywhere
open(b,'w').write('\n'.join(out)+'\n');print(b,len(out),'lines,',nk,'classes')
