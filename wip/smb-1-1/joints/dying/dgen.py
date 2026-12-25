"""dgen.py BASE.cfg OUT.cfg MODE [key=value ..]: piece D (Mario below the picture, or dying) from the plain config BASE (coarse-e108.py without loader and limit).
MODE F: 00B5 = 02-7F, 0723 = 01, speed 009F = 00-05; price on his height (4 units a pixel, 24 a step), ends at 0772 = 00 and at 00B5 = 30-7F (used up).
MODE K: 000E = 0B, 0057 = 06FF = 03A1 = 0756 = 00, force 28; the same price with the limit "rise" (he never leaves page FF upwards).
opts: price=0 leaves the price out; e=.. values of 000E in the start row of F"""
import sys
sys.path.insert(0,'.')
from cls import *
a,b,MODE=sys.argv[1:4];opt=dict(x.split('=',1) for x in sys.argv[4:]);H='%064x';FULL=(1<<256)-1
def cells(s): return [c for w in s.split(',') if w for c in range(int(w.split('-')[0],16),int(w.split('-')[-1],16)+1)]
def S(s): return sum(1<<x for x in cells(s))
FK=MODE=='F';PRICE=opt.get('price','1')=='1'
INNER=(0xB329,0xB36D,0xB376,0xB3AC,0xB3CF,0xB450,0xBCED,0xBD9B,0xBE02,0xBF4D,0xBFAD,0xBFD7,0xC047,0xC8E0,0xD853,0xD931,0xDC64)
MAINM=(0x8212,0xAEDC,0xAEEA,0xAF01,0xB04A,0xB069,0xB0E6,0xB0E9,0xB1E5,0xB213,0xB233,0xB245,0xB269,0xB273,0xB27D,0xB74F,0xBC85)
WMARIO=set(INNER)|set(MAINM);WE={0xC047,0xC8E0,0xD853,0xD931,0xDC64}
# table of D
D={0x71F:'0',0x773:'0',0x73D:'0-1F,A0-FF',0x752:'0',0x757:'0-1',0x7A2:'0',0x7FC:'0',0x7FD:'0',0x772:'0,3',0x770:'1,3',0x139:'0-9,FF'}
D.update({0x133:'0-1,FF',**{c:'0-9,FF' for c in range(0x134,0x13A)},**{c:'0-F' for c in range(0x7DD,0x7F5)},0x7F8:'0-9',0x7F9:'0-9',0x7FA:'0-9',0x779:','.join('%X'%(t<<5|v) for t in range(8) for v in (0,6,0x1E)),**{c:'0-FF' for c in (0x72D,0x72E,0x74C,0x74D,0x75D,0x764,0x777,0x7A3,0x7A4,0x7A5,0x7A6,*range(0x7D7,0x7DD))}})      # bytes that nobody writes run through all pieces (proof/joint/BORDERS.md A)
#      # digits: O's own sets (coarse.py FORCE); the way back asks 07DD-07F4 without high half
if FK: D.update({0x723:'1',0xB5:'2-80',0x9F:'0-5',0xE:'0,6,8-A,C'})
else: D.update({0xB5:'0-80,FF',0x9F:'0-4,FC-FF',0xE:'0,6,B',0x57:'0',0x6FF:'0',0x3A1:'0',0x756:'0',0x1D:'0-1'})
D.update({int(x.split(':')[0],16):x.split(':')[1] for x in opt.get('top','').split(';') if x})
out=[];pairs=[];k=-1
for l in open(a):
    l=l.rstrip('\n');w=l.split()
    if not w: continue
    if w[0] in('endbits','assume','assumeif','cutto','stub','endat','alsofirst','known','pwidest','price','pay'): 
        if w[0]=='alsofirst' and 0x6E0<=int(w[2])<0x6FC or w[0]=='alsofirst' and int(w[2]) in(0x739,0x73B): pairs.append(l)
        continue
    if w[0]=='alsopair':
        if (int(w[2]),int(w[3]))!=(14,1863): pairs.append(l)
        continue
    if w[0]=='top' and int(w[1]) in D: continue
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
out.append('mainclass '+' '.join(map(str,M)));KR=[]
for c in (0x751,0x75B,0x762): q=newclass('class %d 1 0'%c);out+=['only %d 1906 %s'%(q,X0),'mainclass %d'%q];KR.append(q)
out.append('track %d %d %d %d %d'%(0x751,0x75B,0x762,0x752,0x757))
# his falling speed with its fraction and force
for q in(0x433,0x70A):
    if q==0x70A and not FK: continue
    F_=[{**{v:FULL for v in(*range(0xFB,0x100),*range(4))},4:S('0-7F') if q==0x433 else FULL,5:S('0-F') if q==0x433 else S('90')},{v:FULL for v in range(256)}]
    out+=['carry 159 %d'%q,'track 159 %d'%q]+['canon 159 %d '%q+' '.join('%d %s'%(v,H%m) for v,m in sorted(R.items())) for R in F_]
