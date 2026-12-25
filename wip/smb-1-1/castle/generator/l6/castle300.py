"""castle300.py: the limit on the length of list 1 (0300) for piece F (castle, 25 December), as "fam" lines for the writer. Made after l300.py of the outdoor book.
 S = G(0300) + 14 for every number (012C-0131) that comes due before the list is emptied + 7 if colours are due + 14 while 000E = 04 (the pole's award is still to come); G(0) = 10 (a put-back wants an empty list)
 family A (casA): from the touch to the first emptying. S <= 152 / 167 / 182 at r = 2 / 1 / 0 (r = steps after this one until the list is emptied), 15 more once the flag has had its turn (the countdown puts 15 bytes there).
 family B (casB): from the first emptying on. Stages 0-2: S <= 115 / 120 / 135 / 150 at r = 3 / 2 / 1 / 0, behind the flag's turn 120 / 135 / 150 / 165; at r = 3 before the flag's turn G(v) = v + 10.
   Stages 3-5: S + 15 for each of the places 1-4 whose speed byte is FE FF 00 01 02 (a firework that can still pay) + 15 if 078F lets a firework be made before the list is emptied <= 226.
   Change of stage 2 -> 3: 150 + 60 + 15 = 225. A list of 226 bytes ends at 03E3, below the blocks that wait to be put back (03E4).
 family rec301: a list that isn't empty has a first byte.   families fwk1-4: a place in use with kind 16 has 00, 01 or 02 in its speed byte."""
from collections import namedtuple
FULL=(1<<256)-1;A,X,Y=2048,2049,2050;BIG=100000;ALL=(0,0xFFFF)
def mk(*v):
    m=0
    for x in v:
        for y in (x if hasattr(x,'__iter__') else (x,)): m|=1<<(y&255)
    return m
hx=lambda m:'%064x'%m
FLAG=0                                          # the place of the castle's flag (kind 31) in this small book
FWK=(1,2,3,4)                                   # places that can hold a firework: 5 has the flag of the pole for good
PH=[mk(0,4,5,8),mk(1,6),mk(2,7),mk(3)]          # 071F by r
C58=mk(0xFE,0xFF,0,1,2);EARLY=mk(0,1,2);LATE=FULL&~EARLY;EVEN=mk(range(0,256,2))
CELLA=[0x300]+list(range(0x12C,0x132))+[9,0xE];CELLB=CELLA+[0x58+i for i in FWK]+[0x78F]
P=namedtuple('P','seen done col cnt t78 more cell noE dk tag',defaults=(0,0,0,0,0,0,0,0,0,0))
E=P();N=P(t78=1)                                # E: end of a step .. NMI, 078F not counted yet; N: counted
def S(i,done=1): return P(seen=i,done=done,cnt=1,t78=1)      # in the step: i places have had their turn in 84C3
P0=S(0,0);P3=S(6);P4=P3._replace(col=1)
def tab(fam,late,r,p):
    g=[10]+list(range(1,256))
    if fam=='B' and not late and r==3 and not p.done: g=[v+10 for v in range(256)]
    t=[[g[v+p.more] if v+p.more<256 else BIG for v in range(256)]]
    for i in range(6): t.append([14 if 0x2B<=v<=0x2B+r-(1 if p.seen>i else 0) else 0 for v in range(256)])
    lo,hi=(1,r) if p.col else (0,r) if p.cnt else (1,r+1)
    t.append([7 if lo<=(-v)%8<=hi else 0 for v in range(256)])
    t.append([14 if v==4 and not p.noE else 0 for v in range(256)])
    if fam=='B':
        for i in FWK: t.append([15 if late and C58>>v&1 else 0 for v in range(256)])
        t.append([15 if late and v<=(r if p.t78 else r+1) else 0 for v in range(256)])
    return t
def limit(fam,late,r,p):
    if fam=='B': k=226 if late else ({3:120,2:135,1:150,0:165} if p.done else {3:115,2:120,1:135,0:150})[r]
    else: k=({2:167,1:182,0:197} if p.done else {2:152,1:167,0:182})[r]
    return k+p.dk
