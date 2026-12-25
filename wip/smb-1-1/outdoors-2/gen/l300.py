"""l300.py: the limit on the length of buffer 1 (lim300.py) as "fam" lines for the writer: places by contract, address, return address and register X; phases by 071F."""
import os
from lim300 import CELLS,RHO,K,M,tab,SLOTS5
import sys
FULL=(1<<256)-1; mk=lambda v:sum(1<<(x&255) for x in v); hx=lambda m:'%064x'%m
X=2049;Y=2050;HITMOVE=os.environ.get('HITMOVE','1')=='1';HIT97=65552;HIT6D=65553      # 8A97 and 8A6D below a hit (8A6B)
PH=[mk(v for v in RHO if RHO[v]==r) for r in range(4)]
CARRY=(0x8057,0x8212,0x8231,0xAEDC,0xAEEA,0xB04A,0xB069,0xB0E9,0xB245,0xB269,0x9131,0xDC64,0xC047,0x84C3,0xBED4,0xBB96,0xB74F,0x89E1,0x92B0)
E6=('E',{0x773:1<<6})                                     # the end of a step: only if the next NMI doesn't empty the buffer
ALL=(0,0xFFFF)
LOOP=lambda a,b,q:[(a,b,-1,'P0' if not q else 'P1',{X:1}),(a,b,-1,'P1' if not q else 'P2',{X:2}),(a,b,-1,'P2',{X:mk(range(2,5))}),(a,b,-1,'P2' if not q else 'P3',{X:1<<5})]      # after the award of slot 5 its timer is done: P3
# the turns of the slots: slot, its bit, the place before its turn, the place after it
TURN=((0,1,'P0','P1'),(1,2,'P1','P2'),(2,4,'P2','S3'),(3,8,'S3','S4'),(4,16,'S4','S5'),(5,32,'S5','P3')) if SLOTS5 else ((0,1,'P0','P1'),(1,2,'P1','P2'),(2,mk(range(2,5)),'P2','P2'),(5,1<<5,'P2','P3'))
if SLOTS5: LOOP=lambda a,b,q:[(a,b,-1,x[3] if q else x[2],{X:x[1]}) for x in TURN]
QPLACE={'Q%d'%x[0]:x[3] for x in TURN}
# 84C3 as real code (awards.py): from the timer's step 2B -> 2A until BC27 has added its 14, place Q: 0300 counts as 14 more. The slot is in 0008, X is lost at 84F4. The stub (84C3 NOP, 84C4 RTS) uses the lines after these
AWARD=[]
for i,m,b,a in TURN:
    s={8:m}
    AWARD+=[(lo,hi,-1,b,s) for lo,hi in ((0x84C3,0x84C3),(0x84C6,0x84D5),(0x84DB,0x84DB))]+[(0x84DE,0x84E0,-1,'Q%d'%i,{8:m,2048:1<<0x2B}),(0x84E2,0x84FD,-1,'Q%d'%i,s),(0xBC27,0xBC27,0x84FF,'Q%d'%i,s),(*ALL,0x84FF,a,s),(0x84D7,0x84DA,-1,a,s),(0x84DE,0x84E0,-1,a,s),(0x8500,0x8566,-1,a,s),(0xE5C1,0xE5C7,-1,a,s),(0x8486,0x8486,-1,a,s)]
