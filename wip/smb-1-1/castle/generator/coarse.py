# coarse.py IN.cfg OUT.cfg [free=CELL,CELL-CELL] [regions=15q,sq,s3,4b,ri]: tables = union of the closed fact lists of the regions of 1-1 (tool ctlc, lanes room and one-one-gaps); no pairs, no loader forms; classes for position, height, price made empty; start = one row with everything the tables allow
import sys,os
sys.path.insert(0,'.');from cls import *
a,b=sys.argv[1:3];opt=dict(x.split('=',1) for x in sys.argv[3:]);H='%064x';FULL=(1<<256)-1
def cells(s): return [c for w in s.split(',') if w for c in (range(int(w.split('-')[0],16),int(w.split('-')[-1],16)+1))]
def mk(*v): return sum(1<<x for x in v)
F={'pp':'tables/Tplay.sets'}      # the sets of values of every byte in play on level 1-1 (2048 x 32 bytes, bit v = value v)
import json
PAIRS=json.load(open('tables/pairs.json'));PF={'pp':'tables/pairsplay.txt'}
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
LIM3=opt.get('lim3','')=='1'      # castle, 25 December: the limit on list 1
FA=LIM3 and opt.get('flag','')=='any'      # the castle's flag (31) in any of the places 0-5, one book (l6/castlef.py)
if LIM3:
    sys.path.insert(0,'l6')
    if FA: import castlef as C3
    else: import castle300 as C3
PIECE=opt.get('piece','')      # `pole`: my book from the touch of the pole to the asking for 1-2 (000E = 04/05, loader from column 198 on)
FALL1=PIECE=='pole' and opt.get('fall1','')=='1'      # castle: his fall from the pole kept exact enough to show that he always lands (no 000E = 06)
A2=int(opt.get('a2','0'))      # 1: exact tables of the map per cell, rows and columns at the head test and in a hit, the put-back's cell; 2: also Mario's height with his vertical speed and state (no head test in row 12)
C32=mk(*range(16),*range(0xD0,0xE0));NO14=C32&~mk(0x0E,0xDE);HITROW={0x30:C32,0x60:NO14,0x70:C32,0xA0:NO14,0xB0:C32}
if A2!=2: HITROW[0xC0]=C32      # a2=3: hits of ground row 12 are allowed again (plant12.cpp: the step after growing, thrown up at height CE)
if A2:
    CH_={int(l.split()[0],16):mk(*[int(x,16) for x in l.split()[1:]]) for l in open('tables/tiles-pole.txt')};inrow=lambda c:HITROW.get((c-0x500)%0xD0&0xF0,0)>>((c-0x500)%0xD0&15|(0xD0 if c>=0x5D0 else 0))&1
    VA=mk(0,0x23,0xC4)      # what a put-back may write: any tile of a cell that can be hit
    for c in range(0x500,0x6A0): VA|=CH_[c] if inrow(c) else 0
    for c in range(0x500,0x6A0): T[c]=CH_[c]|(VA if inrow(c) else 0)
    if opt.get('ground','')=='1': HITROW={k_:v_ for k_,v_ in HITROW.items() if k_!=0xB0}      # no block hit in the ground (row 11, only from inside a hole) waits to be put back at the touch
    T[0x3E8]=T[0x3E9]=VA;T[0x3E4]=T[0x3E5]=mk(0,*HITROW);T[0x3E6]=T[0x3E7]=C32
for c in range(0x3E4,0x3EA): print('%03X'%c,sh(H%T[c]),end='; ')
print('tiles',sh(H%tl))
for c in range(0x341,0x3E4): T[c]=FULL                   # a stray column record can leave anything here
O398=PIECE=='pole' and opt.get('o398','')=='1'
T[0x398]=FULL if O398 else FULL&~2                                         # named assumption: the vine count is never 01
for c,z in ((0x6DE,FULL),(0x711,FULL),(0x720,FULL),(0x721,FULL),(0x725,FULL),(0x70C,T[0x70C]|mk(8))): T[c]=z
REAL=opt.get('loader','stub')=='real'
if REAL:      # the level loader itself (93FC), followed with exact values: labels = phase of 071F and stretch of the level by 072C, key 06A0 (loadertab.py, loader-states.txt)
    import loadertab
    LC,LS,LV,LK,LPARTS,_=loadertab.tables('loader-states.txt')
    LS=[s_ for s_ in LS if s_[0x725]<=16 and (PIECE!='pole' or 16*s_[0x725]+s_[0x726]>=198)]      # at page 10 the book ends (exit: Mario went past the pole without touching it)
    P5=[mk(*x) for x in loadertab.P5]
    if PIECE=='pole': LS=[s_ for s_ in loadertab.tables('loader-states.txt')[1] if 16*s_[0x725]+s_[0x726]>=198 and s_[0x725]<=16]
    LAP=[(12,),(13,14),(15,),(16,)] if PIECE=='pole' else [(2*q+1,2*q+2) for q in range(7)]+[(15,),(16,)]      # laps of 06A0 (column mod 32) by the page 0725: with the phase of 071F and 06A0 every loader cell is exact
    LAPC=0x725
    ALLP=PIECE=='pole' and opt.get('pages','')=='all'
    if ALLP:      # castle, 24 December: every page behind the castle at once (src/pages.cpp, loader-late.txt). The lap is told by 0732: 00-04 the castle is being drawn, FF everything after it
        EARLY=[s_ for s_ in LS if s_[0x732]!=0xFF and 16*s_[0x725]+s_[0x726]>=204];LATE=loadertab.tables('loader-late.txt')[1];LS=EARLY+LATE;LAPC=0x732;LAP=[(0,1,2,3,4),tuple(range(5,256))]
        assert all(s_[0x732]==0xFF for s_ in LATE)
        for c in range(0x500,0x6A0):      # the odd pages draw 1A (solid) here and there; rows 0-10 of the map
            if ((c-0x500)>>4 if c<0x5D0 else (c-0x5D0)>>4)<11: T[c]|=1<<0x1A
        for c in (0x6B0,0x6B1,0x6B2): T[c]=FULL      # written by the scenery of the odd pages, read by the hammer brothers only
    if opt.get('ground','')=='1':      # the two rows of ground: every column from 172 on has 54 there (the last hole ends at column 154); no block hit in them waits to be put back
        for c in range(0x500,0x6A0):
            if ((c-0x500)>>4 if c<0x5D0 else (c-0x5D0)>>4)>=11: T[c]=1<<0x54
    T[0x725]=FULL if ALLP else mk(*(range(12,17) if PIECE=='pole' else range(1,17)));T[0x75D]=3
    LOADER=[0x6A0,0x71F,0x720,0x721]+list(range(0x725,0x739))+list(range(0x741,0x746))+[0x74E,0xE7,0xE8]+list(range(0x6A1,0x6AE))
    if PIECE=='pole': LOADER=[c for c in LOADER if c not in(0x72D,0x72E)];T[0x72D]=mk(0,0x38);T[0x72E]=mk(0,0x36)      # castle, 24 December: after the way through the bonus room both are 00 [RUN, check-exits/FACTS.md 1b, 2]; from page 0B on nothing reads them (0730 = 0731 = FF), so they are plain sets here
