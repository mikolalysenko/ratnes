# coarse.py IN.cfg OUT.cfg [free=CELL,CELL-CELL] [regions=15q,sq,s3,4b,ri]: tables = union of the closed fact lists of the regions of 1-1 (tool ctlc, lanes room and one-one-gaps); no pairs, no loader forms; classes for position, height, price made empty; start = one row with everything the tables allow
import sys,os
sys.path.insert(0,'.');from cls import *
a,b=sys.argv[1:3];opt=dict(x.split('=',1) for x in sys.argv[3:]);H='%064x';FULL=(1<<256)-1
def cells(s): return [c for w in s.split(',') if w for c in (range(int(w.split('-')[0],16),int(w.split('-')[-1],16)+1))]
def mk(*v): return sum(1<<x for x in v)
R=os.path.expanduser('$WORK/gen/')
F={'15q':R+'room/T15q.sets','sq':R+'room/Tsurfq.sets','s3':R+'room/Tsurf3.sets','4b':R+'scouts/sub4k/wf/one-one-gaps/s4/T4b.sets','ri':R+'room/Triseq.sets','ro':R+'room/Troomq.sets'}
import json
PAIRS=json.load(open('pairs.json'));PF={'15q':R+'room/pairs15q.txt','sq':R+'room/pairssurfq.txt','s3':R+'room/pairssurf3.txt','4b':R+'scouts/sub4k/wf/one-one-gaps/s4/pairs4b.txt','ri':R+'room/pairsriseq.txt','ro':R+'room/pairsroomq.txt'}
T=[0]*2048;PH={}      # PH: (byte, phase 06E0) -> values
for k in opt.get('regions','15q,sq,s3,4b').split(','):
    z=open(F[k],'rb').read();Q={}
    for l in open(PF[k]):
        c,v,m=l.split();Q.setdefault(int(c,16),{})[int(v,16)]=int(m,16)
    for c in range(2048):
        t=int.from_bytes(z[32*c:32*c+32],'little');p=PAIRS[k].get(str(c))
        if p==0x772: t=Q[c].get(3,0)                              # only what holds in ordinary play (0772 = 03)
        elif p==[0x770,0x772]: t=Q[c].get(0x103,0)
        elif p==0x6E0:
            for h in range(3): PH[c,h]=PH.get((c,h),0)|(Q[c].get(h,0)&~1)
        T[c]|=t
tl=mk(0,0x23,0xC4)                       # tiles: every tile of the level in every cell (a hit writes 23, the put-back brings the old one or C4)
for c in range(0x500,0x6A0): tl|=T[c]
for c in range(0x500,0x6A0): T[c]=tl
A2=int(opt.get('a2','0'))      # 1: exact tables of the map per cell, rows and columns at the head test and in a hit, the put-back's cell; 2: also Mario's height with his vertical speed and state (no head test in row 12)
C32=mk(*range(16),*range(0xD0,0xE0));NO14=C32&~mk(0x0E,0xDE);HITROW={0x30:C32,0x60:NO14,0x70:C32,0xA0:NO14,0xB0:C32}
O1=opt.get('o1')=='1'      # piece O1: only the blocks of columns 16, 20-24 and 64 can be hit, each cell with its own tiles (first/w/tiles-o1.txt)
if O1:      # row -> columns (0006) with something solid; pipes (columns 28/29 38/39 46/47 57/58) count too: nothing in a row keeps his head out of them
    P2_=(0x0E,0x0F,0xD9,0xDA);P3_=P2_+(6,7);P4_=P3_+(0xDC,0xDD);HITROW={0x30:mk(0xD6),0x60:mk(0),0x70:mk(0xD0,0xD4,0xD5,0xD6,0xD7,0xD8,*P2_),0x80:mk(*P3_),0x90:mk(*P4_),0xA0:mk(*P4_)}
HR=(0x30,0x60,0x70,0x80,0x90,0xA0);HCO=(0,6,7,0x0E,0x0F,0xD0,0xD4,0xD5,0xD6,0xD7,0xD8,0xD9,0xDA,0xDC,0xDD)
PART=opt.get('part','')      # O1 in three pieces (NOTES.md, 25 December): a = loader 01/08/00 to 02/00/00, b = to 03/08/07, c = to 04/02/07
if PART:
    import coltiles;PLO,PHI=coltiles.PIECES[PART];NOHIT=PLO>=193      # from 03/00/07 on the blocks at columns 16-24 are behind the left edge      # loader states: 4 x column + step
    HITALL={0x30:mk(0xD6),0x70:mk(0xD0,0xD4,0xD5,0xD6,0xD7,0xD8)};HITROW=dict(HITALL) if not NOHIT else {0x60:mk(0)}
    if NOHIT: HITALL[0x60]=mk(0)      # rows of old hits may still stand in 03E4/03E5
    HR=tuple(sorted(HITALL));HCO=(0,0xD0,0xD4,0xD5,0xD6,0xD7,0xD8)
if A2!=2 and not O1: HITROW[0xC0]=C32      # a2=3: hits of ground row 12 are allowed again (plant12.cpp: the step after growing, thrown up at height CE)
if A2:
    CH_={int(l.split()[0],16):mk(*[int(x,16) for x in l.split()[1:]]) for l in open('tiles-o1.txt' if O1 else 'tiles.txt')}
    if PART: CH_={c_:mk(*z_) for c_,z_ in coltiles.cellsets(PLO,PHI).items()}
    inrow=lambda c:HITROW.get((c-0x500)%0xD0&0xF0,0)>>((c-0x500)%0xD0&15|(0xD0 if c>=0x5D0 else 0))&1
    VA=mk(0,0x23,0xC4)      # what a put-back may write: any tile of a cell that can be hit
    for c in range(0x500,0x6A0): VA|=CH_[c] if inrow(c) else 0
    for c in range(0x500,0x6A0): T[c]=CH_[c]|(VA if inrow(c) else 0)
    if O1:      # what a put-back writes: C4 into the item blocks and the hidden block, 51 (small) or 00 (big) into the bricks; 23 as well if the head test meets the block while it bounces
        PBK={0xD0:mk(0,0xC4,0x23),0xD4:mk(0,0x51,0x23),0xD5:mk(0,0xC4,0x23),0xD6:mk(0,0x51,0xC4,0x23),0xD7:mk(0,0xC4,0x23),0xD8:mk(0,0x51,0x23)}
        for c_ in (6,7,0x0E,0x0F,0xD9,0xDA,0xDC,0xDD) if not PART else (): PBK[c_]=mk(0,0x23)|__import__('functools').reduce(lambda a,b:a|b,[CH_[0x500+c_+r_] for r_ in HITROW if HITROW[r_]>>c_&1])      # a pipe gets its own tile back (small) or 00 (big)
        VA=mk(0,0x23,0x51,0xC4)
        for x_ in PBK.values(): VA|=x_
        for c in range(0x500,0x6A0):
            if inrow(c): T[c]=CH_[c]|mk(0,0x23)|(PBK.get((c-((c-0x500)%0xD0&0xF0))&0xFF) or mk(0xC4))
    T[0x3E8]=T[0x3E9]=VA;T[0x3E4]=T[0x3E5]=mk(0,*(HITALL if PART else HITROW));T[0x3E6]=T[0x3E7]=mk(*HCO) if O1 else C32
for c in range(0x3E4,0x3EA): print('%03X'%c,sh(H%T[c]),end='; ')
print('tiles',sh(H%tl))
for c in range(0x341,0x3E4): T[c]=FULL                   # a stray column record can leave anything here
T[0x398]=FULL&~2                                         # named assumption: the statement that O1 has to show, 0398 is never 01
for c,z in ((0x6DE,FULL),(0x711,FULL),(0x720,FULL),(0x721,FULL),(0x725,FULL),(0x70C,T[0x70C]|mk(8))): T[c]=z
REAL=opt.get('loader','stub')=='real'
if REAL:      # the level loader itself (93FC), followed with exact values: labels = phase of 071F and stretch of the level by 072C, key 06A0 (loadertab.py, chain2.txt)
    import loadertab
    LC,LS,LV,LK,LPARTS,_=loadertab.tables('chain2c.txt' if opt.get('col')=='1' else 'chain2.txt')      # col=1: with the colour bytes 03F9-03FF (src/colchain.cpp)
    LS=[s_ for s_ in LS if s_[0x725]<=16]      # at page 10 the book ends (exit: Mario went past the pole without touching it)
    P5=[mk(*x) for x in loadertab.P5]
    LAP=[(2*q+1,2*q+2) for q in range(7)]+[(15,),(16,)]      # laps of 06A0 (column mod 32) by the page 0725: with the phase of 071F and 06A0 every loader cell is exact
    T[0x725]=mk(*range(1,17));T[0x75D]=3
    if PART: LS=[s_ for s_ in LS if PLO<=coltiles.order(s_)<=PHI];LAP=[tuple(sorted({s_[0x725] for s_ in LS}))];print('piece',PART,len(LS),'loader states, pages',LAP)
    LOADER=[0x6A0,0x71F,0x720,0x721]+list(range(0x725,0x739))+list(range(0x741,0x746))+[0x74E,0xE7,0xE8]+list(range(0x6A1,0x6AE))+(list(range(0x3F9,0x400)) if opt.get('col')=='1' else [])
NEWK=[l for l in opt.get('class','739:C71B-C784;Y:C888-C88D;A:C88C-C88F,8E04,BEE0;1B:C8E2-C902').split(';') if l]      # further bytes followed value by value: CELL:FROM-TO,FROM-TO
FREE=set(cells(opt.get('free','200-2FF,739,6D3,703,3EA,3EB,700,450,7B0-7CF,F0-FF,57,6D-73,86-8C,9F-A6,B5-BB,CE-D4,58-5E,71A-71D,400-440,3AD-3BF,4AC-4CF')))
K,only,act,varc,main,con=load(a)
off={0,1,5,60,63,568,570,573}|set(range(118,122))|set(range(134,141))|set(range(347,367))|{299,300}|set(range(335,339))|set(range(302,306))|set(range(530,534))|{575,576}|set(range(581,588))|set(range(594,600))|set(range(122,127))|set(range(141,197))|{77,83,294,295,297,298}|set(range(314,346))|set(range(389,527))|set(range(577,581))
off-={303,304,305,530,532,533}
off|=set(cells2:=[int(x) for x in opt.get('off','').split(',') if x]);off-=set(int(x) for x in opt.get('on','').split(',') if x)
CARRY=[(int(p,16),q) for w in opt.get('carry','').split(';') if w for p,z in [w.split(':')] for q in cells(z)]
BLK=[(0x3E4+i,q+i) for i in(0,1) for q in(0x3E6,0x3EC,0x26)]      # a block's row 03E4 goes with its column 03E6, with 'to be put back' 03EC and with its state 0026: row 00 = no block hit yet
if opt.get('o1')=='1': BLK+=[(0x3E6+i,0x3E8+i) for i in(0,1)]      # O1: the column with what is put back, too
if A2: CARRY+=BLK
FALL=opt.get('fall','pair') if A2>=2 else ''      # his falling speed 009F with its fraction 0433 and the force 070A: as carried pairs (default) or as main rows (`main`, e88, e89: 2.5 times the rows)
PV=[(0x9F,0x433),(0x9F,0x70A)]
if FALL=='pair': CARRY+=PV
HURT=A2>=3 and opt.get('hurt','1')=='1'      # hurt (000E = 0A) means 079E = 08: a pair, so that no join with a playing Mario forgets it (p4: exit of C047, step 213,204)
if HURT: CARRY.append((0xE,0x79E))
NOTDROP={'14','1863'}|({'1950'} if HURT else set())|({'832'}|{str(c) for x in BLK for c in x} if A2 else set())
WBLK={0x8057,0x8082,0x8138,0x8212,0x8A61,0xAEDC,0xAEEA,0xB04A,0xB069,0xB0E9,0xB245,0xB269,0xBCED,0xBE02,0xBE70,0xBED4,0xDC64}      # routines that may write a byte of a block's pairs [READ in e81 with whowrites]; no other needs them at its entry
FORCE={}
if A2:      # digits of the status bar and what is added to them [READ 8F5F-8F94: kept at 00-09 by the carry; 0134-0139 are cleared after every use]
    FORCE.update({c:mk(*range(10)) for c in list(range(0x7D7,0x7F5))+[0x7F8,0x7F9,0x7FA]});FORCE.update({c:mk(0xFF,*range(10)) for c in range(0x134,0x13A)});FORCE[0x133]=mk(0xFF,0,1)
    V340=sum(1<<v for v in range(0x86) if v not in(0x3C,0x3D,0x41,0x45,0x49,0x4D,0x51,0x55))      # assumption 2: every store into list 1 has to keep it. Not the table of 0340: the loader's own record takes it out of this set until the next interrupt (894D, 89BA), so it is a set of the rows with 0773 = 00
