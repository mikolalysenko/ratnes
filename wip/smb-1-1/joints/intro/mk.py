#!/usr/bin/env python3
"""mk.py PART OUT.cfg: writes the config of one file of the stretch B2FD -> control in 1-2 for the writer (bw96g). Parts: A P T U W Q L F, see PARTS.
Base (opcodes, live flags, order, inline routines) from book-safety11/e68.cfg; table = values seen in trace3's planted runs (v.sets) widened by OPEN and WIDE; classes, prices and ends per part below."""
import sys,os
D=os.environ.get('INTRO_D','$TMP/intro')
BASE='$WORK/intro/base.cfg'
FULL=(1<<256)-1
def S(*v):
    m=0
    for x in v:
        if isinstance(x,tuple):
            for y in range(x[0],x[1]+1): m|=1<<y
        else: m|=1<<x
    return m
hx=lambda m:'%064x'%m
def R(a,b): return list(range(a,b+1))
ORDER='APTUWQLF'
def seen(part):
    k=ORDER.index(part);b=open(D+'/v.sets','rb').read()[k*65536:(k+1)*65536];return [int.from_bytes(b[32*c:32*c+32],'little') for c in range(2048)]
def border(k):
    b=open(D+'/v.gates','rb').read()[k*65536:(k+1)*65536];return [int.from_bytes(b[32*c:32*c+32],'little') for c in range(2048)]
# cells that nobody bounds: scratch, step counter, sound, stack, sprites, pads, lives, coins, timers 07A2-07A6 (only counted down), random numbers, digits
CLOCK=[0x7F8,0x7F9,0x7FA]      # digits of the clock: written in the first step of F (9131), read in its last one (B74F)
LOOSE9='TUWQ'      # 0009 is 0 after the clearing steps (A, first step of L) and counts the steps that aren't paused; the wait T loses it, the first step of L sets it again
IDLE=[0x74C,0x74D,0x74F,0x751,0x755,0x75D,0x761,0x762,0x764,0x765,0x775]      # entrance page, Mario's place on the screen (read in F only), hidden 1-up, the other player's level, scroll: open from the start on
OPEN=IDLE+R(0,7)+R(0xF0,0xFF)+R(0x160,0x2FF)+[0x6FC,0x6FD,0x74A,0x74B,0x75A,0x75E]+R(0x7A2,0x7AF)+R(0x7B0,0x7CF)+[0x777,0x778,0x779]+R(0x7D7,0x7FF)
CARRY=R(0x132,0x139)      # carries of the digits (8F5F)
FORGET=R(0x200,0x2FF)+R(0x7A2,0x7AF)+R(0x7D7,0x7FA)      # never known in a row: sprites, timers that nobody reads, digits
LIST=R(0x302,0x33F)+R(0x342,0x397)      # picture lists: what they hold only goes to the picture chip
def base():
    keep=('op','live','rpo','fresh','dull','sharp','inline','start','wide','limit');out=[]
    for l in open(BASE):
        w=l.split()
        if w and w[0] in keep: out.append(l.rstrip())
    out+=['loadany 48188','stackrow '+' '.join(map(str,range(0x100,0x160))),'pwidest 1000000','bondto 1 2','begin 32855 255 1','pleak 100000','endkeep','frames 32855','fmt3']
    return out
WID={}      # widen.txt: PART CELL SET (hex), values that a run asked for (widen.py)
HERE=os.path.dirname(os.path.abspath(__file__))
if os.path.exists(HERE+'/widen.txt'):
    for l in open(HERE+'/widen.txt'):
        w=l.split()
        if len(w)==3: WID.setdefault(w[0],[]).append((int(w[1]),int(w[2],16)))