NEWK=[l for l in opt.get('class','739:C71B-C784;Y:C888-C88D;A:C88C-C88F,8E04,BEE0;1B:C8E2-C902').split(';') if l]      # further bytes followed value by value: CELL:FROM-TO,FROM-TO
FREE=set(cells(opt.get('free','200-2FF,739,6D3,703,3EA,3EB,700,450,7B0-7CF,F0-FF,57,6D-73,86-8C,9F-A6,B5-BB,CE-D4,58-5E,71A-71D,400-440,3AD-3BF,4AC-4CF')))
K,only,act,varc,main,con=load(a)
off={0,1,5,60,63,568,570,573}|set(range(118,122))|set(range(134,141))|set(range(347,367))|{299,300}|set(range(335,339))|set(range(302,306))|set(range(530,534))|{575,576}|set(range(581,588))|set(range(594,600))|set(range(122,127))|set(range(141,197))|{77,83,294,295,297,298}|set(range(314,346))|set(range(389,527))|set(range(577,581))
off-={303,304,305,530,532,533}
off|=set(cells2:=[int(x) for x in opt.get('off','').split(',') if x]);off-=set(int(x) for x in opt.get('on','').split(',') if x)
CARRY=[(int(p,16),q) for w in opt.get('carry','').split(';') if w for p,z in [w.split(':')] for q in cells(z)]
BLK=[(0x3E4+i,q+i) for i in(0,1) for q in(0x3E6,0x3EC,0x26)]      # a block's row 03E4 goes with its column 03E6, with 'to be put back' 03EC and with its state 0026: row 00 = no block hit yet
if A2: CARRY+=BLK
FALL=opt.get('fall','pair') if A2>=2 else ''      # his falling speed 009F with its fraction 0433 and the force 070A: as carried pairs (default) or as main rows (`main`, e88, e89: 2.5 times the rows)
PV=[(0x9F,0x433),(0x9F,0x70A)]
if FALL=='pair': CARRY+=PV
NOTDROP={'14','1863'}|({'832'}|{str(c) for x in BLK for c in x} if A2 else set())
WBLK={0x8057,0x8082,0x8138,0x8212,0x8A61,0xAEDC,0xAEEA,0xB04A,0xB069,0xB0E9,0xB245,0xB269,0xBCED,0xBE02,0xBE70,0xBED4,0xDC64}      # routines that may write a byte of a block's pairs [READ in e81 with whowrites]; no other needs them at its entry
FORCE={}
if A2:      # digits of the status bar and what is added to them [READ 8F5F-8F94: kept at 00-09 by the carry; 0134-0139 are cleared after every use]
    FORCE.update({c:mk(*range(10)) for c in list(range(0x7D7,0x7F5))+[0x7F8,0x7F9,0x7FA]});FORCE.update({c:mk(0xFF,*range(10)) for c in range(0x134,0x13A)});FORCE[0x133]=mk(0xFF,0,1)
    V340=mk(*range(0x86)) if O398 else sum(1<<v for v in range(0x86) if v not in(0x3C,0x3D,0x41,0x45,0x49,0x4D,0x51,0x55))      # assumption 2: every store into list 1 has to keep it. Not the table of 0340: the loader's own record takes it out of this set until the next interrupt (894D, 89BA), so it is a set of the rows with 0773 = 00
INNER=(0xB329,0xB36D,0xB376,0xB3AC,0xB3CF,0xB450,0xBCED,0xBD9B,0xBE02,0xBF4D,0xBFAD,0xBFD7,0xC047,0xC8E0,0xD853,0xD931,0xDC64);MAINM=(0x8212,0xAEDC,0xAEEA,0xAF01,0xB04A,0xB069,0xB0E6,0xB0E9,0xB1E5,0xB213,0xB233,0xB245,0xB269,0xB273,0xB27D,0xB74F,0xBC85)      # routines that may write Mario's height, speed, page or state [READ in e83 with whowrites]: INNER only split by his height, MAINM by the main splits as well
WMARIO=set(INNER)|set(MAINM)|({0xB2A4,0xB2CA} if PIECE=='pole' and opt.get('polekeep','1')=='1' else set());WE={0xC047,0xC8E0,0xD853,0xD931,0xDC64}      # those that may write 000E as well: a version for each of its sets, or a shared one hands 03 and 0B back to a row with 08 (B855, e85)
RESET={}      # sets=75:4,5|0-3,6-FF : other sets for a class of the base
for z in opt.get('sets','').split(';'):
    if z: q,v=z.split(':');RESET[int(q)]=[sum(1<<x for x in cells(y)) for y in v.split('|')]
if A2>=2: RESET[75]=[mk(4),mk(5),mk(3,0xB),FULL&~mk(3,4,5,0xB)] if PIECE=='pole' else [mk(0),mk(4,5),mk(3,0xB),FULL&~mk(0,3,4,5,0xB)]      # going down a pipe (03) and a lost life (0B) apart: there Mario's height says nothing about his speed, and neither comes back to 08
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
        if k in RESET: out.append('class %s 0 %d %s %s'%(LAPC if REAL and k==570 else w[1],len(RESET[k]),' '.join(H%x for x in RESET[k]),' '.join(w[4+int(w[3]):])));continue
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
    if q: out.append('class %d 1 0'%int(q,16));out.append('mainclass %d'%(k+1+len(NEWK)+NV+i));K746=k+1+len(NEWK)+NV+i
for p,q in CARRY: out.append('carry %d %d'%(p,q));out.append('track %d %d'%(p,q))
if opt.get('pdrop','1')=='1' and any(p==0x6E0 for p,q in CARRY):      # the sprite places only have to be exact in the shuffle 81C6: what the main loop calls otherwise doesn't look at them one by one
    for t_ in (0x8212,0x8EE6,0x8EDD,0xF2D0,0x8E5C,0x8182,0x8F97,0x8223): out.append('edrop %d %s'%(t_,' '.join(map(str,[0x6E0]+[q for p,q in CARRY if p==0x6E0]))))
if A2:
    for t_ in open('tables/routines.txt').read().split():
        if int(t_,16) not in WBLK: out.append('edrop %d %s'%(int(t_,16),' '.join(map(str,sorted({c for x in BLK for c in x})))))
if A2:      # a pair is only carried into the routines named here (`keep`): the pairs of a block into those that may write one of its bytes, all others into every routine. A pair that differs between the callers of a shared routine is refused at its entry though the routine never looks at it (8A6B, e82)
    if FALL=='pair': out.append('keep 159 '+' '.join(map(str,sorted(WMARIO|{0x8057,0x9131}))))      # routines that may write 009F, 0433 or 070A [READ in e83 with whowrites]
    for p_ in sorted({p for p,q in CARRY}-{0x9F}): out.append('keep %d %s'%(p_,' '.join(str(int(t,16)) for t in open('tables/routines.txt').read().split() if p_ not in(0x3E4,0x3E5) or int(t,16) in WBLK)))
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
OPEN={}
if opt.get('open','')=='1':      # bytes from before play that nobody writes here (joint/BORDERS.md): any value; 0779 (what 2001 gets) with any top bits; digits up to 0F, which the addition at 8F5F keeps
    OPEN={c:FULL for c in (0x74C,0x74D,0x75D,0x764,0x777,0x7A3,0x7A4,0x7A5,0x7A6,*range(0x7D7,0x7DD))};OPEN[0x779]=mk(*(v for v in range(256) if v&31 in(0,6,0x1E)));OPEN.update({c:mk(*range(16)) for c in range(0x7DD,0x7F5)})
    FORCE.update({c:z for c,z in OPEN.items() if c in FORCE})
for c in range(2048):
    z=top(c)
    if c in FORCE: z=FORCE[c]
    for w in opt.get('set','6E1=58;6E2=48;6E3=38;752=0-2').split(';'):
        if w:
            q,v=w.split('=')
            if int(q,16)==c: z=sum(1<<x for x in cells(v))
    if c in OPEN: z=OPEN[c]
    if z!=FULL: out.append('top %d %s'%(c,H%z))
E747={v:1 for v in range(256)}; E747.update({9:mk(*range(0xC5,0x100)),0xA:mk(*range(0xC9,0x100)),0xB:FULL,0xC:mk(*range(0xC1,0x100)),3:mk(*range(0xF0)),6:mk(*range(0xF0))})
if PIECE=='pole': E747.update({4:mk(*range(0xF0)),5:mk(*range(0xF0))})      # READ: 0747 := FF at D94E with 000E = 09-0C; 09 ends at C4 (B23D), 0A at C8 (B24C), 0C at C0 (B280), each with 0747 := 0 and 000E := 08 (B273); 0B counts down to 0
ST=[(int(w.split('=')[0],16),sum(1<<x for x in cells(w.split('=')[1]))) for w in opt.get('start','770=1;772=3;E='+('0' if LIM else '0,3,6-C')+';739=0,3,5,7,9,B,D,F,11,13,15,17,19,1B,1D;73B=0-1;722=1').split(';')]
for w in opt.get('cutto','300,398').split(','):
    if w: out.append('cutto %d'%int(w,16))