INNER=(0xB329,0xB36D,0xB376,0xB3AC,0xB3CF,0xB450,0xBCED,0xBD9B,0xBE02,0xBF4D,0xBFAD,0xBFD7,0xC047,0xC8E0,0xD853,0xD931,0xDC64);MAINM=(0x8212,0xAEDC,0xAEEA,0xAF01,0xB04A,0xB069,0xB0E6,0xB0E9,0xB1E5,0xB213,0xB233,0xB245,0xB269,0xB273,0xB27D,0xB74F,0xBC85)      # routines that may write Mario's height, speed, page or state [READ in e83 with whowrites]: INNER only split by his height, MAINM by the main splits as well
WMARIO=set(INNER)|set(MAINM);WE={0xC047,0xC8E0,0xD853,0xD931,0xDC64}      # those that may write 000E as well: a version for each of its sets, or a shared one hands 03 and 0B back to a row with 08 (B855, e85)
RESET={}      # sets=75:4,5|0-3,6-FF : other sets for a class of the base
for z in opt.get('sets','').split(';'):
    if z: q,v=z.split(':');RESET[int(q)]=[sum(1<<x for x in cells(y)) for y in v.split('|')]
if A2>=2: RESET[75]=[mk(0),mk(4,5),mk(3,0xB),FULL&~mk(0,3,4,5,0xB)]      # going down a pipe (03) and a lost life (0B) apart: there Mario's height says nothing about his speed, and neither comes back to 08
if REAL: off-={568,570};RESET[570]=[mk(*x) for x in LAP]
NOMAIN={int(x) for x in opt.get('nomain','').split(',') if x}
LIM=opt.get('limit','')!=''
if A2: off|=set(range(306,314))      # an older split by one cell of the map, now replaced by row and column
if LIM: off-=set(range(134,141))|set(range(347,365))|{569,577,579}|{302,594,595,596,597,598,599}
if opt.get('list0','1')=='1': off.add(133)
if LIM and opt.get('four','1')=='1':      # four phases of the loader's counter as in the tables of the limit, not five
    for q_ in range(347,365): RESET.setdefault(q_,[mk(3),mk(2,7),mk(1,6),FULL&~mk(1,2,3,6,7)])
base={}
L=open(a).read().split('\n');out=[];k=-1;done=False
for l in L:
    w=l.split()
    if not w: continue
    if w[0]=='top': base[int(w[1])]=int(w[2],16);continue
    if w[0] in('pair','strict','canon','carry','keep','low','first','widen','endat','endbits','destif','makepair','pairat','label','label2','beginlabel','modes','chain','chainclass','chaincells','enter','exitdrop','attach','seedw','seed','known'): continue
    if w[0]=='skipk' and int(w[1]) in (0x8138,0x81C6): l=' '.join([w[0],w[1]]+[x for x in w[2:] if x!='65'])
    if w[0]=='edrop' and opt.get('canon','1')=='1': l=' '.join([w[0],w[1]]+[x for x in w[2:] if x not in NOTDROP]); w=l.split()      # both bytes of a carried pair with a common form have to be known at every entry: the form alone allows all values of 000E
    if w[0]=='edrop' and int(w[1]) in (0x8138,0x81C6): l=' '.join([w[0],w[1]]+[x for x in w[2:] if x!='1760'])      # the sprite places need their phase there
    if w[0]=='edrop' and A2>=2 and int(w[1]) in WMARIO: l=' '.join([w[0],w[1]]+[x for x in w[2:] if x not in('159','181','206','29')+(('1075','1801','1802') if FALL=='pair' else ())])
    if w[0]=='only' and int(w[1]) in off: continue
    if w[0]=='mainclass': l=' '.join([x for x in w if x=='mainclass' or int(x) not in NOMAIN])
    if w[0]=='act' and int(w[1]) in off: continue
    if w[0]=='class':
        k+=1
        if k in off: out.append('class %s 0 1 %s'%(w[1],'f'*64));continue
        if k in RESET: out.append('class %s 0 %d %s %s'%(w[1],len(RESET[k]),' '.join(H%x for x in RESET[k]),' '.join(w[4+int(w[3]):])));continue
    out.append(l)
for l in NEWK:
    q,z=l.split(':');out.append('class %d 1 0 %s'%({'A':2048,'X':2049,'Y':2050}.get(q) or int(q,16),' '.join('%d %d'%(int(w.split('-')[0],16),int(w.split('-')[-1],16)) for w in z.split(','))))
NV=0
LISTV=''.join(';739@C047?X=%d&%X=0'%(i,0xF+i) for i in range(6)) if opt.get('list0','1')=='1' else ''      # the list position only matters for an empty place
for w in (opt.get('version','1B@D853?X=5;1B@DFC1?X=5;1B@C905?X=5;1B@E14A?X=5;1B@E01B?X=5;1B@E143?X=5;8@D2D9;13@C047?X=4')+LISTV).split(';'):
    if not w: continue
    q,r=w.split('@');p,_,cond=r.partition('?');out.append('class %d 1 0 %d %d'%(int(q,16),int(p,16),int(p,16)));kn=k+1+len(NEWK)+NV;NV+=1
    out.append('variant %d %d'%(int(p,16),kn))
    for cd in cond.split('&'):
        if cd: g,v=cd.split('=');out.append('only %d %d %s'%(kn,{'A':2048,'X':2049,'Y':2050}.get(g) or int(g,16),H%sum(1<<x for x in cells(v))))
for i,q in enumerate(opt.get('main','73B').split(',')):
    if q: out.append('class %d 1 0'%int(q,16));out.append('mainclass %d'%(k+1+len(NEWK)+NV+i))
for p,q in CARRY: out.append('carry %d %d'%(p,q));out.append('track %d %d'%(p,q))
if opt.get('pdrop','1')=='1' and any(p==0x6E0 for p,q in CARRY):      # the sprite places only have to be exact in the shuffle 81C6: what the main loop calls otherwise doesn't look at them one by one
    for t_ in (0x8212,0x8EE6,0x8EDD,0xF2D0,0x8E5C,0x8182,0x8F97,0x8223): out.append('edrop %d %s'%(t_,' '.join(map(str,[0x6E0]+[q for p,q in CARRY if p==0x6E0]))))
if A2:
    for t_ in open('routines.txt').read().split():
        if int(t_,16) not in WBLK: out.append('edrop %d %s'%(int(t_,16),' '.join(map(str,sorted({c for x in BLK for c in x})))))
if A2:      # a pair is only carried into the routines named here (`keep`): the pairs of a block into those that may write one of its bytes, all others into every routine. A pair that differs between the callers of a shared routine is refused at its entry though the routine never looks at it (8A6B, e82)
    if FALL=='pair': out.append('keep 159 '+' '.join(map(str,sorted(WMARIO|{0x8057,0x9131}))))      # routines that may write 009F, 0433 or 070A [READ in e83 with whowrites]
    for p_ in sorted({p for p,q in CARRY}-{0x9F}): out.append('keep %d %s'%(p_,' '.join(str(int(t,16)) for t in open('routines.txt').read().split() if p_ not in(0x3E4,0x3E5,0x3E6,0x3E7) or int(t,16) in WBLK)))
if LIM:      # the limit on the bytes waiting in list 1 (l6/, 138 = ten for a put-back, 7 and 7 colours, 6 clock, 24 a hit, 6 x 14 scores), and rec301: a list that is not empty has a first byte
    n0=k+1+len(NEWK)+NV+len([q for q in opt.get('main','73B').split(',') if q])
    out.append('class 1823 0 4 %s'%' '.join(H%mk(*x) for x in ((3,),(2,7),(1,6),(0,4,5,8))));out.append('mainclass %d'%n0)
    out.append('class 1907 0 2 %s'%' '.join(H%x for x in (mk(6),FULL&~mk(6))));out.append('mainclass %d'%(n0+1))
    sys.path.insert(0,'l6');import l300
    out+=l300.lines(n0+2,f=0,slot=True,move=True)[0]
    if l300.HITMOVE: out+=['aliasin %d %d %d'%(0x8A6D,0x8A6B,l300.HIT6D)]+(['inline %d'%0x8A97] if l300.INLINE97 else ['aliasin %d %d %d'%(0x8A97,l300.HIT6D,l300.HIT97)])
    out+=l300.ALIAS_POLE
    out.append('stackrow %d'%0x130)      # slot 4 pays too: its timer has to be in the rows
    if opt.get('pole5','1')=='1': out.append('class 14 0 2 %s %d %d %d %d'%(' '.join(H%x for x in (mk(5),FULL&~mk(5))),0xB8AC,0xB8B5,0xAF35,0xAF92))      # the pole just touched (its award may go past the limit, the book ends with this step) or not
    if opt.get('y5','1')=='1': out.append('class 2050 0 2 %s %d %d'%(' '.join(H%x for x in (mk(5),FULL&~mk(5))),0xBC3C,0xBC43))      # LDA/STA 02FB,Y with Y = 0300: for 05 it is 0300 itself, which then is 05 and not 00
    out+=[l for l in l300.first301(0,1)[0] if l.startswith('fam') or l.startswith('track')]      # rec301 with the same list of routines as the limit (B855 among them)
if (0xE,0x747) in CARRY:      # these routines may end the countdown: say from the start that they write 0747 and 000E, or a caller keeps its own old value from the first return, before the writer has seen the store
    for p_ in (0xB04A,0xB233,0xB245,0xB269,0xB27D,0xB273): out.append('seedw %d %d %d'%(p_,0xE,0x747))
if (0xE,0x747) in CARRY:      # the countdown 0747 is compared with C4 (growing), C8 and F0 (hurt), F0 (lost life), C0 (flower): split where the code compares it, or a value runs past its end
    for a_,b_,S_ in ((0xB236,0xB23F,((0xC4,),(0xF8,))),(0xB248,0xB253,((0xC8,),(0xF0,),range(0xF1,0x100))),(0xB26C,0xB26E,(range(0xF0,0x100),)),(0xB280,0xB282,((0xC0,),))):
        S_=[mk(*x) for x in S_];S_.append(FULL&~sum(S_));out.append('class 2048 0 %d %s %d %d'%(len(S_),' '.join(H%x for x in S_),a_,b_))
EXTRA={0x726:mk(16),0x6A0:mk(32),0x30:mk(0x30),0x31:mk(0x30),0x32:mk(0x30),0x6D3:mk(3)}
if opt.get('first','1')=='1':      # the very first step of play (000E = 00) starts with 06F3-06FB still 00 from the clearing of the memory; the shuffler at 81C6 sets them in that step [READ, entH.bin]
    for q in range(0x6F3,0x6FC): PH[(q,0)]|=1; T[q]|=1
def top(c):
    if 0x100<=c<0x200: return base.get(c,FULL) if not T[c] else T[c]|base.get(c,0)
    if c in FREE: return FULL
    return (T[c] or base.get(c,FULL))|EXTRA.get(c,0)