E6={0x773:1<<6};PL={}
def rets(q,*a): return [(*ALL,x+2,q,{}) for x in a]
before=lambda i:S(i,0 if i<=FLAG else 1)        # place i before its enemy has moved
after=lambda i:S(i,1);R6=range(6);B1=lambda i:1<<(1<<i).bit_length()-1
PL[0x8057]=([(0x8057,0x80D5,-1,E,E6),(0x80D8,0x80FB,-1,E,{}),(0x8EDD,0x8EDD,-1,E,E6),(0x8EE6,0x8EE6,-1,E,E6)]+[(*ALL,x+2,E,E6) for x in (0x80AB,0x80C3)]+rets(E,0x80E4,0x80E7,0x80EA,0x80ED)
   +[(0x80FE,0x810C,-1,E,{}),(0x8119,0x8119,-1,N,{})]
   +[(0x810E,0x8113,-1,E,{X:mk(range(0xF,0x24))}),(0x810E,0x8113,-1,N,{X:mk(range(0xF))}),(0x8116,0x8116,-1,E,{X:mk(range(0x10,0x24))}),(0x8116,0x8116,-1,N,{X:mk(range(0x10))}),(0x8117,0x8117,-1,E,{X:mk(range(0xF,0x24))}),(0x8117,0x8117,-1,N,{X:mk(range(0xF),0xFF)})]
   +[(0x811B,0x8175,-1,P0,{0x776:EVEN}),(0x8212,0x8212,0x8177,P0,{}),(*ALL,0x8177,E,E6),(0x8178,0x8181,-1,E,E6)]+rets(P0,0x814A,0x814D))
for a_,b_ in ((0x8082,0x80F3),(0x810E,0x8119),(0x811B,0x8138),(0x8138,0x8168)): PL[a_]=[r for r in PL[0x8057] if (r[2]==-1 and r[0]<=b_ and r[1]>=a_) or (r[2]!=-1 and a_<=r[2]-2<b_)]
for c in (0x8212,0x8231,0xAEDC): PL[c]=[(0x8212,0x8245,-1,P0,{}),(0xAEDC,0xAEDF,-1,P0,{}),(0xAEEA,0xAEEA,-1,P0,{}),(0x8E04,0x8E1B,-1,P0,{}),(*ALL,-1,E,E6)]
PL[0xAEEA]=([(0xAEEA,0xAF01,-1,P0,{})]+rets(P0,0xAEF3,0xAEFE)+[(0xAF03,0xAF05,-1,before(i),{X:1<<i}) for i in R6]+[(0xAF08,0xAF08,-1,after(i),{X:1<<i}) for i in R6]
   +[(0xAF0B,0xAF0B,-1,after(i+1),{X:1<<i}) for i in R6]+[(0xAF0C,0xAF0E,-1,after(i),{X:1<<i}) for i in range(1,7)]
   +[(0xC047,0xC047,0xAF07,before(i),{X:1<<i}) for i in R6]+[(*ALL,0xAF07,after(i),{8:1<<i}) for i in R6]+[(0x84C3,0x84C3,0xAF0A,after(i),{X:1<<i}) for i in R6]+[(*ALL,0xAF0A,after(i+1),{8:1<<i}) for i in R6]
   +[(0xAF10,0xAF38,-1,P3,{})]+rets(P3,0xAF10,0xAF13,0xAF16,0xAF19,0xAF20,0xAF26,0xAF29,0xAF2C,0xAF2F,0xAF32,0xAF35)
   +[(0x89E1,0x89E1,0xAF3A,P3,{}),(*ALL,0xAF3A,P4,{}),(0xAF3B,0xAF8F,-1,P4,{})]+rets(P4,0xAF4F,0xAF5E,0xAF64)+[(0x92B0,0x92B0,0xAF91,P4,{}),(*ALL,0xAF91,E,E6),(0xAF92,0xAF92,-1,E,E6)])