if opt.get('bond'): out.append('bondto '+opt['bond'])      # which member of the claim file starts in contract 0 and which one its exits lead to
out.append('pwidest 1000000');out.append('endat 32855 1 1906 '+H%mk(0,1,2));out.extend([] if PIECE=='pole' else ['endat 32855 1 14 '+H%mk(4,5)]);out.append('known 1887 0 255')
DEAD=A2>=2 and opt.get('dead','end')=='end'
if DEAD: out.append('endat 32855 1 181 '+H%mk(*range(2,0x80)));out.append('endat 32855 1 14 '+H%mk(0xB))      # the book ends with the step in which he is below the picture or begins to die: what follows (fall, music, way back) is a book of its own (ASSEMBLY.md section 4)
ST+=[(c,T[c]) for c in sorted(EXTRA) if T[c]]+([(0x1D,mk(0,1,2))] if PIECE!='pole' else [])
if A2>=2 and PIECE!='pole': ST+=[(0xE,1),(0x1D,1),(0x9F,1),(0xB5,1),(0xCE,1)]+([(0x433,1),(0x70A,1),(0x709,1)] if FALL=='pair' else [])      # the first step of play places Mario [entH.bin: all 00]
ST+=[(int(w.split('=')[0],16),sum(1<<x for x in cells(w.split('=')[1]))) for w in opt.get('start2','300=0;301=0;747=0' if LIM else '').split(';') if w]
LISTS=((0,(0,3,5,7,9,0xB,0xD,0xF,0x11,0x13,0x15,0x17,0x19,0x1B,0x1D)),(1,(5,7,0xB,0xF,0x13,0x17,0x1B)))      # 073B: the page mark of the next entry of the enemy list has been used, with the list positions 0739 where that happens
if opt.get('canon','1')=='1':      # the common forms of the carried pairs, strongest first: the checker takes a pair over a call, a return or an interrupt only under the same number, so a row that fits one of these uses it
    for p,q in CARRY:
        if p==0xE:
            A={v:E747[v] for v in range(13) if v not in(1,2)};A.update({4:mk(*range(0xF0)),5:mk(*range(0xF0))})      # 04 and 05: the pole, touched while hurt
            B=dict(A);B.update({9:mk(*range(0xC4,0x100)),0xA:mk(*range(0xC8,0x100)),0xC:mk(*range(0xC0,0x100))})      # between the DEC at 80FB and Mario's routine, which ends the countdown at C4, C8, C0
            F_=[A,B]
        elif p==0x6E0: F_=[{ph:PH.get((q,ph)) or top(q) for ph in range(3)}]
        elif p==0x739: F_=[{v:(1 if v not in(0,)+LISTS[1][1] else 3) for v in LISTS[0][1]}]
        elif p in(0x3E4,0x3E5): F_=[{0:1,**HITROW} if q in(0x3E6,0x3E7) else {v:(1 if v==0 else mk(0,1) if q in(0x3EC,0x3ED) else mk(0,1,2,0x11,0x12)) for v in(0,*HITROW)}]
        elif p==0x9F: F_=[{**{v:FULL for v in (*range(0xFB,0x100),*range(4))},4:mk(*range(0x80)) if q==0x433 else FULL,5:mk(*range(0x10)) if q==0x433 else mk(0x90)},{v:FULL for v in range(256)}]      # 04: the fraction below 80; 05: below 10 and the force 90 (K5 in the text below)
        else: raise SystemExit('canon: no form known for the pair %03X %03X'%(p,q))
        if p==0xE: out.append('lowat %d 14 1863 %d %s'%(0x811B,0x776,H%mk(0,0x80)));out.extend('low %d 14 1863'%a for a in (0x80FE,0x810E,0x8119,0x81C6,0x8223))      # called with rows from before and from behind the countdown: always the second form there; a paused step (0776 = 01, 81) goes through 811B without the countdown and keeps the first
        if FALL1 and p==0x9F and q==0x433: F_.insert(0,{0:mk(0,0x90),1:mk(0x20,0xB0,0xFF),2:mk(0x40,0x8F,0xD0),3:mk(0x1F,0x60,0xAF,0xF0),4:mk(0,0x3F)})      # falling with the force 90 from 00.00 or 01.FF [CALCULATED, castle/src/frac.py]: closed, and never 05
        for R in F_: out.append('canon %d %d '%(p,q)+' '.join('%d %s'%(v,H%m) for v,m in sorted(R.items())))
if opt.get('onerow','1')=='1':      # one start row with everything, the carried pairs as relations: then the entry of 8057 and its row are the same, as the checker wants it
    row_=dict(ST);row_[0x739]=0;row_[0x73B]=3
    for fl,li in LISTS: row_[0x739]|=mk(*li)
    row_[0x6E0]=7
    for c in range(0x6E1,0x6FC):
        z=0
        for ph in range(3): z|=PH.get((c,ph),0)
        if z: row_[c]=z
    if PIECE=='pole': row_[0x340]=V340;row_.update({c:1 for c in range(0x133,0x13A)});row_.update({0x72D:T[0x72D],0x72E:T[0x72E]})
    elif A2: row_[0x340]=V340;row_.update({c:1 for x in BLK for c in x});row_.update({c:1 for c in range(0x133,0x13A)})      # nothing waits to be added to the digits between two steps      # no block hit yet
    for p,q in CARRY:
        if p==0xE: R={v:(1 if LIM3 and v==4 else E747[v]) for v in range(256) if row_[0xE]>>v&1}      # lim3: the pole piece knows 0747 = 00 with 000E = 04 (the lane of the pole piece, 25 December)
        elif PIECE=='pole' and p in(0x3E4,0x3E5): R={0:1,**HITROW} if q in(0x3E6,0x3E7) else {v:(1 if v==0 else mk(0,1) if q in(0x3EC,0x3ED) else mk(0,1,2,0x11,0x12)) for v in(0,*HITROW)};row_.setdefault(p,mk(0,*HITROW))
        elif PIECE=='pole' and p==0x9F: R={**{v:FULL for v in (*range(0xFB,0x100),*range(4))},4:mk(*range(0x80)) if q==0x433 else FULL,5:mk(*range(0x10)) if q==0x433 else mk(0x90)};row_[p]=mk(*range(0xFB,0x100),*range(6))
        elif p in(0x3E4,0x3E5,0x9F): R={0:1}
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
if A2>=3 and opt.get('meas','1')=='1': out.append('assumeif %d 2 %s 768 %s'%(0xBCED,H%(FULL&~mk(0xC0)),H%mk(0x39,0x3E)))      # measuring point: a hit of row 12 while its low address byte would land on 0340
if opt.get('loader','stub')=='stub':      # the level loader as a promise: these bytes may take any value of their tables, nothing else is touched (R1 of one-one-gaps)
    ws=set(cells('0-8,F-14,16-1B,6E-73,87-8C,B6-BB,CF-D4,500-69F,6A1-6AD,6BC,729-732,734-735,75D'))
    out.append('stub %d %s 0'%(0x93FC,' '.join(H%sum(1<<i for i in range(256) if 256*k+i in ws) for k in range(8))))