for c in range(2048):
    z=top(c)
    if c in FORCE: z=FORCE[c]
    for w in opt.get('set','6E1=58;6E2=48;6E3=38;752=0-2').split(';'):
        if w:
            q,v=w.split('=')
            if int(q,16)==c: z=sum(1<<x for x in cells(v))
    if z!=FULL: out.append('top %d %s'%(c,H%z))
E747={v:1 for v in range(256)}; E747.update({9:mk(*range(0xC5,0x100)),0xA:mk(*range(0xC9,0x100)),0xB:FULL,0xC:mk(*range(0xC1,0x100)),3:mk(*range(0xF0)),6:mk(*range(0xF0))})      # READ: 0747 := FF at D94E with 000E = 09-0C; 09 ends at C4 (B23D), 0A at C8 (B24C), 0C at C0 (B280), each with 0747 := 0 and 000E := 08 (B273); 0B counts down to 0
ST=[(int(w.split('=')[0],16),sum(1<<x for x in cells(w.split('=')[1]))) for w in opt.get('start','770=1;772=3;E='+('0' if LIM else '0,3,6-C')+';739=0,3,5,7,9,B,D,F,11,13,15,17,19,1B,1D;73B=0-1;722=1').split(';')]
for w in opt.get('cutto','300,398').split(','):
    if w: out.append('cutto %d'%int(w,16))
if opt.get('bond'): out.append('bondto '+opt['bond'])      # which member of the claim file starts in contract 0 and which one its exits lead to
out.append('pwidest 1000000');out.append('endat 32855 1 1906 '+H%mk(0,1,2));out.append('endat 32855 1 14 '+H%mk(4,5));out.append('known 1887 0 255')
DEAD=A2>=2 and opt.get('dead','end')=='end'
REST=DEAD and opt.get('rest','0')=='1';LO=mk(*range(0x20),*range(0xA0,0x100))      # rest=1: below the picture (00B5 = 02-7F) and dying (000E = 0B) the book goes on until the loader rests (071F = 00, 073D below 20 or, by the signed comparison at AF7E, from A0 on; no record waits): then piece D needs no loader (proof/fall/FACTS.md part 1)
if REST: out+=['endat 32855 4 181 %s 1823 %s 1853 %s 1907 %s'%(H%mk(*range(2,0x80)),H%1,H%LO,H%1),'endat 32855 6 14 %s 1791 %s 929 %s 1823 %s 1853 %s 1907 %s'%(H%mk(0xB),H%1,H%1,H%1,H%LO,H%1),'endat 32855 1 14 '+H%mk(3)]
elif DEAD: out.append('endat 32855 1 181 '+H%mk(*range(2,0x80)));out.append('endat 32855 1 14 '+H%mk(0xB));out.append('endat 32855 1 14 '+H%mk(3))      # 03: pipe touched, the sinking is a book of its own (main, 17:4x). the book ends with the step in which he is below the picture or begins to die: what follows (fall, music, way back) is a book of its own (ASSEMBLY.md section 4)
ST+=[(c,T[c]) for c in sorted(EXTRA) if T[c]]+[(0x1D,mk(0,1,2))]
if A2>=2: ST+=[(0xE,1),(0x1D,1),(0x9F,1),(0xB5,1),(0xCE,1),(0x791,1)]+([(0x433,1),(0x70A,1),(0x709,1)] if FALL=='pair' else [])      # the first step of play places Mario [entH.bin: all 00]
ST+=[(int(w.split('=')[0],16),sum(1<<x for x in cells(w.split('=')[1]))) for w in opt.get('start2','300=0;301=0;747=0' if LIM else '').split(';') if w]
LISTS=((0,(0,3,5,7,9,0xB,0xD,0xF,0x11,0x13,0x15,0x17,0x19,0x1B,0x1D)),(1,(5,7,0xB,0xF,0x13,0x17,0x1B)))      # 073B: the page mark of the next entry of the enemy list has been used, with the list positions 0739 where that happens
if opt.get('canon','1')=='1':      # the common forms of the carried pairs, strongest first: the checker takes a pair over a call, a return or an interrupt only under the same number, so a row that fits one of these uses it
    for p,q in CARRY:
        if (p,q)==(0xE,0x79E): F_=[{v:(1<<8 if v==0xA else T[q]) for v in range(13) if v not in(1,2)}]
        elif p==0xE:
            A={v:E747[v] for v in range(13) if v not in(1,2)};A.update({4:mk(*range(0xF0)),5:mk(*range(0xF0))})      # 04 and 05: the pole, touched while hurt
            B=dict(A);B.update({9:mk(*range(0xC4,0x100)),0xA:mk(*range(0xC8,0x100)),0xC:mk(*range(0xC0,0x100))})      # between the DEC at 80FB and Mario's routine, which ends the countdown at C4, C8, C0
            F_=[A,B]
        elif p==0x6E0: F_=[{ph:PH.get((q,ph)) or top(q) for ph in range(3)}]
        elif p==0x739: F_=[{v:(1 if v not in(0,)+LISTS[1][1] else 3) for v in LISTS[0][1]}]
        elif p in(0x3E6,0x3E7): F_=[{0:mk(0,0xC4,0x23),**PBK}]
        elif p in(0x3E4,0x3E5) and PART: F_=[{0:1,**HITALL} if q in(0x3E6,0x3E7) else {v:(mk(0) if v not in HITROW else mk(0,1) if q in(0x3EC,0x3ED) else mk(0,1,2,0x11,0x12)) for v in(0,*HITALL)}]      # rows that can't be hit in this piece: nothing of them moves or waits any more
        elif p in(0x3E4,0x3E5): F_=[{0:1,**HITROW} if q in(0x3E6,0x3E7) else {v:(1 if v==0 else mk(0,1) if q in(0x3EC,0x3ED) else mk(0,1,2,0x11,0x12)) for v in(0,*HITROW)}]
        elif p==0x9F: F_=([{**{v:FULL for v in (*range(0xFB,0x100),*range(4))},4:mk(0) if q==0x433 else FULL,5:mk(*range(0x10)) if q==0x433 else mk(0x90)}] if PART and q==0x433 else [])+[{**{v:FULL for v in (*range(0xFB,0x100),*range(4))},4:mk(*range(0x80)) if q==0x433 else FULL,5:mk(*range(0x10)) if q==0x433 else mk(0x90)},{v:FULL for v in range(256)}]      # 04: the fraction below 80; 05: below 10 and the force 90 (K5 in the text below)
        else: raise SystemExit('canon: no form known for the pair %03X %03X'%(p,q))
        if (p,q)==(0xE,0x747): out.append('lowat %d 14 1863 %d %s'%(0x811B,0x776,H%mk(0,0x80)));out.extend('low %d 14 1863'%a for a in (0x80FE,0x810E,0x8119,0x81C6,0x8223))      # called with rows from before and from behind the countdown: always the second form there; a paused step (0776 = 01, 81) goes through 811B without the countdown and keeps the first
        for R in F_: out.append('canon %d %d '%(p,q)+' '.join('%d %s'%(v,H%m) for v,m in sorted(R.items())))
if opt.get('onerow','1')=='1':      # one start row with everything, the carried pairs as relations: then the entry of 8057 and its row are the same, as the checker wants it
    row_=dict(ST);row_[0x739]=0;row_[0x73B]=3
    for fl,li in LISTS: row_[0x739]|=mk(*li)
    row_[0x6E0]=7
    for c in range(0x6E1,0x6FC):
        z=0
        for ph in range(3): z|=PH.get((c,ph),0)
        if z: row_[c]=z
    if A2: row_[0x340]=V340;row_.update({c:1 for x in BLK for c in x});row_.update({c:1 for c in range(0x133,0x13A)})      # nothing waits to be added to the digits between two steps      # no block hit yet
    for p,q in CARRY:
        if p==0xE: R={v:E747[v] if q==0x747 else T[q] for v in range(256) if row_[0xE]>>v&1}
        elif p in(0x3E4,0x3E5,0x3E6,0x3E7,0x9F): R={0:1}
        elif p==0x6E0: R={ph:PH.get((q,ph)) or top(q) for ph in range(3)}
        elif p==0x739: R={v:sum(1<<fl for fl,li in LISTS if v in li) for v in range(256) if row_[0x739]>>v&1}
        else: raise SystemExit('start row: no relation known for the pair %03X %03X'%(p,q))
        out.append('alsopair 0 %d %d '%(p,q)+' '.join('%d %s'%(v,H%m) for v,m in sorted(R.items())))
        u=0
        for m in R.values(): u|=m
        assert q not in row_ or row_[q]==u or q==0x747,(hex(q),sh(H%row_[q]),sh(H%u)); row_[q]=u
    for c,z in sorted(row_.items()): out.append('alsofirst 0 %d '%c+H%z)
else:
    n_=0
    for ph in range(3):
        for fl,li in ((0,(0,3,5,7,9,0xB,0xD,0xF,0x11,0x13,0x15,0x17,0x19,0x1B,0x1D)),(1,(5,7,0xB,0xF,0x13,0x17,0x1B))):      # 073B: the page mark of the next entry of the enemy list has been used
            for c,z in ST: out.append('alsofirst %d %d '%(n_,c)+H%({0x739:mk(*li),0x73B:1<<fl}.get(c,z)))
            row_={c:({0x739:mk(*li),0x73B:1<<fl}.get(c,z)) for c,z in ST}
            for c in [0x6E0]+list(range(0x6E1,0x6FC)):
                z=1<<ph if c==0x6E0 else PH.get((c,ph)) or None
                if z is not None: out.append('alsofirst %d %d '%(n_,c)+H%z); row_[c]=z
            if opt.get('startrel','1')=='1':      # the relation of every carried pair, stated in the start row too (alsopair): without it the row is a plain product and the checker refuses the entry
                for p,q in CARRY:
                    if (p,q)==(0xE,0x747): R={v:E747[v] for v in range(256) if row_[0xE]>>v&1}
                    else:
                        if p not in row_: continue
                        R={v:row_.get(q,top(q)) for v in range(256) if row_[p]>>v&1}
                    out.append('alsopair %d %d %d '%(n_,p,q)+' '.join('%d %s'%(v,H%m) for v,m in sorted(R.items())))
                    if (p,q)==(0xE,0x747): out=[l for l in out if not l.startswith('alsofirst %d %d '%(n_,0x747))]; u=0; [u:=u|m for m in R.values()]; out.append('alsofirst %d %d '%(n_,0x747)+H%u)
            n_+=1
V=sum(1<<v for v in range(0x86) if v not in(0x3C,0x3D,0x41,0x45,0x49,0x4D,0x51,0x55))
for w in opt.get('assume','92B0:340').split(','):
    if w: q,v,*z_=w.split(':');out.append('assume %d %d %s'%(int(q,16),int(v,16),H%(mk(*(int(x,16) for x in z_[0].split('/'))) if z_ else V)))      # PC:CELL[:HEX/HEX/..], without a list the harmless values of 0340
if A2>=3 and not PART and opt.get('meas','1')=='1': out.append('assumeif %d 2 %s 768 %s'%(0xBCED,H%(FULL&~mk(0xC0)),H%mk(0x39,0x3E)))      # measuring point: a hit of row 12 while its low address byte would land on 0340
if opt.get('loader','stub')=='stub':      # the level loader as a promise: these bytes may take any value of their tables, nothing else is touched (R1 of one-one-gaps)
    ws=set(cells('0-8,F-14,16-1B,6E-73,87-8C,B6-BB,CF-D4,500-69F,6A1-6AD,6BC,729-732,734-735,75D'))
    out.append('stub %d %s 0'%(0x93FC,' '.join(H%sum(1<<i for i in range(256) if 256*k+i in ws) for k in range(8))))