PL[0xAF01]=PL[0xAEEA]
for c in (0xB624,0xB689,0xD6D9,0xD73E): PL[c]=[(*ALL,-1,P0,{})]
FIRE,FIRE2,FIRE3=65551,65574,65575              # DA11, D795, E01B below a fireball: there 0008 is the fireball's number, not the enemy's place
for c in (FIRE,FIRE2,FIRE3): PL[c]=[(*ALL,-1,P0,{})]
def slot(a,b,f,ret=-1,**w): return [(a,b,ret,f(i),{8:1<<i,**w.get('when',{})}) for i in R6]
DONE=[(a,a) for a in (0xD311,0xBC48,0xD395,0xD3A1,0xD3AF)]      # the ends (RTS) of the flag's turn
FL=[r for a,b in DONE for r in slot(a,b,after)]
owe=lambda i:after(i)._replace(more=15)
# C047: a place in use. An empty one carries the limit only in stages 3 to 5 (where a firework can be made in it); before that nothing under C053 writes a byte of the sum
PL[0xC047]=([(0xC047,0xC04E,-1,before(i),{X:1<<i,0xF+i:FULL&~1}) for i in R6]+[(0xC047,0xC04E,-1,before(i),{X:1<<i,0xF+i:1,0x746:LATE}) for i in R6]+FL
   +[r for a,b in ((0x8000,0xC046),(0xC050,0xC052),(0xC05F,0xC0CB),(0xC882,0xFFFF)) for r in slot(a,b,before)]+slot(0xC053,0xC05E,before,when={0x746:LATE})+slot(0xC0CC,0xC881,before,when={0x746:LATE}))
for c in (0xC053,0xC226,0xC26C,0xC2F1,0xC30E,0xC363,0xC7A0): PL[c]=slot(*ALL,before,when={0x746:LATE})
PL[0xC63D]=slot(0xC647,0xC683,lambda i:before(i)._replace(dk=-15),when={0x746:LATE})+slot(*ALL,before,when={0x746:LATE})      # 078F is 20 already, the speed byte not yet 00
for c in (0xD2D9,0xD2F2,0xD34E,0xD3A2): PL[c]=FL+slot(*ALL,before)
AWAY=lambda f:[r for a,b in ((0xD336,0xD34B),(0xBC36,0xBC36)) for r in slot(a,b,f)]+slot(*ALL,f,ret=0xD341)
PL[0xD312]=FL+slot(0xD31D,0xD334,owe)+slot(*ALL,owe,ret=0xD330)+AWAY(owe)+slot(*ALL,before)      # the countdown: 15 bytes on their way
PL[0xD295]=[(0xD29F,0xD2A3,-1,owe(i),{8:1<<i,0x58+i:8}) for i in R6]+slot(0xBC48,0xBC48,after)+slot(0xD2BD,0xD2CA,owe)+AWAY(owe)+slot(*ALL,after)      # a firework's end: its speed byte went from 02 to 03, 15 bytes on their way
UNDER=(0xC8E0,0xC905,0xD795,0xD853,0xDA11,0xDA33,0xDAB4,0xDB1C,0xDFC1,0xE01B,0xE124,0xE18E)
for c in UNDER: PL[c]=slot(*ALL,after)
# the floating numbers, 84C3: from the timer's step 2B -> 2A until BC27 has added its 14
q=lambda i:after(i+1)._replace(more=14,tag=i+1);AW=[]
for i in R6:
    s={8:1<<i};b,a=after(i),after(i+1)
    AW+=[(lo,hi,-1,b,s) for lo,hi in ((0x84C3,0x84C3),(0x84C6,0x84D5),(0x84DB,0x84DB))]+[(0x84DE,0x84E0,-1,q(i),{**s,A:1<<0x2B}),(0x84E2,0x84FD,-1,q(i),s),(0xBC27,0xBC27,0x84FF,q(i),s),(*ALL,0x84FF,a,s),(0x84D7,0x84DA,-1,a,s),(0x84DE,0x84E0,-1,a,s),(0x8500,0x8566,-1,a,s),(0xE5C1,0xE5C7,-1,a,s),(0x8486,0x8486,-1,a,s)]
PL[0x84C3]=AW+[(0x84C3,0x84C3,-1,after(i),{X:1<<i}) for i in R6]+slot(*ALL,lambda i:after(i+1))
PL[0xBED4]=[(*ALL,-1,P3,{})];PL[0x89E1]=[(0x89E1,0x8A26,-1,P3,{}),(*ALL,-1,P4,{})]
# the pole, B855: the award (14) comes before 000E = 05
PD=P3._replace(more=14,noE=1);PN=P3._replace(noE=1)
PL[0xB855]=[(0xBC27,0xBC27,0xB8A7,PD,{}),(*ALL,0xB8A7,PN,{}),(0xB855,0xB8A5,-1,P3,{}),(0xB8A8,0xB8AA,-1,PN,{}),(0xB8AC,0xB8B5,-1,P3,{})]+rets(P3,0xB8AC,0xB8AF,0xB8B2)
# the ways to 8F06 with names of their own: A from 84FD, D from the pole, E from the flag and the fireworks
NA,ND=(65537,65538,65539),(65554,65555,65556);NE=65570
def way(c,x,y,s): PL.setdefault(c,[]);PL[c]+=[(0x8F06,0x8F06,0xBC38,x,s),(*ALL,0xBC38,y,s),(*ALL,0xBC2F,x,s),(0xBC27,0xBC36,-1,x,s),(0xBC39,0xBC48,-1,y,s)]
for c in NA:
    for i in R6: way(c,q(i),after(i+1)._replace(tag=i+1),{8:1<<i})