ALONE=os.environ.get('ALONE')      # ALONE=1: for a test of one file alone: its exits lead to member 2 (endat), not into a gate
END=lambda c:'endat' if c.part=='F' or ALONE else 'endgate'
class Cfg:
    def __init__(s,part): s.part=part;s.l=base();s.top=seen(part);s.n=0;[s.top.__setitem__(c,s.top[c]|v) for c,v in WID.get(part,[])];s.l.append('pay 24');s.free=OPEN+([9] if part in LOOSE9 else []);s.gone=list(FORGET);keep=set(CLOCK if part=='F' else []);s.free=[c for c in s.free if c not in keep];s.gone=[c for c in s.gone if c not in keep];[s.open(c) for c in s.free];s.open(*CARRY)
    def open(s,*cs):
        for c in cs: s.top[c]=FULL
    def wide(s,c,*v): s.top[c]|=S(*v)
    def cls(s,cell,exact,sets,*at,main=False,name=None):
        s.l.append('class %d %d %d %s%s'%(cell,exact,len(sets),' '.join(hx(x) for x in sets),''.join(' %d %d'%(a if isinstance(a,tuple) else (a,a)) for a in at)));k=s.n;s.n+=1
        if main: s.l.append('mainclass %d'%k)
        return k
    def price(s,cell,f): s.l.append('price %d '%cell+' '.join(str(f(v)) for v in range(256)));s.paid=getattr(s,'paid',[])+[cell]
    def add(s,*x): s.l+=x
    def write(s,fn):
        out=list(s.l);own=[]
        for c in range(2048):
            if s.top[c]!=FULL: out.append('top %d %s'%(c,hx(s.top[c])));own.append(c)
        if os.environ.get('FROM'): out+=['pre'+l.rstrip() for l in open(D+'/%s.cfg'%os.environ['FROM']) if l.startswith('top ')]
        out.append('own '+' '.join(map(str,own)));open(fn,'w').write('\n'.join(out)+'\n')
one=lambda *v:[S(x) for x in v]
f1=lambda v:504*(7-v) if v<=7 else 0
# 077F at the idle loop after B2FD's step is q; from there the stretch takes 528 + p(q) steps at least. DEC of 00 and of 81 to FF is negative: reload with 14 hex at once. 06: 0747 >= 2 lets one tick out, then 06 is as good as 07 without
pA=lambda q:0 if q==6 else q-7 if 7<=q<=0x80 else q+14 if q<=5 else 14
pP=lambda q:q-6 if 6<=q<=0x80 else q+15 if q<=5 else 15      # the same from the first idle loop of P (073C = 0) on: 527 + p
fA=lambda v:24*(121-pA(v))
fP=lambda v:24*(122-pP(v))
f2=lambda v:24*(122-v) if v<=0x80 else 24*123      # in the wait: v more steps until 07A0 falls
GOALS=['goal 1887 7','goal 1904 2','known 1887 0 255','known 1904 1 255']
INL=set()
for l in open(BASE):
    if l.startswith('inline '): INL|=set(map(int,l.split()[1:]))
def cells(t):
    out=[]
    for z in t.split(','):
        if z: a,b=(z.split('-')+[z])[:2] if '-' in z else (z,z);out+=R(int(a,16),int(b,16))
    return out
def inputs(part):
    "{routine: (registers, cells it reads first or may leave alone)}, cells that differ between runs at the same step"
    I={};V=[]
    for l in open(D+'/inputs.txt'):
        w=l.split()
        if w[0]=='V' and w[1]==part: V=cells(w[2]) if len(w)>2 else []
        if w[0]=='R' and w[1]==part:
            z=dict(x.split('=') for x in w[6:]);I[int(w[2],16)]=([2048+'AXY'.index(c) for c in z['regs']],sorted(set(cells(z['in']))|set(cells(z['flow']))))
    return I,V
def needed(part):
    "cells that a step of this part or of a later one reads before it writes them: only these count at the idle loop"
    need=set()
    for l in open(D+'/inputs.txt'):
        w=l.split()
        if w[0]=='R' and w[2]=='8082' and ORDER.index(w[1])>=ORDER.index(part): need|=set(cells(dict(x.split('=') for x in w[6:])['in']))
    return need
def alive(part):
    "{address: cells and registers that are read later before they are written} from live.cc"
    b=open(D+'/live.bin','rb').read();return {b[i+1]|b[i+2]<<8:int.from_bytes(b[i+3:i+260],'little') for i in range(0,len(b),260) if chr(b[i])==part}
SOUND=0xF2D0
_rom=open('$ROM','rb').read()[16:16+32768]
RTS=sorted({int(l.split()[0],16) for p in ORDER for l in open(D+'/v-%s.cov'%p) if _rom[int(l.split()[0],16)-0x8000]==0x60 and (int(l.split()[0],16)>SOUND or 0x8E5C<int(l.split()[0],16)<0x8E92)})      # a routine that is only an RTS stays in its caller
DRAW=[(0xEBB2,0xEBB6),(0xEEE9,0xF12F),(0xF282,0xF2C9)]      # drawing Mario: where he is and which sprites he has doesn't tell rows apart
DRAWN=[2,5,0x3AD,0x3B8,0x755,2048,2050]
SHUF=[0x6E0]+R(0x6E4,0x6FB)      # sprite shuffler: runs on in a pause
def mays(part):
    "for each routine the bytes that it may write"
    out={}
    for l in open(D+'/inputs.txt'):
        w=l.split()
        if w and w[0]=='R' and w[1]==part: out.setdefault(int(w[2],16),set()).update(cells(dict(x.split('=') for x in w[6:]).get('may','')))
    return out