PLACES={                                                  # contract: (from, to, return address or -1, place, sets)
 0x8057:[(0x8057,0x80D5,-1,*E6),(0x80D8,0x80FB,-1,'E',{}),(0x8EDD,0x8EDD,-1,*E6),(0x8EE6,0x8EE6,-1,*E6)]
   +[(*ALL,p+2,*E6) for p in (0x80AB,0x80C3)]+[(*ALL,p+2,'E',{}) for p in (0x80E4,0x80E7,0x80EA,0x80ED)]
   +[(0x80FE,0x810C,-1,'N1',{}),(0x8119,0x8119,-1,'N3',{})]
   +[(0x810E,0x8113,-1,n,{X:mk(v)}) for n,v in (('N1',range(7,0x24)),('N2',range(4,7)),('N3',range(0,4)))]
   +[(0x8116,0x8116,-1,n,{X:mk(v)}) for n,v in (('N1',range(8,0x24)),('N2',range(5,8)),('N3',range(0,5)))]
   +[(0x8117,0x8117,-1,n,{X:mk(v)}) for n,v in (('N1',range(7,0x24)),('N2',range(4,7)),('N3',[0,1,2,3,255]))]
   +[(0x811B,0x8175,-1,'P0',{}),(0x8212,0x8212,0x8177,'P0',{}),(*ALL,0x8177,*E6),(0x8178,0x8181,-1,*E6)]+[(*ALL,p+2,'P0',{}) for p in (0x814A,0x814D)],
 0xAEEA:[(0xAEEA,0xAF01,-1,'P0',{})]+[(*ALL,p+2,'P0',{}) for p in (0xAEF3,0xAEFE)]
   +LOOP(0xAF03,0xAF08,0)+LOOP(0xAF0B,0xAF0B,1)+[(0xAF0C,0xAF0E,-1,n,{X:mk(v)}) for n,v in ((('P1',[1]),('P2',[2]),('S3',[3]),('S4',[4]),('S5',[5]),('P3',[6])) if SLOTS5 else (('P1',[1]),('P2',range(2,6)),('P3',[6])))]
   +[(a,b,0xAF07,n,s) for a,b,_,n,s in LOOP(*ALL,0)]+[(*ALL,0xAF07,p,{8:m}) for i,m,p,_ in TURN]+[(a,b,0xAF0A,n,s) for a,b,_,n,s in LOOP(0x84C3,0x84C3,0)]+[(a,b,0xAF0A,n,s) for a,b,_,n,s in LOOP(*ALL,1)]
   +[(0xAF10,0xAF38,-1,'P3',{})]+[(*ALL,p+2,'P3',{}) for p in (0xAF10,0xAF13,0xAF16,0xAF19,0xAF20,0xAF26,0xAF29,0xAF2C,0xAF2F,0xAF32,0xAF35)]
   +[(0x89E1,0x89E1,0xAF3A,'P3',{}),(*ALL,0xAF3A,'P4',{}),(0xAF3B,0xAF8F,-1,'P4',{})]+[(*ALL,p+2,'P4',{}) for p in (0xAF4F,0xAF5E,0xAF64)]
   +[(0x92B0,0x92B0,0xAF91,'P4',{}),(*ALL,0xAF91,*E6),(0xAF92,0xAF92,-1,*E6)],
 0xC047:LOOP(*ALL,0), 0x84C3:AWARD+LOOP(0x84C3,0x84C3,0)+LOOP(*ALL,1), 0xBED4:[(*ALL,-1,'P3',{})], 0xBB96:[(*ALL,-1,'P3',{})],
 0xB74F:[(0xB74F,0xB788,-1,'P3',{}),(0xB78B,0xB797,-1,'P3b',{}),(0x8F06,0x8F06,-1,'P3b',{}),(*ALL,0xB794,'P3b',{}),(*ALL,-1,'P3',{})],      # P3b: 0787 is 18 already, 0300 not yet 6 more
 0x89E1:[(0x89E1,0x8A26,-1,'P3',{}),(*ALL,-1,'P4',{})], 0x92B0:[(0x92B0,0x92B0,-1,'P4',{}),(*ALL,-1,*E6)]}