for c in ND: way(c,PD,PN,{})
for i in R6: way(NE,owe(i)._replace(tag=i+1),after(i)._replace(tag=i+1),{8:1<<i})
# 8F06 prints two records, for the low and then the high digit; a record of digit n has D[n+1 & 15] bytes. While 8F11 works the length is in X or 0002: the moving term
PLEN=(9,9,9,5,5,6);rec=lambda n:PLEN[(n+1)&15] if (n+1)&15<6 else 0
P06=dict(A=65541,D=65557,E=65571);P11=dict(A=65544,D=65558,E=65572);P12=dict(A=65547,D=65559,E=65573)
CTX=dict(A=[(after(i+1)._replace(tag=i+1),{8:1<<i}) for i in R6],D=[(PN,{})],E=[(after(i)._replace(tag=i+1),{8:1<<i}) for i in R6]);VAL=dict(A=(0x02,0x13),D=(0x02,0x13),E=(0x04,0x14))
for c,L in CTX.items():
    for t_ in (P06,P11,P12): PL[t_[c]]=[]
    for v in VAL[c]:
        d0,d1=rec(v&15),rec(v>>4)
        for b,s in L:
            w={0:1<<v,**s};at=lambda n,cell=0:b._replace(more=n,cell=cell)
            PL[P06[c]]+=[(0x8F06,0x8F06,-1,at(d0+d1),{A:1<<v,**s}),(0x8F08,0x8F08,-1,at(d0+d1),w),(0x8F11,0x8F11,0x8F0A,at(d0+d1),w),(*ALL,0x8F0A,at(d1),w),(0x8F0B,0x8F11,-1,at(d1),w),(*ALL,-1,at(0),w)]
            for name,d,T in ((P11[c],d0,d1),(P12[c],d1,0)):
                W=[(0x8F11,0x8F1D,-1,at(d+T),w),(0x8F20,0x8F39,-1,at(d+T,X),w),(0x8F3B,0x8F45,-1,at(d+T,2),w)]
                for k in range(d-2): W+=([(0x8F47,0x8F4D,-1,at(k+3+T,X),{3:1<<k,**w}),(0x8F4E,0x8F4F,-1,at(k+2+T,X),{3:1<<k,**w})] if k else [])+[(0x8F51,0x8F51,-1,at(k+3+T,X),{3:1<<k,**w})]
                PL[name]+=W+[(0x8F53,0x8F58,-1,at(3+T,X),w),(0x8F59,0x8F59,-1,at(2+T,X),w),(0x8F5A,0x8F5A,-1,at(1+T,X),w),(0x8F5B,0x8F5B,-1,at(T,X),w),(0x8F5E,0x8F5E,-1,at(T),w)]