out.append('keep 159 '+' '.join(map(str,sorted(WMARIO|{0x8057,0x9131}))))
for p in(14,1760,1849): out.append('keep %d %s'%(p,' '.join(str(int(t,16)) for t in open('routines.txt').read().split())))      # as soon as one line `keep` exists, every carried pair needs one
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
out.append('inline %d'%0x8F11)      # called once and run into once by 8F06: one version for both would add its own result again and again
for p in(0xBC27,0xBC30,0xBC36,0x8F06,0x8F5F): q=newclass('class 8 1 0 %d %d'%(p,p));out+=['only %d 1906 %s'%(q,PLAY),'variant %d %d'%(p,q)]
mp=sorted({int(x) for l in out if l.startswith('mainpc') for x in l.split()[1:]})
for p in mp:
    if p not in MAINM: out.append('skipk %d %s'%(p,' '.join(map(str,M))))
    if p not in(0x8212,0xAEDC): out.append('skipk %d %s'%(p,' '.join(map(str,KR))))
out.append('mainpc '+' '.join(map(str,INNER+(0xB855,))))
for p in INNER+(0xB855,): out.append('skipk %d %s'%(p,' '.join([x for x in olds if x!='75' or p not in WE]+list(map(str,KR+([] if p!=0xB855 else M))))))
out=[' '.join([x for i,x in enumerate(l.split()) if i<5 or x!='75']+list(map(str,KR))) if l.startswith('segment %d '%0xAF01) else l+' '+' '.join(map(str,M+KR)) if l.startswith('segment ') else l for l in out]
out.append('widen 159 6 '+' '.join(H%x for x in(S('FC'),S('0-3'),S('0-5'),S('4'),S('0-5,FB-FF'),FULL)))
out.append('widen 1863 2 %s %s'%(H%1,H%S('0-EF')) if not FK else 'widen 1863 4 %s %s %s %s'%(H%1,H%S('C0-FF'),H%S('0,C0-FF'),H%FULL));out.append('widen 1927 2 %s %s'%(H%S('1-18'),H%S('0-18')));out.append('widen 1924 1 %s'%(H%S('0-10')))
out.append('widen 181 3 %s %s %s'%(H%S('2-2F'),H%S('30-7F'),H%S('0,FF')));out.append('widen 206 1 '+H%FULL)
if PRICE:
    # 512 a page while the fall counts: falling from page 02 to 06, dying from FF to 04 (there the hole routine lets go, B179-B1BA); level to 2F, so that a start on an unknown page costs only the 510 of 00CE; then 512 a page again up to the end at 80
    P5=lambda v:(512*(min(max(v,2),6)-2) if FK else 0 if v==0xFF else 512*(min(v,4)+1))+512*max(0,min(v,0x80)-0x2F if v<0xFF else 0)
    out+=['price 181 '+' '.join(str(P5(v)) for v in range(256)),'price 206 '+' '.join(str(2*v) for v in range(256)),'pay 24']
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
# start row
E747={6:S('0-EF'),7:1,8:1,9:S('C5-FF'),0xA:S('C9-FF'),0xB:FULL,0xC:S('C1-FF')}
both={0x770:'1',0x772:'3',0x757:'0',0x752:'0',0x7A2:'0',0x7FC:'0',0x7FD:'0',0x300:'0-8A',0x722:'1',0x30:'0-2F',0x31:'0-2F',0x32:'0-2F',0x6D3:'0-2',0xC:'0',0x779:'1E,3E,5E,7E,9E,BE,DE,FE',**{c:'0' for c in range(0x133,0x13A)}}
R={**both,0xE:opt.get('e','8-A,C'),0xB5:'2-2F',0x9F:'0-5',0x1D:'1-2',0x723:'1',0x3D0:'F0-FF',0x70A:'28,60,70,90'} if FK else {**both,0xE:'B',0xB5:'0-2F',0x9F:'0-4',0x1D:'1',0x57:'0',0x6FF:'0',0x3A1:'0',0x756:'0'}
def start(n,R):
    es=cells(R[0xE]);u=0
    for v in es: u|=E747[v]
    f=[('alsofirst %d %d '%(n,c)+H%S(s)) for c,s in sorted(R.items())]+['alsofirst %d 1863 '%n+H%u,'alsopair %d 14 1863 '%n+' '.join('%d %s'%(v,H%E747[v]) for v in es)]
    v9=cells(R[0x9F])
    f.append('alsopair %d 159 1075 '%n+' '.join('%d %s'%(v,H%(S('0-7F') if v==4 else S('0-F') if v==5 else FULL)) for v in v9))
    if FK: f.append('alsopair %d 159 1802 '%n+' '.join('%d %s'%(v,H%(S('90') if v==5 else S(R[0x70A]))) for v in v9))
    return [' '.join([w[0],str(n)]+w[2:]) for w in (l.split() for l in pairs)]+f