for c in (0x8212,0x8231,0xAEDC): PLACES[c]=[(0x8212,0x8243,-1,'P0',{}),(0xAEDC,0xAEDF,-1,'P0',{}),(0xAEEA,0xAEEA,-1,'P0',{}),(0x8E04,0x8E1B,-1,'P0',{}),(0x8245,0x8245,-1,'P0',{}),(*ALL,-1,*E6)]
# the bump BCED (0784 = 00 before it): 8A6B adds 10, BD4F sets 0784 to 10, then either the coin's BC27 adds 14 or nothing. Place Pb: 0784 doesn't count, 0300 counts as the greater of now and 14 more
IN=lambda q,*p:[(*ALL,x+2,q,{}) for x in p]                 # the rows of a call made at p that does not change the sum's bytes
PLACES[0xBCED]=[(0x8A6B,0x8A6B,0xBCFE,'P0',{})]+IN('Pb',0xBCFC,0xBD0F,0xBD44)+[(0xBE02,0xBE02,0xBD74,'Pb',{}),(0xBD9B,0xBD9B,0xBD7A,'Pb',{})]+IN('P0',0xBD72,0xBD78)+[(0xBCED,0xBCFC,-1,'P0',{}),(0xBD75,0xBD75,-1,'P0',{}),(0xBCFF,0xBD78,-1,'Pb',{}),(0xBD7B,0xBD83,-1,'P0',{})]
PLACES[0xBE02]=[(0xBC27,0xBC27,0xBE1A,'Pb',{})]+IN('P0',0xBE18)+IN('Pb',0xBE02,0xBE0C)+[(0xBE02,0xBE18,-1,'Pb',{}),(0xBE1B,0xBE1E,-1,'P0',{})]
# BC27 and BBFE only from the bump (BE18, BB7D): 84FD and B8A5 are awards with places of their own
PLACES[0xBC27]=PLACES[0xBBFE]=PLACES[0xBC30]=PLACES[0xBC36]=[(0xBC27,0xBC36,-1,'Pb',{}),(0x8F06,0x8F06,0xBC38,'Pb',{})]+IN('P0',0xBC36)+IN('Pb',0xBC09,0xBC2D)+[(0xBBFE,0xBC36,-1,'Pb',{}),(0xBC39,0xBC48,-1,'P0',{})]
PLACES[0xBB38]=PLACES[0xBD9B]=[(0xBB38,0xBB38,-1,'Pb',{}),(0xBBFE,0xBBFE,0xBB7F,'Pb',{})]+IN('P0',0xBB7D)+IN('Pb',0xBD9B,0xBDB1,0xBB38)+[(0xBD9B,0xBDBD,-1,'Pb',{}),(0x8E04,0x8E1B,-1,'Pb',{}),(0xBB38,0xBB7D,-1,'Pb',{}),(*ALL,-1,'P0',{})]
CARRY+=(0xBCED,0xBE02,0xBC27,0xBC30,0xBC36,0xBD9B,0xBB38,0xBBFE)
# the pole B855: place P3 up to its award at B8A5; behind the award (000E = 05) there is no limit any more, the book ends with this step
NOT5=FULL&~(1<<5)
POLEN=(65554,65555,65556);E5={0xE:1<<5}      # BC27 BC30 BC36 below B8A5
PLACES[0xB855]=[(0xBC27,0xBC27,0xB8A7,'P3q+14',{}),(*ALL,0xB8A7,'P3q',{}),(0xB855,0xB8A5,-1,'P3',{}),(0xB8A8,0xB8AA,-1,'P3q',{}),(0xB8AC,0xB8B5,-1,'P3q',E5),(0xB8AC,0xB8B5,-1,'P3',{0xE:NOT5})]+[(*ALL,x+2,p_,s_) for x in (0xB8AC,0xB8AF,0xB8B2) for p_,s_ in (('P3q',E5),('P3',{0xE:NOT5}))]; CARRY+=(0xB855,)
for q_ in POLEN: PLACES[q_]=[(0x8F06,0x8F06,0xBC38,'P3q+14',{}),(*ALL,0xBC38,'P3q',{}),(*ALL,0xBC2F,'P3q+14',{}),(0xBC27,0xBC36,-1,'P3q+14',{}),(0xBC39,0xBC48,-1,'P3q',{})]
CARRY+=POLEN; ALIAS_POLE=['alias %d %d %d'%(0xBC27,0xB8A7,POLEN[0]),'aliasin %d %d %d'%(0xBC30,POLEN[0],POLEN[1]),'aliasin %d %d %d'%(0xBC36,POLEN[1],POLEN[2])]
def behind(pc,first=0,rets=()):      # every rule behind the pole a second time, before the others: 000E = 05, 14 more allowed. first: addresses from there on, rets: the calls behind it
    out=[]
    for a,b,ret,p,s in PLACES[pc]:
        if 0xE in s or p[-1]=='q': continue
        if ret==-1 and b>=first: out.append((max(a,first),b,-1,p+'q',{**s,**E5}))
        elif ret!=-1 and (not rets or ret-2 in rets): out.append((a,b,ret,p+'q',{**s,**E5}))
    PLACES[pc]=out+PLACES[pc]
# BC27 -> BC30 -> BC36 called from the award 84FD: contracts with names of their own (patch_alias.py), place Q of the slot until 8F06 has added its 14
NAMES=(65537,65538,65539); ALIAS=['alias %d %d %d'%(0xBC27,0x84FF,NAMES[0]),'aliasin %d %d %d'%(0xBC30,NAMES[0],NAMES[1]),'aliasin %d %d %d'%(0xBC36,NAMES[1],NAMES[2])]
for c in NAMES:
    PLACES[c]=[]
    for i,m,_,a in TURN:
        q='Q%d'%i; s={8:m}
        PLACES[c]+=[(0x8F06,0x8F06,0xBC38,q,s),(*ALL,0xBC38,a,s),(*ALL,0xBC2F,q,s),(0xBC27,0xBC36,-1,q,s),(0xBC39,0xBC48,-1,a,s)]