CARRY=sorted(PL)
FWC=sorted({0x8057,0x8082,0x810E,0x811B,0x8138,0x8212,0xAEDC,0xAEEA,0xAF01,0xB624,0xB689,0xD6D9,0xD73E,0xC047,0xC053,0xC226,0xC26C,0xC2F1,0xC30E,0xC363,0xC63D,0xC7A0,0xC8E0,0xC905,0xC998,0xCA77,0xD295,0xD795,0xDA33,0xDAB4,0xDB1C,0xDFC1,0xE01B,0xE124,0xE18E,0xE87D,FIRE2,FIRE3})
RECORD=(0x8A61,0x8A6D,0x8F06,0x8F11,0xBC27,0xBC36)
ALIAS=['aliasin %d %d %d'%(0xBC36,c,NE) for c in (0xD312,0xD295)]+['aliasin %d %d %d'%(0x8F06,NE,P06['E']),'aliasat %d %d %d %d'%(0x8F11,0x8F0A,P06['E'],P11['E']),'aliasin %d %d %d'%(0x8F11,P06['E'],P12['E'])]
ALIAS+=['alias %d %d %d'%(0xBC27,0xB8A7,ND[0]),'aliasin %d %d %d'%(0xBC30,ND[0],ND[1]),'aliasin %d %d %d'%(0xBC36,ND[1],ND[2])]+['aliasin %d %d %d'%(0x8F06,n,P06['D']) for n in ND]+['aliasat %d %d %d %d'%(0x8F11,0x8F0A,P06['D'],P11['D']),'aliasin %d %d %d'%(0x8F11,P06['D'],P12['D'])]
ALIAS+=['aliasin %d %d %d'%(0xD795,0xD73E,FIRE2),'aliasin %d %d %d'%(0xDA11,FIRE2,FIRE),'aliasin %d %d %d'%(0xE01B,FIRE2,FIRE3)]
def family(f,name,fam):
    """the lines of A or B; the same tables appear once"""
    cells=CELLA if fam=='A' else CELLB;ids={};L=['famdef %d %s %d %d '%(f,name,226,len(cells))+' '.join(map(str,cells)),'famcarry %d '%f+' '.join(map(str,CARRY))]
    def var(late,r,p):
        t=(limit(fam,late,r,p),tuple(map(tuple,tab(fam,late,r,p))),p.cell,p.tag)
        if t not in ids:
            v=ids[t]=len(ids);L.append('famk %d %d %d'%(f,v,t[0]))
            for j,y in enumerate(t[1]): L.append('famtab %d %d %d '%(f,v,j)+' '.join(map(str,y)))
            if p.cell: L.append('famcell %d %d 0 %d'%(f,v,p.cell))
        return ids[t]
    n=0
    for c in CARRY:
        for lo,hi,ret,p,w in PL[c]:
            for r in range(4 if fam=='B' else 3):
                for late in ((0,1) if fam=='B' else (0,)):
                    s={0x71F:PH[r],**w}
                    if fam=='B':
                        z=(LATE if late else EARLY)&w.get(0x746,FULL)
                        if not z: continue
                        s[0x746]=z
                    L.append('famrule %d %d %d %d %d %d %d '%(f,var(late,r,p),lo,hi,c,ret,len(s))+' '.join('%d %s'%(x,hx(m)) for x,m in s.items()));n+=1
    print(name,len(ids),'tables',n,'rules',len(CARRY),'routines');return L
def rec301(f):
    return ['famdef %d rec301 1 2 768 769'%f,'famtab %d 0 0 '%f+' '.join(['0']+['1']*255),'famtab %d 0 1 '%f+' '.join(['1']+['0']*255),'famcarry %d '%f+' '.join(map(str,sorted({*CARRY,*RECORD}))),'famrule %d 0 0 65535 -1 -1 0'%f,'track 769']
def firework(f,i):
    """place i in use + kind 16 + speed byte not 00-02 <= 2; for the two instructions between F = 1 and speed = 00, and from the count to 3 until the place is given up, 3"""
    one=lambda g:' '.join('1' if g(v) else '0' for v in range(256));L=['famdef %d fwk%d 2 3 %d %d %d'%(f,i,0xF+i,0x16+i,0x58+i),'famk %d 1 3'%f]
    for v in (0,1): L+=['famtab %d %d 0 '%(f,v)+one(lambda x:x),'famtab %d %d 1 '%(f,v)+one(lambda x:x==0x16),'famtab %d %d 2 '%(f,v)+one(lambda x:x>2)]
    s=hx(1<<i);L.append('famcarry %d '%f+' '.join(map(str,FWC)))
    for a,b,w in ((0xC682,0xC683,'1 8 '+s),(0xD29F,0xD2A3,'2 8 %s %d %s'%(s,0x58+i,hx(8))),(0xD2BD,0xD2BF,'1 8 '+s)): L.append('famrule %d 1 %d %d -1 -1 %s'%(f,a,b,w))
    return L+['famrule %d 0 0 65535 -1 -1 0'%f]
SUMCELLS=sorted({*CELLB,0x301,*(c+i for c in (0xF,0x16,0x58) for i in FWK),0x71F,0x746,8})      # what a carrying routine has to know at its entry