if REAL:
    CH=(0x8212,0xAEDC,0xAEEA,0x92B0);nk=sum(1 for l in out if l.startswith('class '))
    def newclass(l):
        global nk
        out.append(l);nk+=1;return nk-1
    K1=newclass('class 1823 0 3 '+' '.join(H%x for x in (mk(0,4),mk(5,8),FULL&~mk(0,4,5,8))));K2=newclass('class 1829 0 %d '%len(LAP)+' '.join(H%mk(*x) for x in LAP) if not PART else 'class 1829 0 1 '+H%FULL);K3=newclass('class 1836 0 2 %s %s'%(H%mk(*range(0x60)),H%(FULL&~mk(*range(0x60)))))      # K3: the pole's column (072C 5E -> 60), where 0014 is counted up once (99CD)
    KC=[]
    if opt.get('cut')=='66':      # piece O1 ends with the first step of the loader's pair 66/67 (0725/0726/071F = 04/02/07): behind the record of columns 64/65 (04/02/00), the only one that can put 01 on 0398, and behind one more pass of the six places. In the label {071F = 02,07} x {0725 = 03,04} that is 06A0 = 02
        KC=[newclass('class 1696 0 2 %s %s'%(H%mk(2),H%(FULL&~mk(2))))];out+=['only %d 1823 %s'%(KC[0],H%mk(2,7)),'only %d 1829 %s'%(KC[0],H%mk(3,4)),'endgate 32855 3 1823 %s 1829 %s 1696 %s'%(H%mk(2,7),H%mk(3,4),H%mk(2))]
    if PART:      # the gate at the end of the piece: a = 02/00/00, b = 03/08/07, c = 04/02/07 (as cut=66)
        gk_,gl_=coltiles.state(PHI)[2:];gl_={0:mk(3),1:mk(2,7),2:mk(1,6),3:mk(0,4),4:mk(5,8)}[gl_]
        KC=[newclass('class 1696 0 2 %s %s'%(H%mk(gk_),H%(FULL&~mk(gk_))))];out+=['only %d 1823 %s'%(KC[0],H%gl_),'endgate 32855 2 1823 %s 1696 %s'%(H%gl_,H%mk(gk_))]
    out.extend('mainclass %d'%q for q in [K1,K2,K3]+KC)
    MP=sorted({int(x) for l in out if l.startswith('mainpc ') for x in l.split()[1:]}|{int(l.split()[1]) for l in out if l.startswith('segment ')})
    for p_ in MP:
        if p_ not in CH: out.append('skipk %d '%p_+' '.join(map(str,[K1,K2,K3]+KC)))
    newclass('class 1823 0 5 '+' '.join(H%x for x in P5)+' %d %d'%(0xAF92,0xAF92));newclass(('class 1829 0 %d '%len(LAP)+' '.join(H%mk(*x) for x in LAP) if not PART else 'class 1829 0 1 '+H%FULL)+' %d %d'%(0xAF92,0xAF92));newclass('class 1836 0 2 %s %s %d %d'%(H%mk(*range(0x60)),H%(FULL&~mk(*range(0x60))),0xAF92,0xAF92))      # the end of AEEA: old and new state of the loader side by side
    for c in (0x720,0x721): q_=newclass('class %d 1 0 %d %d'%(c,0x88AE,0x88AE));out.append('variant %d %d'%(0x88AE,q_))      # 88AE moves the address on
    if A2:
        HD=H%mk(0,7,0xE);E14=H%mk(0x0E,0xDE);R14=H%(FULL&~mk(0x0E,0xDE));RS=[mk(0x30,0x70,0xB0),mk(0x60,0xA0),mk(0xC0)] if not O1 else [mk(x) for x in HR];HC=[mk(v) for v in HCO];CL6='class 6 0 2 %s %s'%(E14,R14) if not O1 else 'class 6 0 %d '%(len(HC)+1)+' '.join(H%v for v in HC+[FULL&~sum(HC)]);RW=H%mk(0x60,0xA0) if not O1 else H%mk(*HR);RS=' '.join(H%x for x in RS+[FULL&~sum(RS)])
        for l_,c_ in (('class 2048 1 0 %d %d'%(0xE418,0xE41A),4),('class 2 1 0 %d %d'%(0xE41A,0xE41F),4),('class 2050 1 0 %d %d'%(0xE41B,0xE41B),4),(CL6+' %d %d'%(0xE41B,0xE41F),4),('class 2 1 0 %d %d'%(0xE421,0xE431),2050),(CL6+' %d %d'%(0xE421,0xE431),2050)):      # Mario's head test: the row of the map exact, column 14 mod 16 apart; the test's number (00, 07, 0E) stands in 0004 first and in Y afterwards
            q_=newclass(l_);out.append('only %d %d %s'%(q_,c_,HD))
        q_=newclass('class 2 0 %d %s %d %d %d %d %d %d'%(RS.count(' ')+1,RS,0xDCC4,0xDCE7,0xBCED,0xBD4B,0x8A6B,0x8B07));out.append('variant %d %d'%(0xBCED,q_));out.append('variant %d %d'%(0x8A6B,q_));out.append('variant %d %d'%(0x8A6D,q_))
        q_=newclass(CL6+' %d %d'%(0xDCC4,0xDCD8));out.append('only %d 2 %s'%(q_,RW))
        q_=newclass('class 2 0 %d %s %d %d'%(RS.count(' ')+1,RS,0xDFA1,0xDFAF));out.append('only %d 2050 %s'%(q_,HD))      # DFA1 is followed inside its caller: the same split there, for the head test only
        q_=newclass(CL6+' %d %d'%(0xDFA1,0xDFAF));out.append('only %d 2050 %s'%(q_,HD));out.append('only %d 2 %s'%(q_,RW))
        if O1:      # the cell that is hit, exact from the head test to the record of the bricks and what is put back (its address goes to list 1 and to 0340); an enemy's ground point (number 15) the same way, for E007: a bouncing block (23) under an enemy is cleared
            q_=newclass(CL6+' %d %d %d %d %d %d'%(0xDCD8,0xDCE7,0xBCED,0xBD4B,0x8A6B,0x8B07));out.append('only %d 2 %s'%(q_,RW))
            for p_ in (0xBCED,0x8A6B,0x8A6D): out.append('variant %d %d'%(p_,q_))
            q_=newclass('class 2048 1 0 %d %d'%(0xBDF6,0xBE01));out.append('variant %d %d'%(0xBDF6,q_))      # the list of item blocks, one version for each tile
            if opt.get('df8f','1')=='1':      # DF8F (compares the tile with 10/61/88/C4): tiles that can be hit apart from the solid ones, or one shared version answers "can be hit" for a pipe too
                HT_=mk(*[t for t in range(256) if t<(0x10,0x61,0x88,0xC4)[t>>6]]);q_=newclass('class 2048 0 2 %s %s %d %d %d %d'%(H%HT_,H%(FULL&~HT_),0xDF8F,0xDF92,0xDFB0,0xDFB9))
                for p_ in (0xDF8F,0xDFB0): out.append('variant %d %d'%(p_,q_))
                q_=newclass('class 2048 0 2 %s %s %d %d'%(H%HT_,H%(FULL&~HT_),0xDCC4,0xDCE4))      # the same at the head test itself
            q_=newclass('class 2048 0 2 %s %s %d %d'%(H%mk(0x23),H%(FULL&~mk(0x23)),0xE1B5,0xE1C7));out.append('variant %d %d'%(0xE1B5,q_))      # the bouncing block apart: A comes back from here
            for r_,o_ in (((0xE418,0xE41F),'4'),((0xE421,0xE431,0xE3A8,0xE3AC),'2050'),((0xDFF5,0xE007),'')):
                qa=newclass('class 2 0 %d '%(len(HR)+2)+' '.join(H%x for x in [mk(x) for x in HR]+[mk(0xD0,0xE0,0xF0),FULL&~mk(0xD0,0xE0,0xF0,*HR)])+' '+' '.join(map(str,r_)));qb=newclass(CL6+' '+' '.join(map(str,r_)));out.append('only %d 2 %s'%(qb,RW))
                if o_: out+=['only %d %s %s'%(q_,o_,H%mk(0x15)) for q_ in(qa,qb)]
        q_=newclass('class 2049 1 0 %d %d %d %d %d %d'%(0xBD02,0xBD0D,0xBE70,0xBED3,0xBED6,0xBEFF));out.append('variant %d %d'%(0xBE70,q_));out.append('variant %d %d'%(0x8F9E,nk))
        q_=newclass('class 1006 1 0 %d %d %d %d'%(0xBCED,0xBD9A,0xBDF6,0xBE40))
        for p_ in (0xBCED,0xBD84,0xBDF6,0xBE02,0xBE1F): out.append('variant %d %d'%(p_,q_))      # the place of the block (03EE) stays exact in a hit: else BE07 writes 03EC of one or the other place, and row 00 gets a waiting put-back (READ, e76r)
        newclass('class 2048 1 0 %d %d'%(0xBED1,0xBED1))      # what is written back into 0026: 00 (no block) apart from 01, 02 (block above the picture)
        newclass('class 2049 1 0 %d %d'%(0x8F9E,0x8FBB));newclass('class 2050 1 0 %d %d'%(0x8FA0,0x8FBB))      # the comparison with the top score: both counters exact
        for i in(0,1):
            q_=newclass('class %d 0 3 %s %s %s %d %d'%(0x3E4+i,H%mk(0x60,0xA0),H%1,H%(FULL&~mk(0,0x60,0xA0)),0xBEDD,0xBEF4) if not O1 else 'class %d 1 0 %d %d'%(0x3E4+i,0xBEDD,0xBEF6));out.append('only %d 2049 %s'%(q_,H%mk(i)))
            if O1: q_=newclass('class %d 1 0 %d %d'%(0x3E6+i,0xBEE2,0xBEF6));out.append('only %d 2049 %s'%(q_,H%mk(i)))      # the cell that is put back, exact
    if A2>=2:      # no head test in row 12: it needs 00B5 = 01, 00CE = CE and 009F < 0. Rows are kept apart by Mario's height, with his page 00B5 (above the picture | below it): 00-CD, CE-CF (rising or not), D0-FF. The rest are sets that the writer finds: at D0-FF he never rises, at CE-CF only between a stomp and the next movement
        NO3B=H%(FULL&~mk(3,0xB));NOX=H%(FULL&~mk(3)) if REST else NO3B;olds=[x for l in out if l.startswith('mainclass') for x in l.split()[1:]];UP=mk(0,*range(0x80,0x100));LOW=mk(*range(0xCE));EDGE=mk(0xCE,0xCF);NEG=mk(*range(0x80,0x100))
        SINK=PART and opt.get('sink','1')=='1'
        if PART: LOW=mk(*range(0xB0));EDGE=mk(*range(0xB0,0xC5))      # B0: on the ground; B1-B4: in the step in which he lands; B5-C4: fallen through the first ground row (does not really happen, src/floor.cpp), he lands on the second one
        KHS=[LOW,EDGE,FULL&~LOW&~EDGE] if not PART else [LOW,mk(0xB0),*([mk(*range(0xB1,0xB5)),mk(0xB5),mk(*range(0xB6,0xBE))] if SINK else [mk(*range(0xB1,0xBE))]),mk(0xBE,0xBF),mk(0xC0),mk(*range(0xC1,0xC5)),FULL&~LOW&~EDGE]      # ranges are enough (c1 kept every height apart: 1.47 million rows, not closed): from B1-BF with 04.xx he comes to C4 at most and lands on C0; small, his head reaches row B only from BE on, with the low digit 0-1 (harmless below 4)
        COARSE=(0x8212,0xAEDC,0xAEEA,0xAF01,0xB74F,0xBC85,0xC047,0xC8E0,0xD853,0xD931) if PART else ();KC=None      # the frame's own routines and the enemies: only 00-AF | B0 | B1-BD | BE-BF | C0 | C1-FF, without the sign of his speed. The head test takes the low digit of 00CE itself (E424), so small he hits row B when he rises AT BE or BF; he gets there only falling, and after a bounce (FC) he is at BC or below at the next test
        P2=A2>=3 and opt.get('pageff','1')=='1';TOP=mk(*range(0x80,0x100));KB=newclass('class 181 0 5 %s %s %s %s %s'%(H%2,H%1,H%mk(0xFF),H%(TOP&~mk(0xFF)),H%(FULL&~UP&~2)) if P2 else 'class 181 0 3 %s %s %s'%(H%2,H%UP,H%(FULL&~UP&~2)));KH=newclass('class 206 0 %d '%len(KHS)+' '.join(H%x for x in KHS));KN=newclass('class 159 0 2 %s %s'%(H%NEG,H%(FULL&~NEG)))
        for q_ in (KB,KH,KN): out.append('only %d 14 %s'%(q_,NOX if q_==KB else NO3B))      # NOX: with rest=1 a dying Mario (000E = 0B) keeps his page and the limit on his rise too
        out+=['only %d 181 %s'%(KH,H%2),'only %d 181 %s'%(KN,H%2),'only %d 206 %s'%(KN,H%EDGE),'mainclass %d %d %d'%(KB,KH,KN)]
        P0=opt.get('page0','cut');KP=[];KX=[]
        if PART: KC=newclass('class 206 0 6 %s %s %s %s %s %s'%(H%LOW,H%mk(0xB0),H%mk(*range(0xB1,0xBE)),H%mk(0xBE,0xBF),H%mk(0xC0),H%mk(*range(0xC1,0x100))));out+=['only %d 14 %s'%(KC,NO3B),'only %d 181 %s'%(KC,H%2),'mainclass %d'%KC]
        LEAN=P2 and HURT and opt.get('lean','0')=='1'      # lean=1: above the picture only what the limit needs. Page 00's greatest value (196,863) and page FF's (262,399) follow from the sets alone, so rising and falling, hurt and playing need no rows of their own in page 00; in page FF the hurt one does (196,863)
        RK=[]
        if REST:      # falling or dying: loader at rest or not, record waiting or not, and for the dying the old push (06FF, 03A1), one after the other, only at the waiting loop and in the frame of the step
            for g_ in (['14 '+NO3B,'181 '+H%mk(*range(2,0x80))],['14 '+H%mk(0xB)]):
                for c_,s_ in ((1823,1),(1853,LO),(1907,1))+(((1791,1),(929,1)) if len(g_)==1 else ()):
                    q_=newclass('class %d 0 2 %s %s'%(c_,H%s_,H%(FULL&~s_)));out+=['only %d %s'%(q_,y_) for y_ in g_]+['mainclass %d'%q_];g_.append('%d %s'%(c_,H%s_));RK.append(q_)
        if A2>=3:      # rows in which he rises at height CE/CF: only after a stomp in the same step. If he also touches a power-up then, the game stands still (0747 = FF .. C4) and the first step afterwards doesn't move him (001D = 00): his head may hit ground row 12 [PLANTED: plant12.cpp]. Harmless, because the clock's counter 0787 stands still too: no clock record waits then, and without one 62 or 57 bytes never wait. Kept apart: the steps FF FE FD FC of the countdown (a pile-up lasts four steps at most), the rest of it, none; and 001D = 00
            C7=[mk(0),mk(0xFF),mk(0xFE),mk(0xFD),mk(0xFC)];C7.append(FULL&~sum(C7));K7C=newclass('class 1863 0 2 %s %s'%(H%1,H%(FULL&~1)));KX=[K7C]      # up to e100 also 0747 by FF FE FD FC and 001D: not needed since KH0 (0300) keeps the rows with a clock record apart: with 0747 counting none is written, so those rows end with their pile-up; and 001D = 00 at CE/CF comes only with a freeze
           
            XE_=EDGE if not PART else FULL&~LOW&~EDGE      # O1: row C0 is never hit, these splits aren't needed
            for q_ in KX: out+=['only %d 14 %s'%(q_,NO3B),'only %d 181 %s'%(q_,H%2),'only %d 206 %s'%(q_,H%XE_),'only %d 159 %s'%(q_,H%NEG)]
            out.append('mainclass '+' '.join(map(str,KX)))
            H0=mk(*[x for x in range(256) if x%7==0 or (x>=10 and (x-10)%7==0)]);KH0=newclass('class 768 0 2 %s %s'%(H%H0,H%(FULL&~H0)))      # waiting bytes without a clock record: scores 14, turning colours 7, Mario's colours 7, a put-back 10 (only into an empty list). 39 and 3E are not among them, so a hit in row 12 with its low byte on 0340 needs a clock record (6). None is written while 0747 counts, and what waited before is gone after four steps
            out+=['only %d 14 %s'%(KH0,NO3B),'only %d 181 %s'%(KH0,H%2),'only %d 206 %s'%(KH0,H%XE_),'only %d 159 %s'%(KH0,H%NEG),'mainclass %d'%KH0]
            for p_ in (0x84C3,0x85F1,0x89E1,0x8A61,0x8A6B,0x8A6D,0x8F06,0x8F11,0xBB38,0xBBFE,0xBC27,0xBED4): out.append('variant %d %d'%(p_,KH0))      # all routines outside the main ones that may write 0300 [READ in e83 with whowrites]
        if P0=='cut': out.append('assumeif %d 181 %s 159 %s'%(0xBFF5,H%(FULL&~mk(0xFF)),H%NEG))      # named assumption: when he rises above the picture (page 00) he does not come to page FF. Without it or the sum below 00B5 counts down to 02 and he rises into the ground from below (e88)
        elif P0=='sum':      # the same as a limit on a sum: 256 x (page 00) + 256 x (255 - 00CE) + 43 x 256 x (pixels a step upwards) - 43 x 0433. It never grows while he rises: he moves at most 5 pixels and loses at least 1E/100 of his speed, and 43 x 1E is more than 5 x 256. From page 01 he comes with at most 132,821; above 00CE = 05 in page 00 it would have to be 140,544: so he never leaves page 00 upwards [CALCULATED]
            UP0=mk(*range(0xFB,0x100));fB=[65536 if b_==0 or b_>=0x80 and not P2 else 131072 if b_==0xFF else 196608 if b_==0xFE else 262144 if b_>=0x80 else 0 for b_ in range(256)];fC=[256*(255-c_) for c_ in range(256)];fV=[43*256*(256-v_) if v_>=0xFB else 43*256*5 if v_>=0x80 else 0 for v_ in range(256)];fQ=[43*(255-q0_) for q0_ in range(256)]
            for f_ in ([0]*256,fB,fC,fV,fQ): out.append('pfn '+' '.join(map(str,f_)))
            for n_,t_,src_ in (('rise',(1,2,3,4,0),(0,1,2,3,-1)),('riseH',(1,0,3,4,2),(0,1)),('riseQ',(1,2,3,0,4),(0,2)),('riseV',(1,2,0,4,3),(0,3))): out.append('psum %s 5 1 '%n_+' '.join('%d %d'%x for x in zip((181,206,159,1075,2048),t_))+' %d '%len(src_)+' '.join(map(str,src_))+' 14 '+NOX)      # the last three: the new height, fraction or speed still in A
            out+=['pat 0 32768 65529','pat 1 %d %d'%(0xBFED,0xBFED),'pat 2 %d %d'%(0xBFFB,0xBFFB),'pat 3 %d %d'%(0xC002,0xC002),'pcarry '+' '.join(map(str,sorted(WMARIO|{0xB855}|({0xEEE9,0xF0B0} if A2>=3 else set()))))]
            if not LEAN: KP=[newclass('class 159 0 2 %s %s'%(H%NEG,H%(FULL&~NEG)))];out+=['only %d 14 %s'%(KP[0],NOX),'only %d 181 %s'%(KP[0],H%UP),'mainclass %d'%KP[0]]      # above the picture: rising or not
            if P2 and opt.get('k07','1')=='1': K07=newclass('class 14 0 2 %s %s'%(H%mk(7),H%(FULL&~mk(7))));KP.append(K07);out.append('mainclass %d'%K07)      # 000E = 07 is the first step of play only: 00B5 = 01, 009F = 00 [READ B069-B0E5]. Joined with 08 in one row it would come above the picture too, and there it has a touch with an old 03D0 (B04A leaves without F180, then 000E = 08) and any 079E: hurt in page FF (e120)
            B_=[0,0x1E,0x20,0x28,0x60,0x70,0x90,0xA0,0xD8,0xE0,0xE2,0x100]
            for q_ in (newclass('class 0 1 0 %d %d'%(0xBFE4,0xC002)),newclass('class 1075 0 %d '%(len(B_)-1)+' '.join(H%mk(*range(x,y)) for x,y in zip(B_,B_[1:]))+' %d %d'%(0xBFE4,0xC002))): out+=['only %d 2049 %s'%(q_,H%1),'only %d 14 %s'%(q_,NOX),'only %d 181 %s'%(q_,H%(mk(0,0xFE,0xFF) if P2 else 1)),'only %d 159 %s'%(q_,H%NEG)]      # force exact, fraction cut where the carry changes
            if P2: q_=newclass('class 2048 1 0 %d %d'%(0xBFF3,0xBFF3));out+=['only %d 2049 %s'%(q_,H%1),'only %d 14 %s'%(q_,NOX)]      # the new page stands in A only: "page stays" and "page minus one" would be joined there (the carry is no longer looked at), and with them the heights 00-FF (e118; start lane, d9)
            out.append('sharpif %d 2 2049 %s 14 %s'%(0xBFDC,H%1,NOX))      # the carry of his height's fraction is known: without it the new height and the new page are open at every step, and page 01 becomes 00 or 80-FF at any height (e93-e95). With it he leaves page 01 upwards only from 00CE = 00-04
            if A2>=3 and opt.get('ground','1')=='1': K0F=newclass('class 1801 0 2 %s %s'%(H%1,H%(FULL&~1)));KP.append(K0F);out+=['only %d 14 %s'%(K0F,NO3B),'mainclass %d'%K0F,'variant %d %d'%(0x810E,K0F)]      # 0709 = 00 (the force while he rises) only until his first jump or fall (B370 B390 B4E7 write 1E and more). Until then he has never left the ground: 009F = 00 and 0791 = 00, so no stomp (D8F9-D911). Without rows of their own he could rise with force 00, for ever and through the top (e101-e107). The timer loop 810E needs a version for them too, or it hands them the stomp timer 0791 of all others (e116)
            if A2>=3 and not P2: K1A=newclass('class 29 0 2 %s %s'%(H%1,H%(FULL&~1)));KP.append(K1A);out+=['only %d 14 %s'%(K1A,NO3B),'only %d 181 %s'%(K1A,H%1),'mainclass %d'%K1A]      # above the picture 001D = 00 comes only from a power-up touched there (D847-D94A), and lasts until DC64 runs once: in that step he can jump off in mid-air (B48D, B4F9). Touched only from 00CE = DC down, and from there a jump stays below the limit (140,543 at most); mixed with rows higher up it doesn't (e109)
            if A2>=3: out.append('variant %d %d'%(0xD948,newclass('class 2048 0 3 %s %s %s %d %d'%(H%mk(0xA),H%mk(0xB),H%(FULL&~mk(0xA,0xB)),0xD946,0xD948))))      # "hurt" (A = 0A) and "dies" (A = 0B, 009F := FC) run together at D946, just before 000E is written: without the split a hurt Mario gets the dying one's speed upwards (e112, e113)
            if not P2: K3=newclass('class 976 0 2 %s %s'%(H%mk(*range(0xF0,0x100)),H%mk(*range(0xF0))));KP.append(K3);out+=['only %d 14 %s'%(K3,H%(FULL&~mk(0,3,4,5,0xB))),'only %d 181 %s'%(K3,H%1),'mainclass %d'%K3]      # above the picture an enemy can be touched only with 03D0 below F0 (DC41), and that is so only from 00CE = E1 down (F239-F22B): one step later he is at DC or below, where a stomp can't carry him over the top (129,493 at most)
            if not P2: q_=newclass('class 206 0 2 %s %s %d %d %d %d'%(H%mk(*range(0xE1,0x100)),H%mk(*range(0xE1)),0xF180,0xF186,0xF1C0,0xF1D6));out+=['only %d 181 %s'%(q_,H%1),'variant %d %d'%(0xF180,q_)]
            if not P2: q_=newclass('class 206 0 2 %s %s %d %d %d %d'%(H%mk(*range(0xE1,0x100)),H%mk(*range(0xE1)),0xF1D7,0xF1E2,0xF239,0xF26C));out+=['only %d 181 %s'%(q_,H%1),'only %d 2049 %s'%(q_,H%1),'variant %d %d'%(0xF1D7,q_),'variant %d %d'%(0xF239,q_)]
            if P2:      # above the picture rows are kept apart by hurt (0A) | power-up touched (09, 0C) | playing. A hurt Mario goes on moving while the others stand still (0747 = EF-C9), so he can come into page FF then, and at the end of the standstill 03D0 may be an old value (text below). But 079E is 08 from the hurt on and stands still too, so he can't be hurt a second time there: one bounce or one power-up in page FF, at most 262,357 of the 272,896 that page FD needs. Page FE is only reached while playing, where 03D0 is fresh (e119)
                KE=newclass('class 14 0 3 %s %s %s'%(H%mk(0xA),H%mk(9,0xC),H%(FULL&~mk(9,0xA,0xC))));out+=['only %d 14 %s'%(KE,NO3B),'only %d 181 %s'%(KE,H%(mk(0xFF) if LEAN else mk(0,0xFF))),'mainclass %d'%KE]
                
                if not HURT: K79=newclass('class 1950 0 2 %s %s'%(H%mk(8),H%(FULL&~mk(8))));out+=['only %d 14 %s'%(K79,H%mk(0xA)),'only %d 181 %s'%(K79,H%1),'mainclass %d'%K79]      # hurt in page 00: 079E = 08. Rows from page 01 don't know it (hurt and playing share a row there), but they come with 132,607 at most and never reach page FF
                K3=newclass('class 976 0 2 %s %s'%(H%mk(*range(0xF0,0x100)),H%mk(*range(0xF0))));out+=['only %d 14 %s'%(K3,H%(FULL&~mk(0,3,4,5,0xB))),'only %d 181 %s'%(K3,H%mk(0xFF)),'mainclass %d'%K3,'widen 1950 2 %s %s'%(H%mk(8),H%mk(*range(9))),'widen 1937 2 %s %s'%(H%1,H%FULL)];KP+=[KE,K3]+([] if HURT else [K79])      # page FF: touched only with an old 03D0
            if P2:      # page FF: F180 always gives F0-FF there, so nothing can be touched. Page 00 is different: the loader's column record can overwrite 03D0 at the end of a step (0340 = 72-85 after a pile-up), and in the step in which a standstill ends (B273) the touch test reads that old value. So one stomp or one power-up a standstill is possible at any height of page 00; the jump or bounce from there ends in page FF (at most 196,863 of the 207,360 that page FE needs) (e112-e117)
                q_=newclass('class 181 0 2 %s %s %d %d %d %d'%(H%TOP,H%(FULL&~TOP),0xF180,0xF186,0xF1C0,0xF1D6));out.append('variant %d %d'%(0xF180,q_))
                q_=newclass('class 181 0 2 %s %s %d %d %d %d'%(H%TOP,H%(FULL&~TOP),0xF1D7,0xF1E2,0xF239,0xF26C));out+=['only %d 2049 %s'%(q_,H%1),'variant %d %d'%(0xF1D7,q_),'variant %d %d'%(0xF239,q_)]
            if A2>=3 and not PART:      # 070B = 01 (he is growing or shrinking, B25D) is over before the countdown ends: 070D counts to 0A, one in every step whose number 0009 divides by four (F0B0). So 0747 + 4 x 070D + (0009 mod 4) never gets smaller while 070B = 01: at least F9 (growing, ends at C4) or F1 (hurt, ends at C8), and with 070D at most 9 that is more than the end allows [CALCULATED]. growA holds from the count to the next step, growB from the step's number (8119) to the count
                for f_ in ([-v_ for v_ in range(256)],[-4*v_ for v_ in range(256)],[-(v_&3) for v_ in range(256)],[-(((v_-1)&3)+1) for v_ in range(256)],[-100000]+[0]*255): out.append('pfn '+' '.join(map(str,f_)))
                out+=['psum growA 4 0 1863 5 1805 6 9 7 1803 9 3 4 5 -1 -1','psum growB 4 0 1863 5 1805 6 9 8 1803 9 3 5 4 -1 -1','pat 4 32768 65529','pat 5 %d 65529'%0x811B]
                newclass('class 1803 1 0 %d %d %d %d'%(0xB236,0xB244,0xB248,0xB268));q_=newclass('class 1803 1 0 %d %d'%(0xEEE9,0xEEE9));out.append('variant %d %d'%(0xEEE9,q_))
                EV=mk(*range(0,256,2));M4=mk(*range(0,256,4));q_=newclass('class 9 0 2 %s %s %d %d'%(H%EV,H%(FULL&~EV),0xEEF0,0xEEF1));out.append('only %d 1803 %s'%(q_,H%2))
                newclass('class 1805 1 0 %d %d'%(0xF0B3,0xF0C5));newclass('class 9 0 3 %s %s %s %d %d'%(H%M4,H%(EV&~M4),H%(FULL&~EV),0xF0B5,0xF0C5))
        # K5: his falling speed 009F ends at 04, or at 05 for one step: 04.70-7F and the force 90 (070A after a jump at full speed) make 05.00-0F, and the next step puts 04.00 back (C004-C015). Kept as rows 04 (0433 below 80) and 05 (0433 below 10, force 90); without them it counts on to 7F and then 80, that is upwards (e87)
        F4=mk(4);F5=mk(*range(5,0x80));f9=(H%mk(0x90),H%(FULL&~mk(0x90)));K5S=(H%F4,H%F5,H%(FULL&~F4&~F5));K5L=[]
        if FALL=='main': K5=newclass('class 159 0 3 %s %s %s'%K5S);out.append('only %d 14 %s'%(K5,NO3B));out.append('mainclass %d'%K5);K5L=[K5]
        else:      # the same three sets only on the way from the force to the new speed; elsewhere the pairs (009F,0433) and (009F,070A) carry the relation
            q_=newclass('class 159 0 3 %s %s %s'%K5S+' %d %d'*4%(0xB36D,0xB375,0xB376,0xB3AB,0xB3AC,0xB3C6,0xBF4D,0xBF62))
            for p_ in (0xB36D,0xB376,0xB3AC,0xBF4D): out.append('variant %d %d'%(p_,q_))
            q_=newclass('class 159 0 3 %s %s %s'%K5S+' %d %d'*2%(0xBFAD,0xBFB3,0xBFD7,0xC018));out.append('only %d 2049 %s'%(q_,H%1))
            for p_ in (0xBFAD,0xBFD7): out.append('variant %d %d'%(p_,q_))
        q_=newclass('class 1802 0 2 %s %s %d %d %d %d'%(f9+(0xB36D,0xB375,0xB378,0xB3AB)));out.append('variant %d %d'%(0xB36D,q_))
        q_=newclass('class 1801 0 2 %s %s %d %d %d %d'%(f9+(0xB3AC,0xB3C6,0xBF4D,0xBF62)))
        for p_ in (0xB3AC,0xBF4D): out.append('variant %d %d'%(p_,q_))
        q_=newclass('class 0 0 2 %s %s %d %d %d %d'%(f9+(0xBFAD,0xBFB3,0xBFD7,0xC002)))
        for p_ in (0xBFAD,0xBFD7): out.append('variant %d %d'%(p_,q_))
        q_=newclass('class 1075 0 3 %s %s %s %d %d'%(H%mk(*range(16)),H%mk(*range(0x70,0x80)),H%(FULL&~mk(*range(16))&~mk(*range(0x70,0x80))),0xBFE4,0xC002));out+=['only %d 2049 %s'%(q_,H%1),'only %d 159 %s'%(q_,H%mk(4,5))]
        mp=sorted({int(x) for l in out if l.startswith('mainpc') for x in l.split()[1:]})
        for p_ in mp:
            if p_ not in MAINM: out.append('skipk %d %s'%(p_,' '.join(map(str,[KB,KH,KN]+([KC] if PART else [])+KP+K5L+KX+([KH0] if A2>=3 and p_ not in (0x8082,0x9131) else [])))))
        for p_ in COARSE: out.append('skipk %d %d %d'%(p_,KH,KN))
        out.append('mainpc '+' '.join(map(str,INNER+(0xB855,))))
        if A2>=3 and opt.get('mainx','1')=='1': out.append('mainx %d %d'%(0xBFAD,0xBFD7))      # gravity and movement are shared with enemies and blocks (X not 00): there Mario's classes don't hold, or his bytes are multiplied out for nothing (p1, p2: 2.2 million choices at BFAD)
        if RK: out+=['skipk %d %s'%(p_,' '.join(map(str,RK))) for p_ in sorted({int(x) for l in out if l.startswith('mainpc') for x in l.split()[1:]}|{int(l.split()[1]) for l in out if l.startswith('segment ')}) if p_ not in (0x8212,0xAEDC,0xAEEA)]
        for p_ in INNER: out.append('skipk %d %s'%(p_,' '.join([x for x in olds if x!='75' or p_ not in WE]+[str(x) for x in ([] if p_ in WE|{0xB329} else KX)+([KH0] if A2>=3 and p_ not in (0xC047,0xC8E0,0xD853,0xD931,0xDC64,0xBCED,0xBD9B,0xBE02) else [])])))      # 0747 and 001D only matter in those that may write them or 000E, and in B329, which reads 070B; elsewhere the caller keeps its own (e92: 2.4 million choices at BFD7 for a block)
        if A2>=3 and opt.get('free','1')=='1':      # C047 for a place that is not in use has nothing to do with Mario: 330 of the 378 versions and 93 % of the rows of e83 are such, and every split of his state multiplied them (e99: 4,600 versions). So his splits hold there only for a place in use
            ALLK=([KB,KC] if PART else [KB,KH,KN])+KP+KX+[KH0];cl_=[l for l in out if l.startswith('class ')];on_={}
            for l in out:
                w_=l.split()
                if w_[0]=='only' and int(w_[1]) in ALLK: on_.setdefault(int(w_[1]),[]).append(' '.join(w_[2:]))
            out.append('skipk %d %s'%(0xC047,' '.join(map(str,ALLK))))
            for x_ in range(6):
                for k_ in ALLK:
                    q_=newclass(cl_[k_]);out+=['only %d %s'%(q_,y_) for y_ in on_.get(k_,[])]+['only %d 2049 %s'%(q_,H%mk(x_)),'only %d %d %s'%(q_,0xF+x_,H%(FULL&~1)),'variant %d %d'%(0xC047,q_)]
        out.append('skipk %d %s'%(0xB855,' '.join([x for x in olds if x!='75']+[str(x) for x in [KB,KH,KN]+([KC] if PART else [])+KP+K5L+KX])))
        out=[' '.join([x for i,x in enumerate(l.split()) if i<5 or x!='75']) if l.startswith('segment %d '%0xAF01) else l for l in out]      # the stretch AF01-AF10 (the six places) may write 000E
        q_=newclass('class 159 0 2 %s %s %d %d'%(H%NEG,H%(FULL&~NEG),0xBFE9,0xC002));out.append('only %d 2049 %s'%(q_,H%1))      # rising or falling stays apart from the sign byte 0007 to the new page 00B5
        S1=mk(0xFB,0xFC);S2=mk(*range(4));S3=S2|mk(*range(0xFB,0x100));WV=(S1,S2,S2|mk(4,5),mk(4),S3,S3|mk(4,5),FULL) if not PART else (S1,S2,mk(4),S2|mk(4),S2|mk(4,5),S2|S1,S2|mk(4)|S1,*((S2|mk(4,5)|S1,) if SINK else ()),S3,S3|mk(4,5),FULL);out.append('widen 159 %d '%len(WV)+' '.join(H%x for x in WV))      # gravity adds one a step: without this his speed grows value by value at the waiting loop (e86: 900 s). FB, FC stay alone: that is all he can have at CE-CF when he rises
        out.append('widen 1863 5 %s %s %s %s %s'%(H%1,H%mk(*range(0xFC,0x100)),H%mk(*range(0xC0,0xFC)),H%mk(0,*range(0xC0,0x100)),H%FULL));out.append('widen 1927 2 %s %s'%(H%mk(*range(1,0x19)),H%mk(*range(0x19))));out.append('widen 1924 1 %s'%(H%mk(*range(0x11))));out+=(['widen %d 2 %s %s'%(c_,H%1,H%mk(*range(0x31))) for c_ in range(0x12C,0x132)] if PART else [])      # the countdown 0747, the clock step 0787 and the block timer 0784: one value a step otherwise (e90: a million visits in 20 s for 0747 alone)
        WC=(LOW,*(KHS[1:-1] if not SINK else (mk(0xB0),mk(0xB5),mk(*range(0xB6,0xBE)),mk(*range(0xB1,0xBE)),mk(0xBE,0xBF),mk(0xC0),mk(*range(0xC1,0xC5)))))+(() if P2 else (mk(*range(0xE1,0x100)),mk(*range(0xDC,0x100))))+(FULL&~LOW&~EDGE,FULL);out.append('widen 206 %d '%len(WC)+' '.join(H%x for x in WC))      # E1 and DC: the heights above the picture where he can still be touched (03D0 below F0; one step later). Straight to D0-FF a jump in mid-air would start 12 pixels too high for the sum (e110)
        KE_=' '.join(H%x for x in(KHS if PART else [LOW,FULL&~LOW]));KE_='%d '%(len(KHS) if PART else 2)+KE_;q_=newclass('class 206 0 '+KE_+' %d %d'%(0xE3E9,0xE3E9));out.append('variant %d %d'%(0xE3E9,q_))      # the tile test at his head knows whether the height is below CE
        q_=newclass('class 206 0 '+KE_+' %d %d'%(0xE3F0,0xE431));out.append('only %d 2049 %s'%(q_,H%1));out.append('variant %d %d'%(0xE3F0,q_))      # and so does the part that all tile tests share, or it hands row 12 back to every height (e93)
    if opt.get('flag14','1')=='1':      # 0014 (place 5 in use) is counted up once, at the pole's column (99CD): a routine that may write 0014 needs its own version for 00/01, or it hands the 02 from behind the pole back to rows before it. The list is from whowrites.cpp
        W14=(0x8212,0x92B0,0x93FC,0xAEDC,0xAEEA,0xAF01,0xB04A,0xB069,0xB0E9,0xB245,0xB269,0xBC85,0xBCED,0xBD9B,0xBDD2,0xBDD5,0xBDD8,0xC047,0xC8E0,0xC998,0xD67A,0xD853,0xDC64,0xE6D2,0xE87D)
        q_=newclass('class 20 0 2 %s %s '%(H%mk(0,1),H%(FULL&~mk(0,1)))+' '.join('%d %d'%(x,x) for x in W14))
        for x in W14: out.append('variant %d %d'%(x,q_))
    if opt.get('high','1')=='1':      # an enemy's ground check (DFC1) goes on only for heights 06-C1 (E15B: 00CF + 3E >= 44): then 0002 is F0 or 00-B0 and the store at E007 stays inside the map. Without the split 0002 = D0 looks possible and 05D0 + D0 is 06A0
        HI=mk(*range(6,0xC2))
        for i in range(6):
            q_=newclass('class %d 0 2 %s %s %d %d %d %d %d %d %d %d %d %d'%(0xCF+i,H%HI,H%(FULL&~HI),0xE15B,0xE162,0xDFC7,0xE007,0xE1AE,0xE1B4,0xE388,0xE391,0xE3A5,0xE3AC));out.append('only %d 8 %s'%(q_,H%mk(i)));out.append('variant %d %d'%(0xE1AE,q_));out.append('variant %d %d'%(0xE388,q_));out.append('variant %d %d'%(0xE15B,q_))
            q_=newclass('class %d 0 2 %s %s %d %d'%(0xCF+i,H%HI,H%(FULL&~HI),0xE3F0,0xE431));out.append('only %d 2049 %s'%(q_,H%mk(i+1)));out.append('variant %d %d'%(0xE3F0,q_))
    out.append('chain '+' '.join(map(str,CH)));out.append('chaincells '+' '.join(map(str,LOADER)));out.append('seed '+' '.join(map(str,LOADER)))
    out.append('trace %d %d'%(0x93FC,0x9BF5));out.append('tracein %d %d %d'%(0x93FC,0x8E04,0x8E16))
    out.append('tracecells 2048 2050 2049 '+' '.join(map(str,list(range(9))+[c for c in LOADER if c not in(0x6A0,0x71F,0x720,0x721,0xE7,0xE8)]+list(range(0x1E8,0x1F8)))))
    out.append('forget '+' '.join(map(str,range(0x500,0x6A0))))
    out.append('enter %d '%0x93FC+' '.join(map(str,sorted([0x772,0x14]+LOADER))));out.append('enter %d 1906 1696 1829 1830'%0x92DB)
    if opt.get('col')=='1':      # colours exact: 88AE and 896A followed with the loader's cells (columns buffer, position, colours), as 93FC
        out.append('trace %d %d'%(0x88AE,0x89BF))
        out+=['tracex %d %d 0 2049'%(0x88AE,0x8969),'tracex %d %d 2050'%(0x88B5,0x88CE),'tracex %d %d 2050'%(0x8941,0x8969),'tracex %d %d 2050'%(0x896A,0x89BF)]      # the place in list 2 (0340, 0000, X or Y) doesn't keep the rows apart: up to 40 values, and nothing but the addresses in the list depends on them
        out.append('track '+' '.join(map(str,range(0x3F9,0x400))))
        for p_ in (0x88AE,0x896A): out.append('enter %d '%p_+' '.join(map(str,sorted([0x772,0x340]+LOADER))))
        for c_ in (0x6A0,0x725): q_=newclass('class %d 1 0 %d %d %d %d'%(c_,0x88AE,0x88AE,0x896A,0x896A));out.append('variant %d %d'%(0x896A,q_));out.append('variant %d %d'%(0x88AE,q_))      # one version of the colour record for each pair of columns
    else:
        for p_ in (0x88AE,0x896A): out.append('enter %d 1906 832 1824 1825'%p_)
    out.append('endat 32855 1 1829 '+H%mk(16));out.append('attach %d'%0x92B0);out.append('beginlabel')
    out.append('label 1823 '+' '.join(H%x for x in P5));out.append('label2 1829 '+' '.join(H%mk(*x) for x in LAP))
    for j,x in enumerate(LAP):
        for i in range(5):
            q_=[s_ for s_ in LS if s_[0x725] in x and loadertab.ph(s_[0x71F])==i]
            for c in LOADER:
                if c==0x6A0: continue
                R={}
                for s_ in q_: R[s_[0x6A0]]=R.get(s_[0x6A0],0)|1<<s_[c]
                if c in(0x72D,0x72E) and x[0]>=0xB: R={k:v|1 for k,v in R.items()}      # after the bonus room the two are 00, never 38/36 (check-exits/FACTS.md section 2: they are read only for a loader object in use, and from page 0B on 0730 = 0731 = FF)
                out.append('strict %d 0 1696 %d '%(i+5*j,c)+' '.join('%d %s'%(v,H%m) for v,m in sorted(R.items())))
    out=[l for l in out if not(l.startswith('alsofirst 0 ') and int(l.split()[2]) in LOADER)]
    S0=LS[0]
    if opt.get('lpage'):      # small test book: only the loader states of one page 0725, ends with the next page; Mario starts at 00 (row 0) or plays anywhere on page 01 (row 1). For everything about Mario and the enemies that doesn't depend on the loader (main, 24 December 22:15)
        S0=next(s_ for s_ in LS if s_[0x725]==int(opt['lpage'],16));out.append('endat 32855 1 1829 '+H%mk(int(opt['lpage'],16)+1))
    for c in LOADER: out.append('alsofirst 0 %d %s'%(c,H%(1<<S0[c])))
    if opt.get('lpage'): sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)));import o2rows;out=o2rows.wide(out,CARRY)