CARRY+=NAMES
for c in (0xB04A,0xB069,0xB0E9,0xB245,0xB269,0x9131,0xDC64): PLACES[c]=[(*ALL,-1,'P0',{})]
# THE DEMO AND THE MENU (8245 real, 0770 = 00, 0772 = 03): 8296 -> 8325 puts one record of 7 bytes there, 0300 = 07 whatever it was. (82A9, 0300 = 04, isn't reached: 07FC = 00.) The clock doesn't run there (B74F leaves at B752),
# so its term k(0787), 15 all the time in the demo, isn't needed: the greatest rest is 98, and 98 + g(07) = 105 <= 113. Every rule comes twice, first for 0770 = 00 without that term. The rows have to know 0770 (NEED in run300.py)
PLACES[0x8245]=[(*ALL,0x82C2,*E6),(0xAEEA,0xAEEA,0x82C2,'P0',{}),(0x82C3,0x830D,-1,*E6),(*ALL,-1,'P0',{})]; PLACES[0x8245].insert(0,PLACES[0x8245].pop(1)); CARRY+=(0x8245,)      # from 82C3 on, and where the game starts (82D8 on: 82F2 makes 0770 = 01), it is the end of the step
# C047 real: every routine under it that writes a byte of the sum carries the limit; the place comes from the slot in 0008 (lines(..,slot=True): "track 8"). In 1-1 none of them is called from anywhere else (static call graph, only code that the control lane reaches), except 85F1 (from 9131, no place of its own) and D931 (from B79D: alias)
# a hit while big: D941 calls 85F1 (0300 + 7), then D94E sets 0747 to FF. In between, D944-D94E, place ..h: 0747 doesn't count
# the flower is the same: D830 calls 85F1, D849 calls D948; D833-D849 have it as well
HITH=(0xD944,0xD94E); FLOWER=((0xD833,0xD849),)
if SLOTS5: FLOWER=((0xD833,0xD839),(0xD840,0xD849))      # not D83A-D83F, the 1-up (0039 = 03, only behind camera 511): no palette record, and it leaves with 0747 = 00
def SLOT(a,b,ret,h=''): return [(a,b,ret,p+h,{8:m}) for p,m in ((('P0',1),('P1',2),('P2',4),('S3',8),('S4',16),('S5',32)) if SLOTS5 else (('P0',1),('P1',2),('P2',mk(range(2,6)))))]
UNDER=(0xBC85,0xC8E0,0xD795,0xD853,0xD92C,0xD931,0xD948,0xDA11,0xDA33,0xDAB4,0xDFC1,0xE18E)
PALH=[r for q in (0xD943,0xD832) for r in SLOT(0x8642,0x8642,q,'h')]      # the RTS of 85F1 inside a hit or a flower: the 7 bytes are in 0300 since 863F, 0747 still says 00 (found by the object agent)
for c in UNDER: PLACES[c]=PALH+SLOT(*HITH,-1,'h')+[r for f_ in FLOWER for r in SLOT(*f_,-1,'h')]+SLOT(*ALL,-1)
if os.environ.get('EMPTY','1')=='1':
    SLOTX=[(('P0',1),('P1',2),('P2',4),('S3',8),('S4',16),('S5',32))[i] for i in range(6)]
    PLACES[0xC047]=PALH+SLOT(*HITH,-1,'h')+[r for f_ in FLOWER for r in SLOT(*f_,-1,'h')]+[(0xC047,0xC04E,-1,p,{X:m,0xF+i:FULL&~1}) for i,(p,m) in enumerate(SLOTX)]+[r for a_,b_ in ((0x8000,0xC046),(0xC050,0xC052),(0xC05F,0xC0CB),(0xC882,0xFFFF)) for r in SLOT(a_,b_,-1)]
else: PLACES[0xC047]=PALH+SLOT(*HITH,-1,'h')+[r for f_ in FLOWER for r in SLOT(*f_,-1,'h')]+SLOT(*ALL,-1)+PLACES[0xC047]
CLOCKDEATH=65540; PLACES[CLOCKDEATH]=[(0x8642,0x8642,0xD943,'P3h',{}),(*HITH,-1,'P3h',{}),(*ALL,-1,'P3',{})]; ALIAS_HIT=['alias %d %d %d'%(0xD931,0xB79F,CLOCKDEATH)]
for c in (0xB233,0xB273,0xB27D): PLACES[c]=[(*ALL,-1,'P0',{})]      # they change 0747
PLACES[0xB624]=[(*ALL,-1,'P0',{})]; CARRY+=(0xB624,)      # fireballs: a hit starts an award. It comes before C047 and 84C3, so all awards can still come
# B624 real: the same place for all it calls on the way to an award. DA11 needs a name of its own there: below C047 its place comes from the slot in 0008, here the fireball stands in 0008 and the enemy in 0001
FIRE=65551
for c in (0xB689,0xD6D9,0xD73E,FIRE): PLACES[c]=[(*ALL,-1,'P0',{})]; CARRY+=(c,)
ALIAS_HIT.append('aliasin %d %d %d'%(0xDA11,0xD73E,FIRE))
AWARDS={c for b in (0x110,0x117,0x11E,0x125,0x12C) for c in range(b,b+6)}; AWARDERS=(0xC047,0x84C3,0xB624)
def honest(e):
    """after the engine is built: frame.engine leaves the whole stack page out of what a stub writes. That is too strong a promise for the three that start or count an award (by the call graph only they reach a store to 0110-0131): their lists name those bytes."""
    for p,(w,out) in list(e.stubs.items()):
        if p in AWARDERS: e.stubs[p]=(set(w)|AWARDS,out)
CARRY+=UNDER+(CLOCKDEATH,0xB233,0xB273,0xB27D)
# stretches of 8057 that the size fix makes contracts of their own (stage.py SEGS): the rules of 8057 for their rows, and for calls out of them
SEG=[g for g in ((0x8082,0x80F3),(0x810E,0x8119),(0x811B,0x8138),(0x8138,0x8168)) if os.environ.get('SEGS','1')=='1' or '%04X'%g[0] in os.environ['SEGS']]
for a_,b_ in SEG:
    PLACES[a_]=[r for r in PLACES[0x8057] if (r[2]==-1 and r[0]<=b_ and r[1]>=a_) or (r[2]!=-1 and a_<=r[2]-2<b_)]