if REAL:
    CH=(0x8212,0xAEDC,0xAEEA,0x92B0);nk=sum(1 for l in out if l.startswith('class '))
    def newclass(l):
        global nk
        out.append(l);nk+=1;return nk-1
    K1=newclass('class 1823 0 5 '+' '.join(H%x for x in P5) if LIM3 else 'class 1823 0 3 '+' '.join(H%x for x in (mk(0,4),mk(5,8),FULL&~mk(0,4,5,8))));K2=newclass('class %d 0 %d '%(LAPC,len(LAP))+' '.join(H%mk(*x) for x in LAP));K3=newclass('class 1836 0 2 %s %s'%(H%mk(*range(0x60)),H%(FULL&~mk(*range(0x60)))))      # K3: the pole's column (072C 5E -> 60), where 0014 is counted up once (99CD)
    out.extend('mainclass %d'%q for q in (K1,K2,K3))
    MP=sorted({int(x) for l in out if l.startswith('mainpc ') for x in l.split()[1:]}|{int(l.split()[1]) for l in out if l.startswith('segment ')})
    for p_ in MP:
        if p_ not in CH: out.append('skipk %d %d %d %d'%(p_,K1,K2,K3))
    newclass('class 1823 0 5 '+' '.join(H%x for x in P5)+' %d %d'%(0xAF92,0xAF92));newclass('class %d 0 %d '%(LAPC,len(LAP))+' '.join(H%mk(*x) for x in LAP)+' %d %d'%(0xAF92,0xAF92));newclass('class 1836 0 2 %s %s %d %d'%(H%mk(*range(0x60)),H%(FULL&~mk(*range(0x60))),0xAF92,0xAF92))      # the end of AEEA: old and new state of the loader side by side
    for c in (0x720,0x721): q_=newclass('class %d 1 0 %d %d'%(c,0x88AE,0x88AE));out.append('variant %d %d'%(0x88AE,q_))      # 88AE moves the address on
    if A2:
        HD=H%mk(0,7,0xE);E14=H%mk(0x0E,0xDE);R14=H%(FULL&~mk(0x0E,0xDE));RS=[mk(0x30,0x70,0xB0),mk(0x60,0xA0),mk(0xC0)];RS=' '.join(H%x for x in RS+[FULL&~sum(RS)])
        for l_,c_ in (('class 2048 1 0 %d %d'%(0xE418,0xE41A),4),('class 2 1 0 %d %d'%(0xE41A,0xE41F),4),('class 2050 1 0 %d %d'%(0xE41B,0xE41B),4),('class 6 0 2 %s %s %d %d'%(E14,R14,0xE41B,0xE41F),4),('class 2 1 0 %d %d'%(0xE421,0xE431),2050),('class 6 0 2 %s %s %d %d'%(E14,R14,0xE421,0xE431),2050)):      # Mario's head test: the row of the map exact, column 14 mod 16 apart; the test's number (00, 07, 0E) stands in 0004 first and in Y afterwards
            q_=newclass(l_);out.append('only %d %d %s'%(q_,c_,HD))
        q_=newclass('class 2 0 4 %s %d %d %d %d %d %d'%(RS,0xDCC4,0xDCE7,0xBCED,0xBD4B,0x8A6B,0x8B07));out.append('variant %d %d'%(0xBCED,q_));out.append('variant %d %d'%(0x8A6B,q_));out.append('variant %d %d'%(0x8A6D,q_))
        q_=newclass('class 6 0 2 %s %s %d %d'%(E14,R14,0xDCC4,0xDCD8));out.append('only %d 2 %s'%(q_,H%mk(0x60,0xA0)))
        q_=newclass('class 2 0 4 %s %d %d'%(RS,0xDFA1,0xDFAF));out.append('only %d 2050 %s'%(q_,HD))      # DFA1 is followed inside its caller: the same split there, for the head test only
        q_=newclass('class 6 0 2 %s %s %d %d'%(E14,R14,0xDFA1,0xDFAF));out.append('only %d 2050 %s'%(q_,HD));out.append('only %d 2 %s'%(q_,H%mk(0x60,0xA0)))
        q_=newclass('class 2049 1 0 %d %d %d %d %d %d'%(0xBD02,0xBD0D,0xBE70,0xBED3,0xBED6,0xBEFF));out.append('variant %d %d'%(0xBE70,q_));out.append('variant %d %d'%(0x8F9E,nk))
        q_=newclass('class 1006 1 0 %d %d %d %d'%(0xBCED,0xBD9A,0xBDF6,0xBE40))
        for p_ in (0xBCED,0xBD84,0xBDF6,0xBE02,0xBE1F): out.append('variant %d %d'%(p_,q_))      # the place of the block (03EE) stays exact in a hit: else BE07 writes 03EC of one or the other place, and row 00 gets a waiting put-back (READ, e76r)
        newclass('class 2048 1 0 %d %d'%(0xBED1,0xBED1))      # what is written back into 0026: 00 (no block) apart from 01, 02 (block above the picture)
        newclass('class 2049 1 0 %d %d'%(0x8F9E,0x8FBB));newclass('class 2050 1 0 %d %d'%(0x8FA0,0x8FBB))      # the comparison with the top score: both counters exact
        for i in(0,1): q_=newclass('class %d 0 3 %s %s %s %d %d'%(0x3E4+i,H%mk(0x60,0xA0),H%1,H%(FULL&~mk(0,0x60,0xA0)),0xBEDD,0xBEF4));out.append('only %d 2049 %s'%(q_,H%mk(i)))
    if A2>=2:      # no head test in row 12: it needs 00B5 = 01, 00CE = CE and 009F < 0. Rows are kept apart by Mario's height, with his page 00B5 (above the picture | below it): 00-CD, CE-CF (rising or not), D0-FF. The rest are sets that the writer finds: at D0-FF he never rises, at CE-CF only between a stomp and the next movement
        NO3B=H%(FULL&~mk(3,0xB));olds=[x for l in out if l.startswith('mainclass') for x in l.split()[1:]];UP=mk(0,*range(0x80,0x100));LOW=mk(*range(0xCE));EDGE=mk(0xCE,0xCF);LOW,EDGE=(mk(*range(0xB0)),mk(0xB0)) if FALL1 else (LOW,EDGE);NEG=mk(*range(0x80,0x100))
        KB=newclass('class 181 0 3 %s %s %s'%(H%2,H%UP,H%(FULL&~UP&~2)));KH=newclass('class 206 0 3 %s %s %s'%(H%LOW,H%EDGE,H%(FULL&~LOW&~EDGE)));KN=newclass('class 159 0 2 %s %s'%(H%NEG,H%(FULL&~NEG)))
        for q_ in (KB,KH,KN): out.append('only %d 14 %s'%(q_,NO3B))
        out+=['only %d 181 %s'%(KH,H%2),'only %d 181 %s'%(KN,H%2),'only %d 206 %s'%(KN,H%EDGE)]+([] if PIECE=='pole' and opt.get('heights','')!='1' else ['mainclass %d %d %d'%(KB,KH,KN)])
        P0=opt.get('page0','cut');KP=[];KX=[]
        if A2>=3:      # rows in which he rises at height CE/CF: only after a stomp in the same step. If he also touches a power-up then, the game stands still (0747 = FF .. C4) and the first step afterwards doesn't move him (001D = 00): his head may hit ground row 12 [PLANTED: plant12.cpp]. Harmless, because the clock's counter 0787 stands still too: no clock record waits then, and without one 62 or 57 bytes never wait. Kept apart: the steps FF FE FD FC of the countdown (a pile-up lasts four steps at most), the rest of it, none; and 001D = 00
            C7=[mk(0),mk(0xFF),mk(0xFE),mk(0xFD),mk(0xFC)];C7.append(FULL&~sum(C7));K7=newclass('class 1863 0 6 '+' '.join(H%x for x in C7));K7C=newclass('class 1863 0 2 %s %s'%(H%1,H%(FULL&~1)));K1D=newclass('class 29 0 2 %s %s'%(H%1,H%(FULL&~1)));KX=[K7,K7C,K1D]
            for q_ in KX: out+=['only %d 14 %s'%(q_,NO3B),'only %d 181 %s'%(q_,H%2),'only %d 206 %s'%(q_,H%EDGE),'only %d 159 %s'%(q_,H%NEG)]
            out.append('mainclass '+' '.join(map(str,KX)))
            H0=mk(*[x for x in range(256) if x%7==0 or (x>=10 and (x-10)%7==0)]);KH0=newclass('class 768 0 2 %s %s'%(H%H0,H%(FULL&~H0)))      # waiting bytes without a clock record: scores 14, turning colours 7, Mario's colours 7, a put-back 10 (only into an empty list). 39 and 3E are not among them, so a hit in row 12 with its low byte on 0340 needs a clock record (6). None is written while 0747 counts, and what waited before is gone after four steps
            out+=['only %d 14 %s'%(KH0,NO3B),'only %d 181 %s'%(KH0,H%2),'only %d 206 %s'%(KH0,H%EDGE),'only %d 159 %s'%(KH0,H%NEG),'mainclass %d'%KH0]
            for p_ in (0x84C3,0x85F1,0x89E1,0x8A61,0x8A6B,0x8A6D,0x8F06,0x8F11,0xBB38,0xBBFE,0xBC27,0xBED4): out.append('variant %d %d'%(p_,KH0))      # all routines outside the main ones that may write 0300 [READ in e83 with whowrites]
        if P0=='cut' and not FALL1: out.append('assumeif %d 181 %s 159 %s'%(0xBFF5,H%(FULL&~mk(0xFF)),H%NEG))      # named assumption: when he rises above the picture (page 00) he does not come to page FF. Without it or the sum below 00B5 counts down to 02 and he rises into the ground from below (e88)
        elif P0=='sum':      # the same as a limit on a sum: 256 x (page 00) + 256 x (255 - 00CE) + 43 x 256 x (pixels a step upwards) - 43 x 0433. It never grows while he rises: he moves at most 5 pixels and loses at least 1E/100 of his speed, and 43 x 1E is more than 5 x 256. From page 01 he comes with at most 132,821; above 00CE = 05 in page 00 it would have to be 140,544: so he never leaves page 00 upwards [CALCULATED]
            UP0=mk(*range(0xFB,0x100));fB=[65536 if b_==0 or b_>=0x80 else 0 for b_ in range(256)];fC=[256*(255-c_) for c_ in range(256)];fV=[43*256*(256-v_) if v_>=0xFB else 43*256*5 if v_>=0x80 else 0 for v_ in range(256)];fQ=[43*(255-q0_) for q0_ in range(256)]
            for f_ in ([0]*256,fB,fC,fV,fQ): out.append('pfn '+' '.join(map(str,f_)))
            for n_,t_,src_ in (('rise',(1,2,3,4,0),(0,1,2,3,-1)),('riseH',(1,0,3,4,2),(0,1)),('riseQ',(1,2,3,0,4),(0,2)),('riseV',(1,2,0,4,3),(0,3))): out.append('psum %s 5 1 '%n_+' '.join('%d %d'%x for x in zip((181,206,159,1075,2048),t_))+' %d '%len(src_)+' '.join(map(str,src_))+' 14 '+NO3B)      # the last three: the new height, fraction or speed still in A
            out+=['pat 0 32768 65529','pat 1 %d %d'%(0xBFED,0xBFED),'pat 2 %d %d'%(0xBFFB,0xBFFB),'pat 3 %d %d'%(0xC002,0xC002),'pcarry '+' '.join(map(str,sorted(WMARIO|{0xB855}|({0xEEE9,0xF0B0} if A2>=3 else set()))))]
            KP=[newclass('class 159 0 2 %s %s'%(H%NEG,H%(FULL&~NEG)))];out+=['only %d 14 %s'%(KP[0],NO3B),'only %d 181 %s'%(KP[0],H%UP),'mainclass %d'%KP[0]]      # above the picture: rising or not
            B_=[0,0x1E,0x20,0x28,0x60,0x70,0x90,0xA0,0xD8,0xE0,0xE2,0x100]
            for q_ in (newclass('class 0 1 0 %d %d'%(0xBFE4,0xC002)),newclass('class 1075 0 %d '%(len(B_)-1)+' '.join(H%mk(*range(x,y)) for x,y in zip(B_,B_[1:]))+' %d %d'%(0xBFE4,0xC002))): out+=['only %d 2049 %s'%(q_,H%1),'only %d 14 %s'%(q_,NO3B),'only %d 181 %s'%(q_,H%1),'only %d 159 %s'%(q_,H%NEG)]      # force exact, fraction cut where the carry changes
            out.append('sharpif %d 2 2049 %s 14 %s'%(0xBFDC,H%1,NO3B))      # the carry of his height's fraction is known: without it the new height and the new page are open at every step, and page 01 becomes 00 or 80-FF at any height (e93-e95). With it he leaves page 01 upwards only from 00CE = 00-04
            K3=newclass('class 976 0 2 %s %s'%(H%mk(*range(0xF0,0x100)),H%mk(*range(0xF0))));KP.append(K3);out+=['only %d 14 %s'%(K3,H%(FULL&~mk(0,3,4,5,0xB))),'only %d 181 %s'%(K3,H%1),'mainclass %d'%K3]      # above the picture an enemy can be touched only with 03D0 below F0 (DC41), and that is so only from 00CE = E1 down (F239-F22B): one step later he is at DC or below, where a stomp can't carry him over the top (129,493 at most)
            q_=newclass('class 206 0 2 %s %s %d %d %d %d'%(H%mk(*range(0xE1,0x100)),H%mk(*range(0xE1)),0xF180,0xF186,0xF1C0,0xF1D6));out+=['only %d 181 %s'%(q_,H%1),'variant %d %d'%(0xF180,q_)]
            q_=newclass('class 206 0 2 %s %s %d %d %d %d'%(H%mk(*range(0xE1,0x100)),H%mk(*range(0xE1)),0xF1D7,0xF1E2,0xF239,0xF26C));out+=['only %d 181 %s'%(q_,H%1),'only %d 2049 %s'%(q_,H%1),'variant %d %d'%(0xF1D7,q_),'variant %d %d'%(0xF239,q_)]
            if A2>=3:      # 070B = 01 (he is growing or shrinking, B25D) is over before the countdown ends: 070D counts to 0A, one in every step whose number 0009 divides by four (F0B0). So 0747 + 4 x 070D + (0009 mod 4) never gets smaller while 070B = 01: at least F9 (growing, ends at C4) or F1 (hurt, ends at C8), and with 070D at most 9 that is more than the end allows [CALCULATED]. growA holds from the count to the next step, growB from the step's number (8119) to the count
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
            if p_ not in MAINM: out.append('skipk %d %s'%(p_,' '.join(map(str,[KB,KH,KN]+KP+K5L+KX+([KH0] if A2>=3 and p_ not in (0x8082,0x9131) else [])))))
        out.append('mainpc '+' '.join(map(str,INNER+(0xB855,))))
        for p_ in INNER: out.append('skipk %d %s'%(p_,' '.join([x for x in olds if x!='75' or p_ not in WE]+[str(x) for x in (KX[:1] if p_ in WE|{0xB329} else KX)+([KH0] if A2>=3 and p_ not in (0xC047,0xC8E0,0xD853,0xD931,0xDC64,0xBCED,0xBD9B,0xBE02) else [])])))      # 0747 and 001D only matter in those that may write them or 000E, and in B329, which reads 070B; elsewhere the caller keeps its own (e92: 2.4 million choices at BFD7 for a block)
        out.append('skipk %d %s'%(0xB855,' '.join([x for x in olds if x!='75']+[str(x) for x in [KB,KH,KN]+KP+K5L+KX])))
        out=[' '.join([x for i,x in enumerate(l.split()) if i<5 or x!='75']) if l.startswith('segment %d '%0xAF01) else l for l in out]      # the stretch AF01-AF10 (the six places) may write 000E
        q_=newclass('class 159 0 2 %s %s %d %d'%(H%NEG,H%(FULL&~NEG),0xBFE9,0xC002));out.append('only %d 2049 %s'%(q_,H%1))      # rising or falling stays apart from the sign byte 0007 to the new page 00B5
        S1=mk(0xFB,0xFC);S2=mk(*range(4));S3=S2|mk(*range(0xFB,0x100));out.append('widen 159 7 '+' '.join(H%x for x in((mk(0),S2,S2|mk(4),S1,S3,S3|mk(4),FULL) if FALL1 else (S1,S2,S2|mk(4,5),mk(4),S3,S3|mk(4,5),FULL))))      # gravity adds one a step: without this his speed grows value by value at the waiting loop (e86: 900 s). FB, FC stay alone: that is all he can have at CE-CF when he rises
        out.append('widen 1863 4 %s %s %s %s'%(H%1,H%mk(*range(0xC0,0xFC)),H%mk(0,*range(0xC0,0x100)),H%FULL));out.append('widen 1927 2 %s %s'%(H%mk(*range(1,0x19)),H%mk(*range(0x19))));out.append('widen 1924 1 %s'%(H%mk(*range(0x11))))      # the countdown 0747, the clock step 0787 and the block timer 0784: one value a step otherwise (e90: a million visits in 20 s for 0747 alone)
        out.append('widen 206 4 '+' '.join(H%x for x in((EDGE,LOW,LOW|EDGE,FULL) if FALL1 else (LOW,EDGE,FULL&~LOW&~EDGE,FULL))))
        q_=newclass('class 206 0 2 %s %s %d %d'%(H%LOW,H%(FULL&~LOW),0xE3E8 if FALL1 else 0xE3E9,0xE3E9));out.append('variant %d %d'%(0xE3E9,q_));out.extend(['variant %d %d'%(0xE3E8,q_)] if FALL1 else [])      # the tile test at his head knows whether the height is below CE
        q_=newclass('class 206 0 2 %s %s %d %d'%(H%LOW,H%(FULL&~LOW),0xE3F0,0xE431));out.append('only %d 2049 %s'%(q_,H%1));out.append('variant %d %d'%(0xE3F0,q_))      # and so does the part that all tile tests share, or it hands row 12 back to every height (e93)
    if opt.get('flag14','1')=='1':      # 0014 (place 5 in use) is counted up once, at the pole's column (99CD): a routine that may write 0014 needs its own version for 00/01, or it hands the 02 from behind the pole back to rows before it. The list is from whowrites.cpp
        W14=(0x8212,0x92B0,0x93FC,0xAEDC,0xAEEA,0xAF01,0xB04A,0xB069,0xB0E9,0xB245,0xB269,0xBC85,0xBCED,0xBD9B,0xBDD2,0xBDD5,0xBDD8,0xC047,0xC8E0,0xC998,0xD67A,0xD853,0xDC64,0xE6D2,0xE87D)
        q_=newclass('class 20 0 2 %s %s '%(H%mk(0,1),H%(FULL&~mk(0,1)))+' '.join('%d %d'%(x,x) for x in W14))
        for x in W14: out.append('variant %d %d'%(x,q_))
    if opt.get('ground','')=='1':      # an enemy's test of the tile below him: row 11 (ground) apart, or the 23 of a hit block seems to stand there too (E007 clears it)
        q_=newclass('class 2 0 2 %s %s '%(H%mk(0xB0,0xC0),H%(FULL&~mk(0xB0,0xC0)))+' '.join('%d %d'%x for x in ((0xE41A,0xE431),(0xE3A8,0xE3AC),(0xE1B5,0xE1C7),(0xDFF5,0xE007))));out.append('variant %d %d'%(0xE1B5,q_))
    if ALLP:      # a column byte goes into the map only from a limit on that belongs to its top two bits (94E2-94F7, table 9504): the byte in question split by these bits, or 4D and 80-87 seem to get in
        for i in range(13): q_=newclass('class %d 0 4 %s %d %d'%(0x6A1+i,' '.join(H%mk(*range(64*j,64*j+64)) for j in range(4)),0x94E2,0x94F7));out.append('only %d 2049 %s'%(q_,H%mk(i)))
    if opt.get('high','1')=='1':      # an enemy's ground check (DFC1) goes on only for heights 06-C1 (E15B: 00CF + 3E >= 44): then 0002 is F0 or 00-B0 and the store at E007 stays inside the map. Without the split 0002 = D0 looks possible and 05D0 + D0 is 06A0
        HI=mk(*range(6,0xC2))
        for i in range(6):
            q_=newclass('class %d 0 2 %s %s %d %d %d %d %d %d %d %d %d %d'%(0xCF+i,H%HI,H%(FULL&~HI),0xE15B,0xE162,0xDFC7,0xE007,0xE1AE,0xE1B4,0xE388,0xE391,0xE3A5,0xE3AC));out.append('only %d 8 %s'%(q_,H%mk(i)));out.append('variant %d %d'%(0xE1AE,q_));out.append('variant %d %d'%(0xE388,q_));out.append('variant %d %d'%(0xE15B,q_))
            q_=newclass('class %d 0 2 %s %s %d %d'%(0xCF+i,H%HI,H%(FULL&~HI),0xE3F0,0xE431));out.append('only %d 2049 %s'%(q_,H%mk(i+1)));out.append('variant %d %d'%(0xE3F0,q_))
    out.append('chain '+' '.join(map(str,CH)));out.append('chaincells '+' '.join(map(str,LOADER)));out.append('seed '+' '.join(map(str,LOADER)))
    out.append('trace %d %d'%(0x93FC,0x9BF5));out.append('tracein %d %d %d'%(0x93FC,0x8E04,0x8E16))
    out.append('tracecells 2048 2050 2049 '+' '.join(map(str,list(range(9))+[c for c in LOADER if c not in(0x6A0,0x71F,0x720,0x721,0xE7,0xE8) and not(ALLP and 0x6A1<=c<=0x6AD)]+list(range(0x1E8,0x1F8)))))      # all pages at once: the ways through the scenery come together at 9455
    out.append('forget '+' '.join(map(str,range(0x500,0x6A0))))
    out.append('enter %d '%0x93FC+' '.join(map(str,sorted([0x772,0x14]+LOADER))));out.append('enter %d 1906 1696 1829 1830'%0x92DB)
    for p_ in (0x88AE,0x896A): out.append('enter %d 1906 832 1824 1825'%p_)
    out.extend([] if ALLP else ['endat 32855 1 1829 '+H%mk(16)]);out.append('attach %d'%0x92B0);out.append('beginlabel')
    out.append('label 1823 '+' '.join(H%x for x in P5));out.append('label2 %d '%LAPC+' '.join(H%mk(*x) for x in LAP))
    for j,x in enumerate(LAP):
        for i in range(5):
            q_=[s_ for s_ in LS if s_[LAPC] in x and loadertab.ph(s_[0x71F])==i]
            for c in LOADER:
                if c==0x6A0 or (ALLP and j==1 and 0x6A1<=c<=0x6AD): continue      # behind the castle the scenery of the odd pages (83-FF) is a set of its own
                R={}
                for s_ in q_: R[s_[0x6A0]]=R.get(s_[0x6A0],0)|1<<s_[c]
                out.append('strict %d 0 1696 %d '%(i+5*j,c)+' '.join('%d %s'%(v,H%m) for v,m in sorted(R.items())))
    out=[l for l in out if not(l.startswith('alsofirst 0 ') and int(l.split()[2]) in LOADER)]
    if PIECE!='pole':
        for c in LOADER: out.append('alsofirst 0 %d %s'%(c,H%(1<<LS[0][c])))
    else:      # one start row for every phase of 071F and every lap of the loader from column 198 on; the pairs of its label come from beginlabel
        base_=[l for l in out if l.startswith('alsofirst 0 ') or l.startswith('alsopair 0 ')];out=[l for l in out if l not in base_];n_=0
        done_=set()
        KEYS={}
        for s_ in LS: KEYS.setdefault((s_[LAPC] in LAP[-1],s_[0x71F],s_[0x6A0]) if ALLP else id(s_),[]).append(s_)
        for q9 in KEYS.values() if ALLP else ():
            if q9[0][0x732]!=0xFF and any(16*q9[0][0x725]+q9[0][0x726]<k_ or (16*q9[0][0x725]+q9[0][0x726]==k_ and q9[0][0x71F]==0) for k_ in (204,)): continue
            for l in base_: w=l.split();out.append(' '.join([w[0],str(n_)]+w[2:]))
            for c in LOADER:
                z9=0
                for s_ in q9: z9|=1<<s_[c]
                if q9[0][0x732]!=0xFF or not 0x6A1<=c<=0x6AD: out.append('alsofirst %d %d %s'%(n_,c,H%z9))
            if O398 and LIM3:      # the same, but each phase of 071F only with the 0773 that goes with it, and the limit on the list that waits
                p9=q9[0][0x71F];both=out[:];fam_=' '.join(map(str,range(3,3+len(C3.FWK)+(1 if FA else 0))))
                own_=[l for l in out if l.split()[0] in('alsofirst','alsopair') and l.split()[1]==str(n_)]
                if p9 not in(1,2,5,6): out+=['alsofirst %d 1907 %s'%(n_,H%1),'alsofirst %d 832 %s'%(n_,H%V340),'alsofam %d %s'%(n_,fam_)];n_+=1
                else: out=[l for l in out if not(l.split()[0] in('alsofirst','alsopair') and l.split()[1]==str(n_))]
                if p9 in(0,1,2,5,6):
                    for l in own_: w=l.split();out.append(' '.join([w[0],str(n_)]+w[2:]))
                    out+=['alsofirst %d 1907 %s'%(n_,H%mk(6)),'alsofirst %d 832 %s'%(n_,H%mk(*range(0xA3))),'alsofam %d 0 2 %s'%(n_,fam_)];n_+=1
                continue
            if O398:      # list 2 with the loader's record of this step in it (0773 = 06, shown and emptied by the next interrupt), or not
                out+=['alsofirst %d 1907 %s'%(n_,H%1),'alsofirst %d 832 %s'%(n_,H%V340)];n_+=1
                for l in base_: w=l.split();out.append(' '.join([w[0],str(n_)]+w[2:]))
                for c in LOADER:
                    z9=0
                    for s_ in q9: z9|=1<<s_[c]
                    if q9[0][0x732]!=0xFF or not 0x6A1<=c<=0x6AD: out.append('alsofirst %d %d %s'%(n_,c,H%z9))
                out+=['alsofirst %d 1907 %s'%(n_,H%mk(6)),'alsofirst %d 832 %s'%(n_,H%mk(*range(0xA3)))]
            n_+=1
        for s_ in () if ALLP else LS:      # every state of the loader a start row of its own: with sets in one row the traced loader ran through all combinations (pole5 to pole10)
            t_=tuple(s_[c] for c in LOADER)
            if t_ in done_ or s_[0x725]>15 or any(16*s_[0x725]+s_[0x726]<k_ or (16*s_[0x725]+s_[0x726]==k_ and s_[0x71F]==0) for k_ in (198,int(opt.get('from','198')))): continue      # 198 with 071F = 00: the pole's column is still to be drawn
            done_.add(t_)
            for l in base_: w=l.split();out.append(' '.join([w[0],str(n_)]+w[2:]))
            for c in LOADER: out.append('alsofirst %d %d %s'%(n_,c,H%(1<<s_[c])))
            n_+=1
        print(n_,'start rows, loader states',len(LS),'columns',min(16*s_[0x725]+s_[0x726] for s_ in LS),'to',max(16*s_[0x725]+s_[0x726] for s_ in LS))