if opt.get('o2'):      # pieces O1 (o2=1: tables only) and O2 (o2=2: its start rows too): o2rows.py
    sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)));import o2rows;out=o2rows.tables(out)
    if opt['o2']=='2': out=o2rows.rows(out,CARRY)
out=[l for l in out if not l.startswith('own ')];o_=sorted({int(l.split()[1]) for l in out if l.startswith('top ')});out.append('own '+' '.join(map(str,o_)))      # every fact of the table needs an owner in the checker: the book shows that no step breaks it
if DEAD:      # 03 (pipe) and 0B (dying) in sets of their own, or the end for 0B doesn't apply
    k_=-1
    for i_,l in enumerate(out):
        if l.startswith('class '):
            k_+=1
            if k_==75:
                w=l.split();assert w[1]=='14' and w[3]=='4' and int(w[6],16)==mk(3,0xB),l[:80]
                out[i_]=' '.join(w[:3]+['5']+w[4:6]+[H%8,H%mk(0xB)]+w[7:])
if PART and opt.get('cam','1')=='1':      # the camera (proof/camera/FACTS.md, S3a): 256*071A + 071C - 073D - 16*column - g = -384 (g = 0, 16, 32 for 071F = 0, 1-4, 5-8) and 073D + f(071F) <= 23 (f = -8, 3k), both as limits on sums. With them the pages of both edges are constant in a piece and his place is known: B000-B033 keeps x between the left edge and the right edge
    G_=lambda p_:0 if p_==0 else 16 if p_<=4 else 32;FB_=lambda p_:-8 if p_==0 else 3*p_
    ST_=[(16*s_[0x725]+s_[0x726],s_[0x71F],s_[0x6A0]) for s_ in LS if coltiles.order(s_)<PHI]
    C0=min(16*L_+G_(p_)-384 for L_,p_,_ in ST_);C1=max(16*L_+G_(p_)-384+23-FB_(p_) for L_ in [max(l_ for l_,_,_ in ST_)] for p_ in {p_ for _,p_,_ in ST_})+5      # least and greatest camera, the scroll of a step (3) included, and 2 because the start row knows 071C and 073D only as two sets of three values
    assert C0>>8==C1>>8 and (C0+255)>>8==(C1+255)>>8,(hex(C0),hex(C1));RG=lambda a_,b_:mk(*range(a_,b_+1));CP=C0>>8;R0,R1=C0+255,C1+255
    out=[l for l in out if not(l.startswith('top ') and int(l.split()[1]) in (0x71A,0x71B,0x71C,0x71D,0x73D,0x57,0x6FF,0x3A1))]
    for c_,z_ in ((0x71A,mk(CP)),(0x71B,mk(R0>>8)),(0x71C,RG(C0&255,C1&255)),(0x71D,RG(R0&255,R1&255)),(0x73D,RG(0,0x22)),(0x57,RG(0,0x2A)|RG(0xD6,0xFF)),(0x6FF,RG(0,3)|RG(0xFD,0xFF)),(0x3A1,1)): out.append('top %d '%c_+H%z_)
    XF=lambda a_,b_:{p_:RG(max(a_-256*p_,0),min(b_-256*p_,255)) for p_ in range(max(a_,0)>>8,(b_>>8)+1)}
    XT,XL=XF(C0-1,R1+1),XF(C0-4,R1+4)      # his place between two steps and inside a step
    # three forms: after the clamp | after a push by one pixel (DF4B) | after the movement (at most 3)
    for Z_ in (XF(C0,R1),XT,XL): out.append('canon 109 134 '+' '.join('%d %s'%(p_,H%z_) for p_,z_ in Z_.items()))
    out+=['low %d 109 134'%p_ for p_ in (0xB15F,*range(0xDF81,0xDF8B))]      # the second form after a push and after the tile test DC64 (B15F: the first ordinary step behind the return; at a call or a return itself the form may not change). So the narrow form lives only from the clamp (B033) to the push, and no call gets two forms (two forms at a call = no pair at all)
    out+=['carry 109 134','track 109 134 1853','keep 109 '+' '.join(map(str,sorted((WMARIO|{0x8057,0x9131,0xAF93,0xBF09,0xDF4B,0xF1F6,0xE3E9,0xE3F0,0xB855,0xB35A,0xBF0F})))),'top 109 '+H%mk(*XL)]
    out+=['widen 1820 1 '+H%RG(C0&255,C1&255),'widen 1821 1 '+H%RG(R0&255,R1&255),'widen 1853 1 '+H%RG(0,0x1F),'widen 1855 1 '+H%FULL]
    fn_=sum(1 for l in out if l.startswith('pfn '));ps_=sum(1 for l in out if l.startswith('psum '));LK={k_:L_ for L_,_,k_ in ST_}
    if 0 in LK: LK[0x20]=LK[0]
    KG=max(LK.values())
    for f_ in ([v_ for v_ in range(256)],[-v_ for v_ in range(256)],[-16*LK.get(v_,0) for v_ in range(256)],[-G_(v_) if v_<=8 else 0 for v_ in range(256)],[FB_(v_) if v_<=8 else 0 for v_ in range(256)]): out.append('pfn '+' '.join(map(str,f_)))
    v_,n_,l_,g_,b_=range(fn_,fn_+5);cam,camD,camC,bb,bbA=range(ps_,ps_+5)
    out+=['psum cam 4 0 1820 %d 1853 %d 1696 %d 1823 %d 4 %d %d %d -1 -1'%(v_,n_,l_,g_,cam,camD,camC),'psum camD 4 0 1820 %d 2048 %d 1696 %d 1823 %d 2 %d %d -1'%(v_,n_,l_,g_,cam,camD),'psum camC 4 0 2048 %d 1853 %d 1696 %d 1823 %d 2 %d %d -1'%(v_,n_,l_,g_,cam,camC)]
    out+=['psum rest 2 0 1853 %d 1823 %d 3 %d %d -1 -1'%(v_,b_,bb,bbA),'psum restA 2 0 2048 %d 1823 %d 2 %d %d -1'%(v_,b_,bb,bbA)]
    AD_=' %d %d %d %d %d %d'%(0xAFCC,0xAFCC,0xAF85,0xAF85,0xAF87,0xAF87)
    out+=['pat %d 32768 65529'%cam,'pat %d'%camD+AD_,'pat %d %d %d'%(camC,0xAFD4,0xAFD4),'pat %d 32768 65529'%bb,'pat %d'%bbA+AD_,'pbig %d %d'%(0xAF80,0xAF92),'pcarry %d %d %d'%(0xAF93,0x92B0,0x92DB)]      # no pfirst: it doesn't reach the start rows of alsofirst; at phase 7 the sets alone give both limits (-894 and 23)
    if SINK:      # below the first ground row he is slow: 256 x 009F + 0433 <= V(00CE) at the end of every step (w/sinkv.py), so he lands on the second row (C0-C4) and never gets below it, and no head reaches row B0 rising. The writer adds up along the movement BFD7-C018: sink with the new height still in A (sinkH), the new fraction in A (sinkQ), the new speed in A (sinkV). b5: 009F = 03 never at 00CE = B5
        import sys as sy_;sy_.path.insert(0,'$WORK/gen/scouts/sub4k/wf/one-one-failures/proof/first/w');sy_.dont_write_bytecode=True;import sinkv;VT,LO_=sinkv.table();assert LO_==0xC4
        fn_=sum(1 for l in out if l.startswith('pfn '));ps_=sum(1 for l in out if l.startswith('psum '))
        for f_ in ([-v_ for v_ in VT],[256*(v_ if v_<128 else v_-256) for v_ in range(256)],list(range(256)),[1 if v_==3 else 0 for v_ in range(256)],[0 if v_==0xB5 else -1 for v_ in range(256)]): out.append('pfn '+' '.join(map(str,f_)))
        v_,s_,i_,g_,w_=range(fn_,fn_+5);S0_=ps_;WCN=' 14 '+NO3B
        out+=['psum sink 3 0 206 %d 159 %d 1075 %d 5 %d %d %d %d -1%s'%(v_,s_,i_,S0_,S0_+1,S0_+2,S0_+3,WCN),'psum sinkH 3 0 2048 %d 159 %d 1075 %d 3 %d %d -1%s'%(v_,s_,i_,S0_,S0_+1,WCN),'psum sinkQ 3 0 206 %d 159 %d 2048 %d 3 %d %d -1%s'%(v_,s_,i_,S0_,S0_+2,WCN),'psum sinkV 3 0 206 %d 2048 %d 1075 %d 3 %d %d -1%s'%(v_,s_,i_,S0_,S0_+3,WCN),'psum b5 2 0 159 %d 206 %d 2 %d -1%s'%(g_,w_,S0_+4,WCN)]
        out+=['pat %d 32768 65529'%S0_,'pat %d %d %d'%(S0_+1,0xBFED,0xBFED),'pat %d %d %d'%(S0_+2,0xBFF8,0xBFFB),'pat %d %d %d'%(S0_+3,0xC000,0xC002),'pat %d 32768 65529'%(S0_+4)]
        q_=newclass('class 159 1 0 %d %d'%(0xBFD7,0xC018));out+=['only %d 2049 %s'%(q_,H%1),'only %d 181 %s'%(q_,H%2),'only %d 206 %s'%(q_,H%EDGE),'variant %d %d'%(0xBFD7,q_)]      # his speed exact while he moves near and below the ground
        # the carry at BFDC (fraction 0416 + 0433) is exact already: line `sharpif 49116 2 2049 .. 14 ..` above. A second line for the same address would add its conditions to the first one (and), not stand beside it
    newclass('class 2050 1 0 %d %d'%(0xAFC4,0xAFD1))      # how far the camera goes in this step
    newclass('class 1823 1 0 %d %d'%(0xAFC4,0xAFDF))      # the phase: with 0 and 4 in one row the two limits don't fit together (g = 16 with 073D = 1F), and 071C leaves its table
    q_=newclass('class 109 1 0 %d %d'%(0xBF3C,0xBF46));out.append('only %d 2049 %s'%(q_,H%1));newclass('class 109 1 0 %d %d'%(0xDF76,0xDF7F))      # his page exact where x changes: the carry and the low byte belong together
    SG_=H%RG(0,0x7F)+' '+H%RG(0x80,0xFF)      # c4: a row held both directions, and the carry of BF3E means "over the page border" to the right, but "no borrow" to the left: the pair 006D/0086 was lost at BF46. So the sign of the step (0000) stays apart from BF23 on, and with it 0002
    q_=newclass('class 0 0 2 %s %d %d'%(SG_,0xBF25,0xBF46));out.append('only %d 2049 %s'%(q_,H%1));newclass('class 2050 1 0 %d %d'%(0xDF6F,0xDF74));newclass('class 0 1 0 %d %d'%(0xDF76,0xDF7F))      # DF4B: one pixel to the left or to the right
    newclass('class 2050 1 0 %d %d'%(0xB013,0xB021))      # the clamp: left or right edge
    for p_ in (0xBF46,0xDF7F): q_=newclass('class 2048 1 0 %d %d'%(p_,p_));out.append('only %d 2049 %s'%(q_,H%1)) if p_==0xBF46 else 0      # the new page itself: after the second ADC the carry is forgotten
    X3=(RG(0,(C0&255)-1),RG(C0&255,R1&255),RG((R1&255)+1,255)) if (R1>>8)-CP==1 else None;assert X3 and all(X3),'the clamp needs other sets here'
    for q_ in (newclass('class 109 1 0 %d %d %d %d'%(0xF1F8,0xF22A,0xB005,0xB011)),newclass('class 134 0 3 %s %s %s'%tuple(H%z_ for z_ in X3)+' %d %d %d %d'%(0xF1F8,0xF22A,0xB005,0xB011))): out.append('only %d 4 %s'%(q_,H%1))      # left of the picture or right of it for certain: only then the edge test has one answer
    vq_=[]      # F1F6 doesn't write his place, so at the return the caller gets its own place with every answer: one version of F1F6 for each group of places (Mario only) keeps answer and place together
    for l_ in ('class 109 1 0 %d %d'%(0xF1F6,0xF1F6),'class 134 0 3 %s %s %s'%tuple(H%z_ for z_ in X3)+' %d %d'%(0xF1F6,0xF1F6)): q_=newclass(l_);out.append('only %d 2049 %s'%(q_,H%1));vq_.append(q_)
    out.append('variant %d %d %d'%(0xF1F6,*vq_))
    out.append('sharpif %d 1 4 %s'%(0xF1FE,H%1))      # edge - place: 165 cameras x 32 places are more than `limit`, and an unknown answer lets him stay outside the picture
    HY=H%mk(0,7,0xE)      # the head test (adders 00 07 0E): his column exact
    for l_ in ('class 109 1 0 %d %d'%(0xE3F3,0xE3FD),'class 5 0 16 '+' '.join(H%RG(16*i_,16*i_+15) for i_ in range(16))+' %d %d'%(0xE3FB,0xE408)): q_=newclass(l_);out+=['only %d 2049 %s'%(q_,H%1),'only %d 2050 %s'%(q_,HY)]
    print('camera %03X-%03X, right edge %03X-%03X, his place'%(C0,C1,R0,R1),{'%02X'%p_:'%02X-%02X'%(min(i_ for i_ in range(256) if z_>>i_&1),max(i_ for i_ in range(256) if z_>>i_&1)) for p_,z_ in XT.items()})