CARRY+=tuple(a_ for a_,b_ in SEG)
# THE MOVING TERM (patch_move.py, example move/move.py): 8F06 and 8F11 without the exact 0300. Place 'Pn+R@c': the tables of Pn, the length counts with the R bytes that are still to come, and its term is in the byte or register c
# 8F06 prints two records, for the low and then the high digit of 0000 (02, 13: a coin; A4: the clock); a record of digit n has D[n+1 & 15] bytes. 8F11: 0300 -> X (8F1D) -> 02 (8F39) -> X (8F45), INX, -> 0300 (8F5B)
PLEN=(9,9,9,5,5,6); rec=lambda n:PLEN[(n+1)&15] if (n+1)&15<6 else 0
P06=dict(A=65541,B=65542,C=65543,D=65557); P11=dict(A=65544,B=65545,C=65546,D=65558); P12=dict(A=65547,B=65548,C=65549,D=65559)      # A: from an award (84FD), B: from the bump, C: from the clock; 8F06, first record, second record
CONTEXT=dict(A=[(x[3],{8:x[1]}) for x in TURN],B=[('P0',{})],C=[('P3',{})],D=[('P3q',{})])
ALIAS_POLE+=['aliasin %d %d %d'%(0x8F06,n_,P06['D']) for n_ in POLEN]+['aliasat %d %d %d %d'%(0x8F11,0x8F0A,P06['D'],P11['D']),'aliasin %d %d %d'%(0x8F11,P06['D'],P12['D'])]      # D: from the pole
INLINE97=os.environ.get('INLINE97','1')=='1'      # 8A97 has its list position in Y, and the checker takes a limit over a call or a return only through RAM (typed_step.rt, untouched: c < 2048): so 8A97 is no contract of its own but part of 8A6D
ALIAS_MOVE=((['inline %d'%0x8A97] if INLINE97 else ['aliasin %d %d %d'%(0x8A97,0x8A6B,HIT97)]) if HITMOVE else [])+['loadany %d'%0xBC3C]+['aliasin %d %d %d'%(0x8F06,q,P06[c]) for c,q in (*(('A',n) for n in NAMES),*(('B',p) for p in (0xBC27,0xBC30,0xBC36,0xBBFE,0xBB38,0xBD9B,0xBCED)),('C',0xB74F))]+['aliasat %d %d %d %d'%(0x8F11,0x8F0A,P06[c],P11[c]) for c in 'ABC']+['aliasin %d %d %d'%(0x8F11,P06[c],P12[c]) for c in 'ABC']
def use_move():
    global CARRY
    if P06['A'] in CARRY: return
    if HITMOVE:
        # 8A6B runs on into 8A6D, which is a routine of its own: there the hit has the name HIT6D, the put-back (8A61, list empty) keeps 8A6D without a place
        PLACES[0x8A6B]=[(0x8A6B,0x8A6B,-1,'P0',{}),(0x8A6D,0x8A6D,-1,'Pb+10',{}),(0x8642,0x8642,-1,'Pb',{})]
        PLACES[HIT6D]=[(0x8A6D,0x8A88,-1,'Pb+10',{}),(0x8A8B,0x8A8B,-1,'Pb+10@%d'%Y,{}),(0x8A8C,0x8A8C,-1,'Pb+9@%d'%Y,{}),*([(0x8A97,0x8A99,-1,'Pb+9@%d'%Y,{}),(0x8A9B,0x8ACB,-1,'Pb+9@1',{}),(0x8ACD,0x8B07,-1,'Pb+9@%d'%Y,{})] if INLINE97 else [(*ALL,0x8A8E,'Pb+9@%d'%Y,{})]),(0x8A8F,0x8A8F,-1,'Pb+9@%d'%Y,{}),(0x8A90,0x8A90,-1,'Pb+10@%d'%Y,{}),(0x8A91,0x8A92,-1,'Pb+10@2048',{}),(0x8A94,0x8A94,-1,'Pb+0@2048',{}),(0x863F,0x863F,-1,'Pb+0@2048',{}),(0x8642,0x8642,-1,'Pb',{})]
        PLACES[HIT97]=[(0x8A97,0x8A99,-1,'Pb+9@%d'%Y,{}),(0x8A9B,0x8ACB,-1,'Pb+9@1',{}),(0x8ACD,0x8B07,-1,'Pb+9@%d'%Y,{})]
        CARRY=tuple(CARRY)+(0x8A6B,HIT6D)+(() if INLINE97 else (HIT97,))
    for c,L in CONTEXT.items():
        PLACES[P06[c]]=[];PLACES[P11[c]]=[];PLACES[P12[c]]=[]
        for v in (0x02,0x13,0xA4):
            d0,d1=rec(v&15),rec(v>>4)
            for b,s in L:
                q={0:1<<v,**s}; at=lambda R,cell=0:b+'+%d'%R+('@%d'%cell if cell else '')
                PLACES[P06[c]]+=[(0x8F06,0x8F06,-1,at(d0+d1),{2048:1<<v,**s}),(0x8F08,0x8F08,-1,at(d0+d1),q),(0x8F11,0x8F11,0x8F0A,at(d0+d1),q),(*ALL,0x8F0A,at(d1),q),(0x8F0B,0x8F11,-1,at(d1),q),(*ALL,-1,at(0),q)]
                for name,d,T in ((P11[c],d0,d1),(P12[c],d1,0)):
                    if not d: PLACES[name]+=[(*ALL,-1,at(T),q)]; continue
                    W=[(0x8F11,0x8F1D,-1,at(d+T),q),(0x8F20,0x8F39,-1,at(d+T,X),q),(0x8F3B,0x8F45,-1,at(d+T,2),q)]
                    for k in range(d-2): W+=[(0x8F47,0x8F4D,-1,at(k+3+T,X),{3:1<<k,**q})]*(k>0)+[(0x8F4E,0x8F4F,-1,at(k+2+T,X),{3:1<<k,**q})]*(k>0)+[(0x8F51,0x8F51,-1,at(k+3+T,X),{3:1<<k,**q})]
                    W+=[(0x8F53,0x8F58,-1,at(3+T,X),q),(0x8F59,0x8F59,-1,at(2+T,X),q),(0x8F5A,0x8F5A,-1,at(1+T,X),q),(0x8F5B,0x8F5B,-1,at(T,X),q),(0x8F5E,0x8F5E,-1,at(T),q)]
                    PLACES[name]+=W
    CARRY=tuple(CARRY)+tuple(P06.values())+tuple(P11.values())+tuple(P12.values())+(0x8F06,0x8F11); PLACES[0x8F06]=[];PLACES[0x8F11]=[]      # the two addresses themselves have no rules, but the writer (version 3) keeps 071F at an entry only if it finds the address in this list