if PIECE=='pole':
    if FALL!='pair': out.append('widen 159 2 %s %s'%(H%mk(*range(6),*range(0xFB,0x100)),H%FULL))      # his falling speed grows by one a step
    nk=sum(1 for l in out if l.startswith('class '))
    def newclass(l):
        global nk
        out.append(l);nk+=1;return nk-1
    out.append('endat 32855 1 14 '+H%mk(6))      # 06: below the picture, the life is lost (piece D)
    out.append('track 1879 1884 1888')      # 075C, 0760: raised at B2FD, B315; exact, or the end of the book looks like a second level change
    # a touch while rising leaves 009F = FB-FF for at most three steps, with 001D = 03: the next climbing step sets 009F anew (B450). Kept apart, or the rows after it get a rising Mario on the ground (false block hits at BCED, 00B5 = FF at BFF3)
    if FALL1:      # 001D = 03 on the pole (his speed there is set anew in the next step, B450) | 02 falling | 00, 01; and falling with the force 90 apart from the others: then the pair (speed, fraction) shows that he never falls faster than 04, and he lands: from 00CE = AF he gets to B4 at most, and the foot test lands him up to 4 pixels deep
        S1D='class 29 0 3 %s %s %s'%(H%mk(3),H%mk(2),H%(FULL&~mk(2,3)));q_=newclass(S1D);K9=newclass('class 1802 0 2 %s %s'%(H%mk(0x90),H%(FULL&~mk(0x90))));out+=['only %d 29 %s'%(K9,H%mk(2)),'mainclass %d %d'%(q_,K9)]
        for p_ in (0xC047,0x92B0,0x93FC): out.append('skipk %d %d %d'%(p_,q_,K9))
        for p_ in (0x8212,0xAEDC,0xAEEA,0xB04A,0xB2A4,0xB2CA,0xB0E6,0xB0E9,0xB329,0xB36D,0xB376,0xB3AC,0xB3CF,0xBF4D,0xDC64): out.append('seedw %d 29 159 181 206 1075'%p_)      # they write his state, speed and height: said from the start, or at the first return the caller keeps his old height with the new state (02 with B0), and that row stays
        for l_ in ('class 159 1 0 %d %d'%(0xBFD8,0xC018),'class 1075 1 0 %d %d'%(0xBFD8,0xC018)): q9=newclass(l_);out+=['only %d 2049 %s'%(q9,H%1),'only %d 0 %s'%(q9,H%mk(0x90))]
        newclass('class 206 0 2 %s %s '%(H%mk(*range(0xB0)),H%mk(*range(0xB0,0x100)))+' '.join('%d %d'%x for x in ((0xDC67,0xDD5E),(0xDFA1,0xDFAF),(0xDEBD,0xDEC3))))      # the height at the foot test, and in the small tests followed inside it (tile kinds)
        out.append('sharpif %d 1 2049 %s'%(0xBFDC,H%1))      # fraction plus force with X = 0: split in full, so that the carry is known at BFEB, or the height there is anything
        newclass('class 2050 1 0 %d %d'%(0xB465,0xB470))      # climbing: speed and fraction come from the same line of the table, 00.00 or 01.FF
    else:
        q_=newclass('class 159 0 2 %s %s'%(H%mk(*range(0x80,0x100)),H%mk(*range(0x80))));out.append('mainclass %d'%q_)
        for p_ in (0xC047,0x92B0,0x93FC): out.append('skipk %d %d'%(p_,q_))
    if O398:      # 0773 = 06: the next interrupt shows list 2 and empties it. Apart from the other steps, or 0340 beyond 85 meets a step without that
        q_=newclass('class 1907 0 2 %s %s'%(H%mk(6),H%(FULL&~mk(6))));out.append('mainclass %d'%q_)
    if FALL1: out.append('mainpc %d %d'%(0xB2A4,0xB2CA))      # the two routines of the pole hand his state and height on apart, as B0E6 does
    e_=(0xB2A4,0xB2CA,0xB0E6);q_=newclass(('%s '%S1D if FALL1 else 'class 159 0 2 %s %s '%(H%mk(*range(0x80,0x100)),H%mk(*range(0x80))))+' '.join('%d %d'%(x,x) for x in e_))      # the two routines of the pole and the common walk are entered with both signs apart: with one version for both, 001D = 03 of the touch was mixed with 00, 02 of the walk
    for x in e_: out.append('variant %d %d'%(x,q_))
    if opt.get('wid','')=='1': out.extend('widen %d 2 %s %s'%(c,H%1,H%FULL) for c in (0x57,0x700,0x705))      # his speed to the side: one value more each step otherwise, and nothing here depends on it
    # the castle's stage 0746 is raised at B2EE (inside B04A) and D30E, D39E (D2D9, inside C047): a version of each routine on the way for every value, or a shared one hands the later stage back. No other routine looks at it, and in C047 only a place in use
    STAGE='746' in opt.get('main','73B').split(',')      # without `main=746` the stage is one set everywhere but inside D2D9: enough to show that nothing breaks
    W746=(0x8212,0xAEDC,0xAEEA,0xAF01,0xB04A,0xD2D9) if STAGE else (0xD2D9,);q_=newclass('class 1862 1 0 '+' '.join('%d %d'%(x,x) for x in W746)+' %d %d %d %d'%(0xD2DA,0xD364,0xD396,0xD3AF))
    for x in W746: out.append('variant %d %d'%(x,q_))
    MP=sorted({int(x) for l in out if l.startswith('mainpc ') for x in l.split()[1:]}|{int(l.split()[1]) for l in out if l.startswith('segment ')})
    for p_ in MP:
        if STAGE and p_ not in W746+(0x8057,0xC047): out.append('skipk %d %d'%(p_,K746))
    if STAGE: out.append('skipk %d %d 75'%(0xC047,K746))      # without STAGE the splits of 000E stay in C047: with 000E = 04 / 05 apart from the rest D853 and D948 can't hand back a rising or hurt Mario
    for p_ in (0x92B0,0x93FC): out.append('skipk %d %s75'%(p_,'%d '%K746 if STAGE else ''))      # the loader has nothing to do with the castle's stage or 000E
    for i in range(6):
        if STAGE: q_=newclass('class 1862 1 0 %d %d'%(0xC047,0xC047));out+=['only %d 2049 %s'%(q_,H%mk(i)),'only %d %d %s'%(q_,0xF+i,H%(FULL&~1)),'variant %d %d'%(0xC047,q_)]
        q_=newclass('class %d 1 0 %d %d %d %d'%(0x16+i,0xC26E,0xC282,0xC7A0,0xC7A8));out+=['only %d 2049 %s'%(q_,H%mk(i)),'variant %d %d'%(0xC7A0,q_)]      # the kind of a new object stays exact from its place to the jump table: 06CB := kind (C7A2) only comes for 16
    if opt.get('late','')=='1':      # for the price: 0746 below 3 | 3, 4 | 5 apart in the main rows (5 alone, or the step of B2FD seems to raise 4 to 5 as well) (from 3 on the clock shows 000, D31B, and nothing writes it any more); in C047 only for place 0, the flag's place in this small book
        Z_=('class 1862 0 4 %s %s %s %s'%(H%mk(0,1),H%mk(2),H%mk(3,4),H%(FULL&~mk(0,1,2,3,4)))) if FA else ('class 1862 0 3 %s %s %s'%(H%mk(0,1,2),H%mk(3,4),H%(FULL&~mk(0,1,2,3,4))));q_=newclass(Z_);out.append('mainclass %d'%q_)
        for p_ in MP:
            if p_ not in (0x8057,0x8212,0xAEDC,0xAEEA,0xAF01,0xB04A): out.append('skipk %d %d'%(p_,q_))
        if 0xC047 not in MP: out.append('skipk %d %d'%(0xC047,q_))
        if not FA: q_=newclass(Z_+' %d %d'%(0xC047,0xC047));out+=['only %d 2049 %s'%(q_,H%1),'variant %d %d'%(0xC047,q_)]
        Z5='class 1862 0 5 %s %s %s %s %s'%(H%mk(0),H%mk(1),H%mk(2),H%mk(3,4),H%(FULL&~mk(0,1,2,3,4)))      # in the loop over the places 000E 04 and 05 are one row: stage 0 (both) stays apart from 1 (only 05), or the flag's step 1 -> 2 comes back to a row with 04
        if FA: q_=newclass(Z5+' %d %d'%(0xAF01,0xAF01));out.append('variant %d %d'%(0xAF01,q_))
        for i in range(6) if FA else ():      # a flag in place i apart from the other kinds, and only it with the castle's stage
            N31=(H%(1<<0x31),H%(FULL&~(1<<0x31)));q_=newclass('class %d 0 2 %s %s %d %d'%(0x16+i,*N31,0xC047,0xC047));out+=['only %d 2049 %s'%(q_,H%mk(i)),'only %d %d %s'%(q_,0xF+i,H%(FULL&~1)),'variant %d %d'%(0xC047,q_)]
            q_=newclass(Z5+' %d %d'%(0xC047,0xC047));out+=['only %d 2049 %s'%(q_,H%mk(i)),'only %d %d %s'%(q_,0xF+i,H%(FULL&~1)),'only %d %d %s'%(q_,0x16+i,H%(1<<0x31)),'variant %d %d'%(0xC047,q_)]
            # from stage 2 on the flag pays (24 of the price) at its turn: its place stays apart in the whole loop, or "has paid" and "is still to come" become one row and the next place pays again. Only the loader of a group (C75D) writes kinds of other places
            q_=newclass('class %d 0 2 %s %s %d %d %d %d %d %d'%(0x16+i,*N31,0xAF03,0xAF0E,0xC71B,0xC786,0xC25E,0xC26B));out.append('only %d 1862 %s'%(q_,H%(FULL&~mk(0,1))))
        q_=newclass(Z_+' %d %d'%(0xB2CA,0xB2CA));out.append('variant %d %d'%(0xB2CA,q_))
        if FA: q_=newclass('class 8 1 0 %d %d'%(0xD365,0xD365));out.append('variant %d %d'%(0xD365,q_))      # D365 is called from two stages for every place: X comes back from 0008
    if REAL and not LIM: out.append('inline %d'%0x8A97)
    if LIM3:      # the limit on the length of list 1 (l6/castle300.py): 0300 at most 226, so nothing gets past 03E3, and 0340 is only written over by digits
        SC={str(c) for c in C3.SUMCELLS};CAR={c for c in (*C3.CARRY,*C3.FWC,*C3.RECORD) if c<65536}
        out=[' '.join([x for i_,x in enumerate(l.split()) if i_<2 or x not in SC]) if l.startswith('edrop ') and int(l.split()[1]) in CAR else l for l in out]
        out+=C3.family(0,'casA','A')+C3.family(1,'casB','B')+C3.rec301(2)+[l for j,i in enumerate(C3.FWK) for l in C3.firework(3+j,i)]+(C3.flags(3+len(C3.FWK))+C3.GCUT if FA else [])+['famdrop 0 1']+C3.ALIAS+['stackrow 304','start %d %d %d %d'%(0x8F06,0xC053,0xBC30,0xBC36),'pairat %d %d'%(0x80D8,0x71F)]
        cl=lambda c,sets,*r:newclass('class %d %d %d %s %s'%(c,0 if sets else 1,len(sets),' '.join(H%x for x in sets),' '.join('%d %d'%x for x in r)))
        two=lambda m:(m,FULL&~m)
        for p_ in (0x8F06,0x8F11,0x863F): out.append('variant %d %d'%(p_,cl(2048,(),(p_,p_))))      # which digits; where the list ends
        q_=cl(768,two(1),(0x8A6F,0x8B07),(0x863F,0x863F));out+=['variant %d %d'%(p_,q_) for p_ in (0x8A6D,0x8A97,0x863F)]      # a put-back finds list 1 empty (0301 = 00)
        cl(768,two(1),(0x85F4,0x863F))
        for i in range(5):      # 0398 = 01 (list 1 can write over it): an empty place gets a vine (2F), which does nothing outside place 5; its set-up writes at 039A + 0398, so 0398 stays exact on the way
            q_=cl(0x398,two(mk(1)),(0xC226,0xC22D),(0xC26C,0xC282),(0xB91E,0xB948));out+=['only %d 2049 %s'%(q_,H%mk(i)),'only %d %d %s'%(q_,0x16+i,H%mk(0x2F)),'variant %d %d'%(0xC226,q_),'variant %d %d'%(0xC26C,q_),'variant %d %d'%(0xB91E,q_)]
        out.append('track 920')
        cl(768,two(1),(0x8F12,0x8F5E),(0x89EA,0x8A26));cl(769,two(1),(0xBED8,0xBEF9));cl(2049,(),(0x80D3,0x80DB))      # list 1 empty or not; which of the two lists is emptied
        q_=cl(1910,two(mk(*range(0,256,2))),(0x80F0,0x8172));out+=['variant %d %d'%(p_,q_) for p_ in (0x811B,0x8138)]
        cl(9,two(mk(*range(0,256,8))),(0x89E3,0x8A38))
        cl(2048,two(1<<0x2B),(0x84D5,0x84E0));cl(2048,(1,mk(*range(1,11)),FULL&~mk(*range(11))),(0x84C6,0x84CE))
        MAKE=(0xC226,0xC26C,0xC2F1,0xC2F7,0xC307,0xC30E,0xC319,0xC31E,0xC328,0xC33D,0xC342,0xC346,0xC34A,0xC35A,0xC35C,0xC363,0xC36B,0xC375,0xC385,0xC459,0xC45C,0xC549,0xC63D,0xC787,0xC7A0,0xC7B8,0xC7D1,0xC7DF,0xC803,0xC80B,0xC812,0xC83F,0xC845,0xC84B,0xC857,0xBC60,0xB91E,0xB94B)      # the set-up of an enemy, by kind
        for p_ in (0x84C3,0xE5C1,0xC047,0xC053)+MAKE: out.append('variant %d %d'%(p_,cl(2049,tuple(mk(i) for i in range(6))+(FULL&~0x3F,),(p_,p_))))
        cl(7,(),(58157,58242));cl(2050,(),(57606,57633))      # the two rounds of the box comparison and of E106-E121 apart, half the time
        cl(2050,two(mk(5)),(0xBC3C,0xBC43));cl(0x78F,two(1),(0xC640,0xC642))
        for i in C3.FWK:      # stages 3 to 5: the speed byte of a place is one of a firework that can still pay, or not: where it is changed for a while and put back (CA77), and where its sign turns (DB36)
            for r_ in ((0xCA77,0xCAEB),(0xDB36,0xDB3C)):
                q_=cl(0x58+i,two(C3.C58),r_);out+=['only %d 2049 %s'%(q_,H%mk(i)),'only %d 1862 %s'%(q_,H%C3.LATE)]+(['variant %d %d'%(r_[0],q_)] if r_[0]==0xCA77 else [])
            for c_,r_ in ((8,((0xDA3F,0xDAB3),(0xDAB4,0xDB45))),(1,((0xDA60,0xDA9E),(0xDAB4,0xDB45))),(2049,((0xD795,0xD7C3),(0xE01B,0xE066)))):
                q_=cl(0x16+i,two(mk(*range(0x15))),*r_);out.append('only %d %d %s'%(q_,c_,H%mk(i)));out+=['variant %d %d'%(p_,q_) for p_ in ((0xD795,0xE01B) if c_==2049 else (0xDAB4,0xDB1C))]      # enemies that meet: of kind 14 at most, so no firework among them (0008 the one at work, 0001 the other)