f=start(0,R)
if not FK: f+=start(1,{**R,0x9F:'FC-FF',0xB5:'0-1'})      # rising: only on the pages 00 and 01 (he dies on page 01)
out+=f+['beginpe 1','alsowait','pleak 24']      # each start row twice: interrupt pending, and not (24 less)
# ends
out+=['endat 32855 1 1906 '+X0,'endat 32855 1 181 '+H%S('80')]
if opt.get('gate')=='1':      # one contract for each row of the idle loop, exits keep pairs and sums, layout for gates (docs/semantics-lift.md)
    ONE=[0xE,0x722,0x747,0x751,0x752,0x757,0x758,0x75B,0x75C,0x760,0x762,0x763,*range(0x766,0x770),0x770,0x771,0x772,*range(0x77B,0x77F),0x7A2,0x7AE,0x7AF,*range(0x7D0,0x7D7),0x7FC,0x7FD]
    out+=['bondto 1 4','endkeep','frames 32855','fmt3']
    if opt.get('bits','1')=='1': out+=['endbits %d '%0x8178+' '.join(map(str,ONE))]+['endbits %d %s'%z for z in((0x817B,'%d %d'%(0x750,0x753)),(0x817C,'%d %d'%(0x754,0x756)),(0x817E,'%d'%0x776),(0x8181,'%d'%0x77A))]+['known %d 0 240'%c for c in range(0x7DD,0x7F5)]      # an exit to a member (way7's entrances) counts only bits that the row itself knows: split in the five rows before the exit (each of them needs a line, or the bits are forgotten again); 24 digits are too many for a split, so their high half is a known bit everywhere
open(b,'w').write('\n'.join(out)+'\n');print(b,len(out),'lines,',nk,'classes')