def moved(p):      # 'P1+9@2049' -> P1, 9, 2049
    if '+' not in p: return p,0,0
    b,r=p.split('+'); r,_,c=r.partition('@'); return b,int(r),int(c or 0)
def lines(nclass,f=0,k=K,exact=(0x8F06,0x8F11,0x8A6B,0x8A6D),slot=False,move=False,demo=False):
    if move: use_move(); exact=() if HITMOVE else (0x8A6B,0x8A6D)
    ids={};L=['famdef %d len300 %d %d '%(f,k,len(CELLS))+' '.join(map(str,CELLS)),'famcarry %d '%f+' '.join(map(str,CARRY))]
    def var(r,p,menu=False):
        h0=p[-1]=='h'; p=p[:-1] if h0 else p; p,more,cell=moved(p); pole=p[-1]=='q'; p=p[:-1] if pole else p
        q,kk=('P3',k-6-M) if p=='P3b' else ('P0',k) if p=='Pb' else (QPLACE.get(p,p),k); y=[list(z) for z in tab(r,q)]
        if p=='Pb': y[0]=[max(y[0][v],y[0][v+14] if v<242 else 10000) for v in range(256)]; y[6]=[0]*256
        if p[0]=='Q': y[0]=[y[0][v+14] if v<242 else 10000 for v in range(256)]
        if h0: y[7]=[0]*256
        if menu: y[5]=[0]*256
        if more: y[0]=[y[0][v+more] if v+more<256 else 10000 for v in range(256)]
        kk+=14 if pole else 0
        t=(kk,tuple(map(tuple,y)),p if p[0]=='Q' else '',cell)      # the slots of an award stay apart even with equal tables: BC27 gives X back as the slot
        if t not in ids:
            v=ids[t]=len(ids); L.append('famk %d %d %d'%(f,v,kk))
            for j,y in enumerate(t[1]): L.append('famtab %d %d %d '%(f,v,j)+' '.join(map(str,y)))
            if cell: L.append('famcell %d %d 0 %d'%(f,v,cell))
        return ids[t]
    for c in CARRY:
        for a,b,ret,p,s in PLACES[c]:
            for menu in ((True,False) if demo else (False,)):
                for r in range(4):
                    w={**({0x770:1} if menu else {}),0x772:1<<3,0x71F:PH[r],**s}; L.append('famrule %d %d %d %d %d %d %d '%(f,var(r,p,menu),a,b,c,ret,len(w))+' '.join('%d %s'%(q,hx(m)) for q,m in w.items()))
    # what the rows have to know: the phase when the buffer is emptied, 0300 exact where a routine without the limit is called, 0009 divisible by 8 or not in the colour routine
    if slot:      # the kind of an award (0110 + slot) is 0B at most from 84D1 on: its tiles come from a table. The kind is split where 84C3 compares it
        L.append('track 272 273 277'); kinds=[1,mk(range(1,11)),mk(range(11,256))]; SLOTCLASS=1
    if slot: L.append('track 8')      # the slot in 0008: X is used for other things in 84C3 and in the enemies' code
    L.append('pairat %d %d'%(0x80D8,0x71F)); L.append("start %d %d"%(0x8F06,0x8A6B)); n=nclass
    for p in () if move and HITMOVE else (0xBCFC,0xBC36)[:1 if move else 2]: L+=['class 768 1 0  %d %d'%(p,p),'only %d %d %s'%(n,0x772,hx(8))]+(['variant %d %d'%(p,n)] if p==0xBC36 else []); n+=1      # the calls of 8A6B and 8F06 from the bump: exact at the call too
    for p in exact: L+=['class 768 1 0  %d %d'%(p,p),'only %d %d %s'%(n,0x772,hx(8)),'variant %d %d'%(p,n)]; n+=1
    for p in (0x8F06,0x8F11,0x863F): L+=['class 2048 1 0  %d %d'%(p,p),'only %d %d %s'%(n,0x772,hx(8)),'variant %d %d'%(p,n)]; n+=1      # which digits: the clock and the coin print different lengths
    if move and HITMOVE:      # 8A6B and 8A97 know only whether the list was empty (rec301), the rest is in the moving term
        L+=['class 768 0 2 %s %s %d %d %d %d'%(hx(1),hx(FULL&~1),0x8A6F,0x8B07,0x863F,0x863F),'only %d %d %s'%(n,0x772,hx(8))]+['variant %d %d'%(q,n) for q in (0x8A6D,0x8A97,0x863F)]; n+=1      # 0300 itself changes only at 863F
    else:
        L+=['class 2050 1 0  %d %d'%(0x8A97,0x8A97),'only %d %d %s'%(n,0x772,hx(8)),'variant %d %d'%(0x8A97,n)]; n+=1      # 8A97 gives Y back: the length again
    ev=mk(range(0,256,2)); L+=['track %d'%0x776,'class %d 0 2 %s %s %d %d'%(0x776,hx(ev),hx(FULL&~ev),0x80F0,0x8172)]; n+=1      # paused or not: a paused step doesn't count the timers and has no limit, but it doesn't play either
    L.append('class 2048 0 2 %s %s %d %d'%(hx(1<<0x2B),hx(FULL&~(1<<0x2B)),0x84D5,0x84E0)); n+=1
    if slot: SE=(1,2,4,8,16,32,FULL&~0x3F) if SLOTS5 else (1,2,1<<5,FULL&~0x23); L+=['class 2049 0 %d %s %d %d'%(len(SE),' '.join(map(hx,SE)),0xE5C1,0xE5C1),'only %d %d %s'%(n,0x772,hx(8)),'variant %d %d'%(0xE5C1,n)]; n+=1      # E5C1 gives X back as it was: one contract per slot, else 84C3 mixes the slots at 853F
    if slot: L.append('class 2048 0 3 %s %d %d'%(' '.join(map(hx,kinds)),0x84C6,0x84CE)); n+=1      # an award in this step or not
    SA=(1,2,4,8,16,32,FULL&~0x3F) if SLOTS5 else (1<<5,FULL&~(1<<5)); L+=['class 2049 0 %d %s %d %d'%(len(SA),' '.join(map(hx,SA)),0x84C3,0x84C3),'only %d %d %s'%(n,0x772,hx(8)),'variant %d %d'%(0x84C3,n)]; n+=1      # slot 5 has another place afterwards
    m8=mk(range(0,256,8)); L.append('class 9 0 2 %s %s %d %d'%(hx(m8),hx(FULL&~m8),0x89E3,0x8A38)); return L,n+1,len(ids)