def exact(c,skip=(),also={},seg=True,more=()):
    "one contract for each combination of exact inputs, one row for each combination of exact bytes; sound and pads stay open"
    I,V=inputs(c.part);A=alive(c.part);M=mays(c.part);c.wide(0x776,0x80)
    if c.part=='T': V=inputs('P')[1]      # the steps of the wait can't be compared one by one
    c.add(*['rlivex %d %s'%(p,v.to_bytes(257,'little').hex()) for p,v in sorted(A.items())]+['listcut']);st=set(R(0x160,0x1FF));no=(set(V)|set(R(0x132,0x138))|set(more)|st|set(c.free)|set([0x6D4] if c.part in LOOSE9 else []))-set(R(0,7))
    c.add('rnot '+' '.join(map(str,sorted(no))),'rless 32903 2048','rless 32906 2048','rless 32908 2048','rless 32911 2048','rless 32914 2048','rall 32855 36444 36498 %d'%SOUND+''.join(' %d %d'%(p,p) for p in RTS),'vkey 36458 2049','enter 36458 2049')
    for p,(regs,cs) in sorted(I.items()):
        if p in INL or p in(0x8082,0x8E6A) or p in skip: continue
        cs=[x for x in cs if x not in st and x not in c.gone]+also.get(p,[])
        pays=[x for x in getattr(c,'paid',[]) if x in M.get(p,())];cs+=[x for x in pays if x not in cs]      # a routine that writes a price byte has to know its old value, or the price falls to the lowest
        if p>=SOUND or p==0x8E5C: c.add('enter %d'%p+''.join(' %d'%r for r in regs));continue
        loose=DRAWN if c.part in 'WQ' and any(a<=p<=b for a,b in DRAW) else ()
        c.add('vkey %d '%p+' '.join(map(str,[x for x in regs+cs if x in pays or x not in no and x not in loose and A.get(p,-1)>>x&1])),'enter %d '%p+' '.join(map(str,regs+cs)))
    if c.part in 'WQ':
        # the shuffler adds 58, 48 or 38 and, over FF, 28: an offset keeps its remainder by 8 and is 28 or more, so nothing is drawn past 02FF
        for i,v in enumerate((4,0x30,0x48,0x60,0x78,0x90,0xA8,0xC0,0xD8,0xE8,0x24,0xF8,0xFC,0x28,0x2C)): c.top[0x6E4+i]=S(v) if v<0x28 else S(*[x for x in range(0x28,256) if x%8==v%8])
        for x in range(0x6F3,0x6FC): c.top[x]=S(*range(0,256,8))
        c.add('forget '+' '.join(map(str,SHUF)))
        run=sorted({int(l.split()[0],16) for l in open(D+'/v-%s.cov'%c.part)})
        c.add(*['rless %d '%p+' '.join(map(str,DRAWN)) for p in run if any(a<=p<=b for a,b in DRAW)])
        if c.part in 'WQ': c.add(*['wide %d 5 %d'%(p,0x755) for p in run if any(a<=p<=b for a,b in DRAW)])      # the camera is locked there (0723 = 1), nobody needs Mario's place on the screen
    if c.part in LOOSE9: c.cls(0x6D4,1,[S(v) for v in range(256)],(0x8A29,0x8A35))      # INC, then back to 0 at 6: the value has to be known there
    c.add('forget '+' '.join(map(str,c.gone)))
    c.add('start '+' '.join(str(p) for p in sorted(I) if p not in INL and p!=0x8082))
    if seg: c.add('segment 33038 33049 -1 '+hx(0))
    return no
def start(c,k,no=(),**also):
    "the start row: what trace3 saw at border k, where that is less than the table"
    B=border(k)
    for x in range(2048):
        if x in no or x in c.free or c.top[x]==FULL: continue
        if B[x]!=c.top[x]: c.add('first %d %s'%(x,hx(B[x])))
def pieces(c,f,own):
    """077F with the price list f. The price falls where 077F passes the best value, and g rises there, so a row may never mix values that have passed this place with values that have not. own = the values that may have passed, each a class of its own"""
    c.price(0x77F,f);k=max(own);rest=[v for v in range(1,k+1) if v not in own]
    c.cls(0x77F,0,[S(0)]+[S(v) for v in own if v]+([S((rest[0],rest[-1]))] if rest else [])+[S((k+1,0x80)),S((0x81,255))],main=True)
    c.cls(0x77F,1,[S(v) for v in range(256)],(0x8102,0x8109))      # the tick: exact there, so that the one value that passes gets its 504