if opt.get('gate')=='1': out+=['endkeep','frames 32855']      # for gates (docs/semantics-lift.md): exits keep pairs and sums, one contract a frame; start rows of a later piece come from the file of the piece before (BWFROM=NAME-gate.rltj BWSTARTROWS=1)
if opt.get('price')=='1': out=['price %d '%c+' '.join(str(f(v)) for v in range(256)) for c,f in ((0x725,lambda v:1536*v),(0x726,lambda v:96*v),(0x71F,lambda v:24*((8-v)%4) if v<=8 else 0))]+['pay 24']+out      # the loader alone, d = 24: it draws one column in four steps at most (main, 24 December 22:02; the version with the clock: proof/price/addprice.py)
if opt.get('box','1')=='1': out.append('class 7 1 0 %d %d'%(0xE32D,0xE382))      # E32D-E382 compares two boxes in two passes, counted in 0007 (tools lane, 25 December 00:22): both passes apart. Must stay the last class line
if opt.get('box','1')=='1': out.append('class 2050 1 0 57606 57633')      # E106-E121: enemy against blocks, two rounds apart (tools lane, 25 December 02:14); used nowhere either
open(b,'w').write('\n'.join(out)+'\n');print(b,len(out),'lines;',sum(1 for c in range(2048) if top(c)==FULL),'cells open')