behind(0xAEEA,0xAF35,(0xAF32,0xAF35,0xAF38,0xAF4F,0xAF5E,0xAF64,0xAF8F))
for q_ in (0xB74F,0x89E1,0x92B0,0x8212,0xAEDC): behind(q_)
behind(0x8057,0x8057,())
PLACES[0xAF01]=PLACES[0xAEEA];PLACES[65550]=PLACES[CLOCKDEATH];CARRY=tuple(CARRY)+(0xAF01,65550)      # the turns of the slots as a stretch of their own; D948 below the clock's death
RECORD=(0x85F1,0x863F,0x8325,0x8A61,0x8A6B,0x8A6D,0x8A97)      # what appends a record: the length limit has no place there (0300 is exact at the call), but rec301 holds there too, and has to be handed in: a buffer that isn't empty keeps its 0301
def first301(nclass,f=1):
    """0300 not 00 -> 0301 not 00, as a limit: (0300 not 00) + (0301 is 00) <= 1. It holds in play at every place and has no phases."""
    L=['famdef %d rec301 1 2 768 769'%f,'famtab %d 0 0 '%f+' '.join(['0']+['1']*255),'famtab %d 0 1 '%f+' '.join(['1']+['0']*255),'famcarry %d '%f+' '.join(map(str,dict.fromkeys((*CARRY,*RECORD)))),
       'famrule %d 0 0 65535 -1 -1 1 %d %s'%(f,0x772,hx(8))]
    L.append('track 769')      # also in the routines that append a record without carrying the limit (85F1, 8325, 8A97): else their rows don't list 0301 at all
    n=nclass; L+=['class 768 0 2 %s %s %d %d'%(hx(1),hx(FULL&~1),0x89EA,0x8A26),'only %d %d %s'%(n,0x772,hx(8))]; L+=['class 2049 1 0  %d %d'%(0x80D3,0x80DB),'only %d %d %s'%(n+1,0x772,hx(8))]; n+=2
    # with the moving term 8F11 doesn't know 0300 exactly: empty or not is enough (empty: 8F28 writes 0301 itself; not empty: 0301 is not 00 and stays). BED8 puts a block back only if 0301 = 00, and then 0300 = 00
    for c,lo,hi in ((768,0x8F12,0x8F5E),(768,0x85F4,0x863F),(769,0xBED8,0xBEF9)): L+=['class %d 0 2 %s %s %d %d'%(c,hx(1),hx(FULL&~1),lo,hi),'only %d %d %s'%(n,0x772,hx(8))]; n+=1
    L+=['class 2050 1 0  %d %d'%(0x8327,0x832E),'only %d %d %s'%(n,0x772,hx(8))]; n+=1      # the demo's record, copied from its end: 0301 is written before 0300
    return L,n      # the colour routine: empty buffer or not; the NMI: buffer 1 or 2