LOWOPEN=[x for x in range(0x74C) if x not in(0x300,0x301,0x340,0x341)]
def A():
    "the step after B2FD: 8FE4 clears 0000-074B but for 0160-01FF. Everything there may hold anything before"
    c=Cfg('A');c.add(*GOALS);pieces(c,fA,[6]);c.open(0x77F);c.open(*range(0x74C));c.open(*R(0x780,0x7A1));c.open(0x774);c.wide(0x776,0x80)
    no=exact(c,skip=(0x8EDD,0x8EED),more=R(0x780,0x7A3)+[0x776,0x774]);B=border(0)
    # the list at 0301 may still hold anything (written in B2FD's step before the call): it is only read, through a pointer that nobody knows
    c.cls(2048,0,[S((0,0x7F)),S((0x80,255))],(0x8EA3,0x8EA9),(0x8EED,0x8EF0))      # bit 7 of the value for 2000: no interrupt may come up inside the interrupt
    c.add('enter 36573 0 1 1912','vkey 36573 0 1','enter 36589 2048 2050','vkey 36589','loadany '+' '.join(map(str,(0x8E96,0x8E9C,0x8EB9,0x8EE2))),'wide 36578 0 1 2050','wide 36534 2049 2050','wide 36498 0 1 2050',*['rless %d 0 1 2048 2049 2050'%p for p in range(0x8E92,0x8EF4)])
    for x in range(0x74C,0x780):
        if x in no or x in c.free or c.top[x]==FULL or x==0x773: continue
        if x in(0x774,0x776): continue
        if B[x]!=c.top[x]: c.add('first %d %s'%(x,hx(B[x])))
    c.add('first 1826 '+hx(S(0)))      # 0722 := 0 in B213, so neither the wait for sprite 0 nor the shuffler runs
    c.add('first 1907 '+hx(S(0)))      # 0773 is 00 after B2FD's step (80DB, and nothing draws after B2FD)
    c.add('first 1910 '+hx(S(0,0x80)),'rall '+' '.join('%d %d'%(p,p) for p in (0x90CC,)),END(c)+' 32855 1 1906 '+hx(S(1)));return c
def P():
    "screen before the wait: 073C = 0 to 7, 6 steps"
    c=Cfg('P');c.add(*GOALS);pieces(c,fP,range(6));c.open(0x77F)
    c.open(*LIST);no=exact(c);start(c,1,no);c.add(END(c)+' 32855 1 1852 '+hx(S(7)))
    return c
def T():
    "the wait: 073C = 7 until 07A0 = 0. 139 steps in our run, 127 at least"
    c=Cfg('T');c.add(*GOALS);c.price(0x7A0,f1);c.price(0x77F,f2);c.wide(0x77F,(0,0x7F),255);c.open(*LIST);no=exact(c,more=(0x77F,));c.add('zkey 1952');start(c,2,no)
    c.cls(0x7A0,0,[S(0),S((1,255))],(0x810E,0x8181),(0x8212,0x8240),(0x8567,0x8900),(0x8E04,0x8E1B))      # only the tick that brings 07A0 to 0 sets 077F to 14 hex
    c.add('first 1952 '+hx(S(7)),'first 1919 '+hx(S((0,0x7A))),END(c)+' 32855 1 1852 '+hx(S(8)));return c
def plain(part,end,*lines,opens=()):
    "a part in which every step is known: no price terms, one row chain"
    c=Cfg(part);c.add(*GOALS);c.open(*LIST);c.open(*opens);no=exact(c);start(c,ORDER.index(part),no)
    if part in 'WQF':
        c.cls(0x776,0,[S(*range(0,256,2)),S(*range(1,256,2))],(0x80F0,0x8171))      # paused or not
    c.add(END(c)+' 32855 %d '%len(end)+' '.join('%d %s'%(cell,hx(S(*vals))) for cell,vals in end),*lines);return c
def U():
    "rest of the screen: 073C = 8 to 0E, 0772 = 2; 17 steps"
    return plain('U',[(0x772,(3,))])
def L():
    "loading of 1-2: 24 steps"
    return plain('L',[(0x772,(3,))])
def F():
    "falling until control in 1-2: 18 steps"
    return plain('F',[(0xE,(8,))])
def Q():
    "side pipe: 06DE from 9E to 0, 158 steps"
    return plain('Q',[(0x772,(0,))])
def W():
    "the walk to the side pipe: 177 steps"
    return plain('W',[(0x6DE,(0x9E,))])
PARTS={'A':A,'T':T,'P':P,'U':U,'L':L,'F':F,'Q':Q,'W':W}
if __name__=='__main__': PARTS[sys.argv[1]]().write(sys.argv[2])