if LIM3:      # the enemy list of 1-1 (9F01): the pipe entry (0739 = 00), the two page commands (09, 19), the end (1D), single enemies (03 05 0B 0D 11), groups (07 0F 13 15 17 1B); before, every place in the list had rows of its own
    TY=(1,mk(9,0x19),mk(0x1D),mk(3,5,0xB,0xD,0x11),mk(7,0xF,0x13,0x15,0x17,0x1B));TY+=(FULL&~sum(TY),)
    for i_,l in enumerate(out):
        w=l.split()
        if w[0]=='class' and w[1]=='1849' and w[2:4]==['1','0']: out[i_]='class 1849 0 %d %s %s'%(len(TY),' '.join(H%x for x in TY),' '.join(w[4:]))
if LIM3 and opt.get('enemy','1')=='1':      # the loop over the enemies and what it calls neither reads nor writes what Mario does (000E = 04 or 05, both leave D853 at once): his main classes (000E, 001D, 070A) are not kept apart there; the caller keeps its own values
    k_=-1;CM={};MC=[]
    for l in out:
        w=l.split()
        if w[0]=='class': k_+=1;CM[k_]=int(w[1])
        elif w[0]=='mainclass': MC+=[int(x) for x in w[1:]]
    sk_=[k for k in MC if CM[k] in(0xE,0x1D,0x70A)];print('enemy loop: main classes left out',sk_,[hex(CM[k]) for k in sk_])
    out=[l+' '+' '.join(map(str,sk_)) if l.startswith('segment %d '%0xAF01) else l for l in out]
    out+=['skipk %d %s'%(p_,' '.join(map(str,sk_))) for p_ in (0xC047,0xC8E0,0xD853,0xD931)]