def pal63(f,which,demo=False):
    """two small limits that keep 0300 = 63 away from the palette (pal63.py), needed once 0747 is not 00: which = 'R' (remainder by 7) or 'S' (sevens). Same places as the limit on the length, no classes of their own. Both together, never one alone.
    demo: S gets seven more in the demo (0770 = 00), where 8296 puts a record of 7 whatever still can come: 63 there, so at most 56 at a palette record, still not 63. In play 56 as before: the sum counts seven from the start."""
    if SLOTS5 and which=='S': return []      # with four or five awards 63 at the palette is possible; what it does is harmless and stands in s63.py. R stays
    import pal63 as P
    cells,k,tb={'R':(P.CR,P.KR,P.tabR),'S':(P.CS,P.KS,P.tabS)}[which]; extra=7 if demo and which=='S' else 0; k+=extra; ids={}; L=['famdef %d pal63%s %d %d '%(f,which,k,len(cells))+' '.join(map(str,cells)),'famcarry %d '%f+' '.join(map(str,CARRY))]
    def var(r,p,menu=False):
        h0=p[-1]=='h'; p=p[:-1] if h0 else p; p,more,cell=moved(p)
        y=[list(z) for z in tb(r,'P3' if p=='P3b' else 'P0' if p=='Pb' else QPLACE.get(p,p))]; kk=k-2 if p=='P3b' and which=='R' else k
        y[0]=[min(v,k+1) for v in y[0]]
        if p[0]=='Q': y[0]=[y[0][v+14] if v<242 else k+1 for v in range(256)]
        if p=='Pb' and which=='R': y[2]=[0]*256
        if p=='Pb' and which=='S': y[0]=[max(y[0][v],y[0][v+14] if v<242 else k+1) for v in range(256)]
        if h0 and which=='S': y[5]=[0]*256      # h is the last of S's six terms
        if more: y[0]=[y[0][v+more] if v+more<256 else k+1 for v in range(256)]
        if extra and not menu: y[0]=[min(v+extra,k+1) for v in y[0]]
        t=(kk,tuple(map(tuple,y)),p if p[0]=='Q' else '',cell)      # the slots of an award stay apart even with equal tables: BC27 gives X back as the slot
        if t not in ids:
            v=ids[t]=len(ids); L.append('famk %d %d %d'%(f,v,kk))
            for j,z in enumerate(t[1]): L.append('famtab %d %d %d '%(f,v,j)+' '.join(map(str,z)))
            if cell: L.append('famcell %d %d 0 %d'%(f,v,cell))
        return ids[t]
    for c in CARRY:
        for a,b,ret,p,s in PLACES[c]:
            for menu in ((True,False) if extra else (False,)):
                for r in range(4):
                    w={**({0x770:1} if menu else {}),0x772:1<<3,0x71F:PH[r],**s}; L.append('famrule %d %d %d %d %d %d %d '%(f,var(r,p,menu),a,b,c,ret,len(w))+' '.join('%d %s'%(q,hx(m)) for q,m in w.items()))
    if which=='S' and P06['A'] in CARRY:      # with the moving term 0300 isn't exact at the clock's call, and S alone doesn't know that remainder 1 and 4 never occur (6 more would then be a multiple of 7): split them off, R drops that half at once.
        bad=mk(v for v in range(256) if v%7 in (1,4)); L.append('class 768 0 2 %s %s %d %d %d %d'%(hx(bad),hx(FULL&~bad),0xB795,0xB797,0x8F06,0x8F06))      # no 'only' line, so it needs no number; pal63(.,'S') comes after every class that has one
    return L