if LIM3:      # C053 (an empty place) has a contract of its own now: what is said about C047 holds for it too
    new_=[]
    for l in out:
        w=l.split();new_.append(l)
        if w[0] in('keep','mainpc') and '49223' in w[1 if w[0]=='mainpc' else 2:]: new_[-1]=l+' 49235'
        elif w[0] in('edrop','skipk','variant','enter') and w[1]=='49223': new_.append(' '.join([w[0],'49235']+w[2:]))
    out=new_
out=[l for l in out if not l.startswith('own ')];o_=sorted({int(l.split()[1]) for l in out if l.startswith('top ')});out.append('own '+' '.join(map(str,o_)))      # every fact of the table needs an owner in the checker: the book shows that no step breaks it
if DEAD:      # 03 (pipe) and 0B (dying) in sets of their own, or the end for 0B doesn't apply
    k_=-1
    for i_,l in enumerate(out):
        if l.startswith('class '):
            k_+=1
            if k_==75:
                w=l.split();assert w[1]=='14' and w[3]=='4' and int(w[6],16)==mk(3,0xB),l[:80]
                out[i_]=' '.join(w[:3]+['5']+w[4:6]+[H%8,H%mk(0xB)]+w[7:])
open(b,'w').write('\n'.join(out)+'\n');print(b,len(out),'lines;',sum(1 for c in range(2048) if top(c)==FULL),'cells open')
