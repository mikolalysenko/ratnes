"""mk.py BASE.cfg OUT.cfg [step[=value] ..]: the room's settings with the limit on 0300, built up step by step (see NOTES.md)"""
import sys
base,out=sys.argv[1:3];opt=dict((a.split('=',1)+[''])[:2] for a in sys.argv[3:])
L=open(base).read().rstrip('\n').split('\n')
E=(1<<256)-1
A,X,Y=2048,2049,2050
R=lambda a,b:range(a,b+1)
H=lambda v:'%064x'%(v if isinstance(v,int) else sum(1<<x for x in v))
rest=lambda *vs:E&~sum(1<<x for v in vs for x in v)
def cells(s): return [c for w in s.split(',') if w for c in range(int(w.split('-')[0],16),int(w.split('-')[-1],16)+1)]
def add(l): L.append(l)
def drop(pre):
    n=len(L);L[:]=[l for l in L if not l.startswith(pre)];return n-len(L)
def top(c,s): drop('top %d '%c);add('top %d %s'%(c,H(s)))
def gettop(c):
    for l in L:
        if l.startswith('top %d '%c): return int(l.split()[2],16)
    return E
# Start sets: start-sets.txt has one line "ROW CELL SET" (cell in hex, set as 64 hex digits) for every cell that this script asks for; they come from the end of the chain that loads the room.
FIRST={}
for l in open(__import__('os').path.join(__import__('os').path.dirname(__import__('os').path.abspath(__file__)),'start-sets.txt')):
    w=l.split()
    if w and w[0]!='#': FIRST[int(w[0]),int(w[1],16)]=int(w[2],16)
KS=((0,8),(1,11)) if any(l.startswith('alsofirst 1 ') for l in L) else ((0,8),)      # one start row (control) or two (and the clock at 000)
ENDS=len(KS)>1 or 'alsofirst 0 14 '+H([8]) in L      # the base starts at the first step of control
def first(c,s):
    if ENDS:
        for k,w in KS:
            if not any(l.startswith('alsofirst %d %d '%(k,c)) for l in L): add('alsofirst %d %d %s'%(k,c,H(FIRST[k,c])))
        return
    drop('alsofirst 0 %d '%c);add('alsofirst 0 %d %s'%(c,H(s)))
def nclass(): return sum(l.startswith('class ') for l in L)
def cls(cell,sets,*ranges,exact=0,only=()):      # a class: sets, address ranges; only = [(cell, set)]; returns its number
    k=nclass();add('class %d %d %d %s %s'%(cell,exact,len(sets),' '.join(H(s) for s in sets),' '.join('%d %d'%r for r in ranges)))
    for c,s in only: add('only %d %d %s'%(k,c,H(s)))
    return k
def unlist(word,cs):      # take cells out of a line that lists cells
    cs={str(c) for c in cs}
    for i,l in enumerate(L):
        w=l.split()
        if w and w[0]==word: L[i]=' '.join([w[0]]+[x for x in w[1:] if x not in cs])
def unedrop(cs,pcs=None):      # entries that shall know these cells after all
    cs={str(c) for c in cs};n=0
    for i,l in enumerate(L):
        w=l.split()
        if w and w[0]=='edrop' and (pcs is None or int(w[1]) in pcs) and cs&set(w[2:]):
            L[i]=' '.join(w[:2]+[x for x in w[2:] if x not in cs]);n+=1
    L[:]=[l for l in L if not (l.startswith('edrop ') and len(l.split())<3)]
    return n
if 'cutto' in opt: add('cutto '+' '.join(str(int(x,16)) for x in opt['cutto'].split(',')))
SPEED=list(R(0xD0,0xFF))+list(R(0,0x2F))      # at most 3 px a step (2F/16 and the carry; D0/16 = -3); from the start with 0701 = 01 it reaches D4..2C
if 'A' in opt:      # his speed 0057 stays within D8..28 (one or two more before it is cut back, B5ED, B60B) and his page 006D is 00 once the edges of the picture are tested (F1F6, B013-B021)
    top(0x57,SPEED);VOK=list(R(0xD8,0xFF))+list(R(0,0x28));drop('widen 87 ');add('widen 87 3 %s %s %s'%(H([0]),H(VOK),H(E)));cls(A,[VOK,R(0x29,0x2F),R(0xD0,0xD7)],(0xB5ED,0xB5F2),(0xB60B,0xB610))      # after the cut (B5EF, B60D) his speed is in D8..28
    top(0x6D,[0xFE,0xFF,0,1,2]);drop('widen 109 ')
    k6d=cls(0x6D,[[0],[1,2],[0xFE,0xFF]],(0xF1F6,0xF22A),(0xF26D,0xF281),(0xB000,0xB02E));add('variant %d %d'%(0xF1F6,k6d));add('pwrites %d %d %d %d'%(0xAF93,0x57,0x6D,0x86))      # pwrites: said from the start, else a caller keeps its own old set over the first calls
    for c in (0x57,0x6D,0x86,0x400,0x450,0x456,0x700,0x701,0x702,0x703,0x705,0x773,0x398,0x784,0x787): first(c,[0])
COINS=[0x530+c for c in R(5,9)]+[r+c for r in(0x550,0x570) for c in R(4,10)]
COL=[list(R(16*c,16*c+15)) for c in R(4,10)];COL.append([v for v in range(256) if not 0x40<=v<0xB0])
ROW=[[0x30],[0x50],[0x70],[v for v in range(256) if v not in(0x30,0x50,0x70)]]
if 'B' in opt:      # the 19 coin cells are followed, no other cell can hold a coin; at the lookup of the map (E3F0) a coin's cell and his x are known together
    unlist('forget',COINS);n=0
    for c in range(0x500,0x6A0):
        if c not in COINS: top(c,gettop(c)&~(1<<0xC2));n+=1
    for c in (0x3E8,0x3E9): top(c,gettop(c)&~(1<<0xC2))
    add('readtight 134 '+' '.join(map(str,COINS)));add('readfrom '+' '.join(str(p) for p in (0xE3F0,0xE3E8,0xE3E9,0xE3EA,0xE3EC,0xE3E5,0xE3E6,0xE3DD,0xDC64,0xDCF6)))      # after a lookup his x and the coin's cell are what the lookup found (a caller's set that says otherwise is a case that doesn't exist)
    COIN=[(3,[0xC2])]
    cls(A,COL,(0xE3F9,0xE3F9),only=[(X,[0])]);cls(5,COL,(0xE3FB,0xE41B),(0x9BE1,0x9BF5),only=[(X,[0])])
    ROW5=[[0x30],[0x50],[0x70],[0,0x10,0x20,0x40,0x60],[v for v in range(256) if v not in(0,0x10,0x20,0x30,0x40,0x50,0x60,0x70)]]
    cls(A,ROW5,(0xE418,0xE41A),only=[(X,[0])]);cls(2,ROW5,(0xE41A,0xE41B),only=[(X,[0])]);cls(Y,ROW5,(0xE41B,0xE41B),only=[(X,[0])])
    cls(5,COL,(0xE41D,0xE41D),only=[(A,[0xC2]),(X,[0])]);cls(2,ROW,(0xE41D,0xE41D),only=[(A,[0xC2]),(X,[0])])
    cls(5,COL,(0xE41F,0xE431),only=COIN+[(X,[0])]);cls(2,ROW,(0xE41F,0xE431),only=COIN+[(X,[0])])
    AT=[(0xDCC4,0xDCC9),(0xDD01,0xDD04),(0xDD0A,0xDD1A),(0xDD76,0xDD83),(0xDD95,0xDDAC),(0xDE05,0xDE05),(0xDE1C,0xDE20),(0xDFA1,0xDFAF),(0xDEBD,0xDEC3)]      # with the short tests that are read in place
    k5=cls(5,COL,*AT,only=COIN);k2=cls(2,ROW,*AT,only=COIN)
    add('edrop %d 134'%0xDC64)      # his x is any at the start of the block test (else rows of the very first step stay in it)
    add('inline %d'%0xDE1C);add('live %d 2'%0xE41D)      # the tile is split at its load (E41B), so that the row knows the cell
if 'C' in opt:      # a block that is hit and put back is never one of the 19 coin cells: its row and column go together (03E4 with 03E6, 03E5 with 03E7), so the coin cells hold 00 or C2 only
    for c in COINS: top(c,[0,0xC2])
    SOLID=E&~(1|1<<0xC2);HEAD=[0,7,0xE];LOWB=list(R(0,0xF))+list(R(0xD0,0xDF))
    ROWS=[[0x30],[0x50,0x70],[0x40,0x60,0x80],[0,0x10,0x20],[v for v in range(256) if v not in(0,0x10,0x20,0x30,0x40,0x50,0x60,0x70,0x80)]]
    cls(2,ROWS,(0xE41D,0xE41D),only=[(A,SOLID),(X,[0]),(4,HEAD)]);cls(2,ROWS,(0xE41F,0xE41F),only=[(3,SOLID),(X,[0]),(4,HEAD)])
    cls(2,ROWS,(0xE421,0xE431),only=[(3,SOLID),(X,[0]),(Y,HEAD)]);cls(2,ROWS,(0xDFA1,0xDFAF),only=[(3,SOLID),(Y,HEAD)])
    cls(2,ROWS,(0xDCC4,0xDCE7),only=[(3,SOLID)]);k=cls(2,ROWS,(0xBCED,0xBD4B));add('variant %d %d'%(0xBCED,k))
    cls(X,[],(0xBD02,0xBD0D),exact=1)      # which of the two places the block takes: row and column are written one after the other
    free=lambda v:[b for b in LOWB if not(v==0x30 and 5<=b<=9 or v in(0x50,0x70) and 4<=b<=10)]
    add('keep 1760 '+' '.join(str(int(t,16)) for t in open(__import__('os').path.join(__import__('os').path.dirname(__import__('os').path.abspath(__file__)),'routines.txt')).read().split()))
    for i in(0,1):
        p,q=0x3E4+i,0x3E6+i;f=' '.join('%d %s'%(v,H(free(v))) for v in range(0,0xD0,0x10))
        add('carry %d %d'%(p,q));add('track %d %d'%(p,q));add('canon %d %d %s'%(p,q,f))
        for k in ([k for k,_ in KS] if ENDS else [0]): add('alsopair %d %d %d 0 %s'%(k,p,q,H([0])))
        add('keep %d '%p+' '.join(str(x) for x in(0x8057,0x8082,0x810E,0x8138,0x8212,0xAEDC,0xAEEA,0xB04A,0xB069,0xB0E6,0xB0E9,0xB245,0xB269,0xBCED,0xBED4,0xDC64)))
        cls(p,ROWS,(0xBEDD,0xBEF4),only=[(X,[i])]);first(p,[0]);first(q,[0]);first(0x3E8+i,[0])
if 'V' in opt: top(0x398,E)      # 0398 may hold anything (the list's digits and tiles reach it)
if 'U' in opt:      # a digit 01 on 0398 puts an object of kind 2F into the first empty place (C21B-C22D, B91E-B948): places 0-4 may be taken, place 5 never is
    for i in R(0,4): top(0xF+i,[0,1]);top(0x16+i,[0,0x2F]);first(0xF+i,[0]);first(0x16+i,[0])
    k=cls(0x13,[],(0xC047,0xC050),exact=1,only=[(X,[4])]);add('variant %d %d'%(0xC047,k))
    k=cls(0x398,[[1],rest([1])],(0xAF03,0xAF0E),(0xC047,0xC05E),(0xC06A,0xC06A),(0xC0CC,0xC0D4),(0xC12F,0xC14D),(0xC216,0xC22D),(0xC882,0xC88F));add('variant %d %d'%(0xC047,k))
    top(6,gettop(6)|1<<0x1C|1<<0x1E|1<<0x4B);cls(1,[],(0xE329,0xE387),exact=1,only=[(6,[0x1C,0x20])]);add('live %d 2'%0xD6FA);add('live %d 2'%0xD6FE);k=cls(1,[],(0xD73E,0xD7C3),exact=1);add('variant %d %d'%(0xD73E,k))      # a fireball can touch the new object: D73E leaves at once for kinds from 15 on, D7C3
    cls(X,[],(0xC222,0xC22D),exact=1)
    for c in (0xC26C,0xB91E,0xB94B):
        k=cls(X,[],(c,c),exact=1);add('variant %d %d'%(c,k))      # which place it is
    add('live %d 2'%0xC888);add('pcut %d %d'%(0xC222,0x300));add('pcut %d %d'%(0x80D5,0x300));cls(X,[[0x94],rest([0x94])],(0x8F47,0x8F51))      # the digit that falls on 0398 (X = 94) apart from all others, so that only there its value matters
if 'G' in opt: top(0x300,[0,5,6,7]+list(R(0xA,0xE2)))      # the list may get as long as 226 bytes: its end byte is then at 03E3, the last cell before the blocks
if 'E' in opt:      # a hit from below takes the coin above the block: his x, the column and the coin's cell are known together there too
    COL6=[[c] for c in R(4,10)]+[[v for v in range(256) if not 4<=v<=10]];UP=[0x40,0x60,0x80];DN=[0x30,0x50,0x70]
    cls(5,COL,(0xE41D,0xE41D),only=[(A,SOLID),(X,[0]),(4,HEAD),(2,UP)]);cls(5,COL,(0xE41F,0xE41F),only=[(3,SOLID),(X,[0]),(4,HEAD),(2,UP)])
    cls(5,COL,(0xE421,0xE431),only=[(3,SOLID),(X,[0]),(Y,HEAD),(2,UP)]);cls(5,COL,(0xDFA1,0xDFAF),only=[(3,SOLID),(Y,HEAD),(2,UP)])
    cls(6,COL6,(0xDCC4,0xDCE4),only=[(3,SOLID),(2,UP)]);cls(6,COL6,(0xDCE7,0xDCE7),only=[(2,DN)])
    k=cls(6,COL6,(0xBCED,0xBD83),(0xBD9B,0xBD9B),(0xBE02,0xBE02),(0xBE1F,0xBE28),only=[(2,UP)])
    for p in (0xBCED,0xBD9B,0xBE02,0xBE1F): add('variant %d %d'%(p,k))
    cls(A,ROW5,(0xBE2A,0xBE2C));cls(2,ROW5,(0xBE2C,0xBE2D));cls(Y,ROW5,(0xBE2D,0xBE2D))
    add('live %d 2'%0xBE2F);cls(A,[[0xC2],[v for v in range(256) if v!=0xC2]],(0xBE2F,0xBE31))
    for c,q in ((6,COL6),(2,ROW)): cls(c,q,(0xBE2F,0xBE31),only=[(A,[0xC2])]);cls(c,q,(0xBE33,0xBE35))
    add('pcut %d %d'%(0xDCE4,0x86));add('live %d 2'%0xDCE2);add('readtight %d'%0x784)      # a block is hit only while its timer 0784 is 00 (DCDF)
if 'E' in opt:      # his move of a step (BF0F, X = 0): the page 006D changes only if x wraps, so steps to the left and to the right stay apart
    MID=[v for v in range(256) if v not in(0,0xFF)];POS=R(0,0x7F);NEG=R(0x80,0xFF)
    cls(A,[POS,NEG],(0xBF23,0xBF29),only=[(X,[0])]);cls(0,[POS,NEG],(0xBF25,0xBF46),only=[(X,[0])]);cls(2,[[0],[0xFF],MID],(0xBF2E,0xBF46),only=[(X,[0])]);cls(Y,[[0],[0xFF],MID],(0xBF2C,0xBF2C),only=[(X,[0])])
    k=cls(0x57,[R(0x20,0x28),R(0,0x1F),R(0xD8,0xDF),R(0xE0,0xFF),R(0x29,0xD7)],(0xBF0F,0xBF40),only=[(X,[0])]);add('variant %d %d'%(0xBF0F,k))      # speed, top bit of the fraction before and after, carry: together they say 2.5 px at most
    HL=[R(0x80,0xFF),R(0,0x7F)];cls(0x400,HL,(0xBF2E,0xBF34),only=[(X,[0])]);cls(A,HL,(0xBF34,0xBF34),only=[(X,[0])]);cls(A,[[0],[1],R(2,255)],(0xBF3A,0xBF3B),only=[(X,[0])])
if 'E' in opt:      # the test against the edges of the picture says nothing for x in 01..C7 (page 0): so his x is not put back to 00 or EF there
    k=cls(0x86,[R(1,0xC7),[0]+list(R(0xC8,0xFF))],(0xF1F6,0xF1F6),(0xB000,0xB005),only=[(X,[0])]);add('variant %d %d'%(0xF1F6,k))
if 'E' in opt: SPL=[[6],[0xB],rest([6],[0xB])];add('live %d 2'%0xB04C);cls(0xE,SPL,(0xB04C,0xB04C),(0x8E04,0x8E16));cls(A,SPL,(0xB04C,0xB04C),(0x8E04,0x8E04))      # the jump by play state (B04C): 06 goes to 91CD, only 0B (dying) to B269 and B0E9, and there the block test DC64 leaves at once
PSN=[]
def psum(name,terms,src):      # a sum: terms = [(cell, number of its function)], src = names of the sums it may come from (-1 = the row's own sets)
    PSN.append((name,terms,src));return len(PSN)-1
def pat(name,*ranges): add('pat %d %s'%([x[0] for x in PSN].index(name),' '.join('%d %d'%r for r in ranges)))
ALLP=(0x8000,0xFFF9)
if 'D' in opt:      # the sums: S_b for the windows b..b+2, Z_a, Y_b for his place (NOTES.md)
    top(0x784,R(0,16));top(0x787,R(0,24))
    for c in (0x112,0x113): top(c,[0]);first(c,[0])
    WC=68      # a coin: 56 for its 14 bytes, 11 for the clocks of one step, 1 to spare (so that a window without the coin never looks valid, DE22)
    f=['0 '*256,' '.join(str(4*v) for v in range(256)),' '.join(str(WC) if v==0xC2 else '0' for v in range(256)),' '.join(str(96-6*v) for v in range(256)),' '.join(str(24-v) for v in range(256)),
       ' '.join(str(4*((v-1)&7)) for v in range(256)),' '.join(str(16*v) for v in range(256)),' '.join(str(-16*v) for v in range(256)),' '.join('41' if v==0xC2 else '0' for v in range(256)),
       ' '.join('8' if v>127 else '0' for v in range(256)),' '.join('-8' if v>127 else '0' for v in range(256)),' '.join(str(16-v) for v in range(256))]      # place in 1/16 px with the top bit of the fraction 0400: a step moves him 40 at most (speed 28), a coin is 41, the timer 0784 pays for the push of 1 px after a hit
    IF=lambda t:' '.join('1' if t(v) else '0' for v in range(256))
    if 'U' in opt: f+=[IF(lambda v:v!=0),IF(lambda v:v==1),IF(lambda v:v==0xC2),IF(lambda v:v<0x98),IF(lambda v:v<=0x94),IF(lambda v:v<=0x95),IF(lambda v:v<=0x96),IF(lambda v:v!=0x2F),IF(lambda v:v<=0x98)]      # 12..20
    for x in f: add('pfn '+x)
    COLS={c:[x for x in COINS if x&15==c] for c in R(4,10)}
    T={b:WC*sum(len(COLS[c]) for c in R(b,b+2))+148 for b in R(4,8)}
    WIN={b:[(x,2) for c in R(b,b+2) for x in COLS[c]]+[(0x784,3),(0x787,4),(9,5)] for b in R(4,8)}
    for b in R(4,8): psum('S%d'%b,[(0x300,1)]+WIN[b],['S%d'%b,'X%d'%b,'A%d'%b,-1])
    for a in R(4,7): psum('Z%d'%a,[(0x86,6),(0x400,9),(0x784,11)]+[(x,8) for c in (a+1,a+2) for x in COLS[c]],['Z%d'%a,'ZA%d'%a,-1])
    for b in R(7,10): psum('Y%X'%b,[(0x86,7),(0x400,10),(0x784,11)]+[(x,8) for c in (b-1,b-2) for x in COLS[c]],['Y%X'%b,'YA%X'%b,-1])
    for b in R(4,8):
        w=WIN[b]
        psum('X%d'%b,[(X,1)]+w,['X%d'%b,'S%d'%b,'M%d'%b]);psum('M%d'%b,[(2,1)]+w,['M%d'%b,'X%d'%b])      # the length in X, in 02 (8F11)
        psum('I%d'%b,[(Y,1)]+w,['I%d'%b,'S%d'%b,'N%d'%b]);psum('N%d'%b,[(1,1)]+w,['N%d'%b,'I%d'%b])      # in Y, in 01 (8A6D, 8A97)
        psum('A%d'%b,[(A,1)]+w,['A%d'%b,'S%d'%b,'I%d'%b])      # in A (863F, 8A26)
    if 'H' in opt:      # the same windows without the coins of row 3 (0535-0539; they stay in the list with weight 0): P_b with its helpers Q (X), O (02), J (Y), K (01), B (A)
        T6=WC*6+148
        for b in R(4,8):
            w=[(c,0 if 0x535<=c<=0x539 else f) for c,f in WIN[b]]
            psum('P%d'%b,[(0x300,1)]+w,['P%d'%b,'Q%d'%b,'B%d'%b,-1])
            psum('Q%d'%b,[(X,1)]+w,['Q%d'%b,'P%d'%b,'O%d'%b]);psum('O%d'%b,[(2,1)]+w,['O%d'%b,'Q%d'%b])
            psum('J%d'%b,[(Y,1)]+w,['J%d'%b,'P%d'%b,'K%d'%b]);psum('K%d'%b,[(1,1)]+w,['K%d'%b,'J%d'%b])
            psum('B%d'%b,[(A,1)]+w,['B%d'%b,'P%d'%b,'J%d'%b])
    if 'U' in opt:
        w=[(0xF+i,12) for i in R(0,4)]+[(0x398,13)]+[(c,14) for c in COINS if c<0x540]
        psum('U',[(0x300,15)]+w,['U','UX','UA',-1]);psum('UX',[(X,15)]+w,['UX','U','UM','U2']);psum('UM',[(2,15)]+w,['UM','UX'])
        psum('UI',[(Y,15)]+w,['UI','U','UJ']);psum('UJ',[(Y,20)]+w,['UJ','UI','UN']);psum('UN',[(1,20)]+w,['UN','UJ'])      # between 8A8B and 8A8F Y and 01 are one more than the length
        psum('UA',[(A,15)]+w,['UA','U','UI'])
        psum('U0',[(X,16)]+w,['U0','UM']);psum('U1',[(X,17)]+w,['U0']);psum('U2',[(X,18)]+w,['U1'])      # digits
        w=[(0x784,3),(0x787,4),(9,5)]      # V: the length and the timers alone, in a run without a coin (0773 = 00): so that such a run is known to stay short, also when two blocks are put back
        psum('V',[(0x300,1)]+w,['V','VX','VA',-1]);psum('VX',[(X,1)]+w,['VX','V','VM']);psum('VM',[(2,1)]+w,['VM','VX'])
        psum('VI',[(Y,1)]+w,['VI','V','VN']);psum('VN',[(1,1)]+w,['VN','VI']);psum('VA',[(A,1)]+w,['VA','V','VI'])
        for i in R(0,4): psum('R%d'%i,[(0xF+i,12),(0x16+i,19)],['R%d'%i,-1])
    for a in R(4,7): psum('ZA%d'%a,[(A,6)]+PSN[5+a-4][1][1:],['ZA%d'%a,'Z%d'%a])
    for b in R(7,10): psum('YA%X'%b,[(A,7)]+PSN[9+b-7][1][1:],['YA%X'%b,'Y%X'%b])
    NUM={x[0]:i for i,x in enumerate(PSN)}
    for name,t,src in PSN: add('psum %s %d 0 %s %d %s'%(name,len(t),' '.join('%d %d'%x for x in t),len(src),' '.join(str(NUM.get(x,x)) for x in src))+(' %d %s'%(0x773,H([0])) if name[0]=='V' else ' -1'))
    for name,_,_ in PSN:
        if name[0]=='R': pat(name,ALLP);continue
        if name in('V','VX','VM','VI','VN','VA'): pat(name,*{'V':[ALLP],'VX':[(0x8F20,0x8F3C),(0x8F47,0x8F5B)],'VM':[(0x8F3B,0x8F45)],'VI':[(0x8A8B,0x8A8C),(0x8A97,0x8A99),(0x8ACD,0x8B07),(0x8A8F,0x8A90)],'VN':[(0x8A9B,0x8ACB)],'VA':[(0x8A91,0x8A94),(0x863F,0x863F),(0x8A23,0x8A26)]}[name]);continue
        if name[0]=='U': pat(name,*{'U':[ALLP],'UX':[(0x8F20,0x8F3C),(0x8F5B,0x8F5B)],'UM':[(0x8F3B,0x8F45)],'UI':[(0x8A8B,0x8A8B),(0x8A90,0x8A90)],'UJ':[(0x8A8C,0x8A8C),(0x8A97,0x8A99),(0x8ACD,0x8B07),(0x8A8F,0x8A8F)],'UN':[(0x8A9B,0x8ACB)],'UA':[(0x8A91,0x8A94),(0x863F,0x863F),(0x8A23,0x8A26)],'U0':[(0x8F47,0x8F58)],'U1':[(0x8F59,0x8F59)],'U2':[(0x8F5A,0x8F5A)]}[name]);continue
        k=name[:2] if len(name)==3 and name[:2] in('ZA','YA') else name[0]      # YA is the sum for column A, YA7.. are the helpers
        k={'P':'S','Q':'X','O':'M','J':'I','K':'N','B':'A'}.get(k,k)
        pat(name,*{'S':[ALLP],'Z':[ALLP],'Y':[ALLP],'X':[(0x8F20,0x8F3C),(0x8F47,0x8F5B)],'M':[(0x8F3B,0x8F45)],'I':[(0x8A8B,0x8A8C),(0x8A97,0x8A99),(0x8ACD,0x8B07),(0x8A8F,0x8A90)],'N':[(0x8A9B,0x8ACB)],
                   'A':[(0x8A91,0x8A94),(0x863F,0x863F),(0x8A23,0x8A26)],'ZA':[(0xBF3E,0xBF40),(0xDF79,0xDF79)],'YA':[(0xBF3E,0xBF40),(0xDF79,0xDF79)]}[k])
    add('inline %d'%0x8A97)      # the checker never hands a limit on a sum with a register over at a call or a return (untouched, typed_step.rt): I_b passes 8A97 only if it is read in place
    add('ptrack %d %d %d'%(0x784,0x787,9));add('readsmall 9')      # after a return: the smaller of the two sets, the caller's or the routine's
    for p in (0x8A92,0x8A24,0xBF3E): add('pcut %d %d'%(p,A));add('pbig %d %d'%(p,p))
    cls(A,[[1],[0xFF],[v for v in range(256) if v not in(1,0xFF)]],(0xDF66,0xDF77));add('pcut %d %d'%(0xDF77,0x86));add('pbig %d %d'%(0xDF77,0xDF77))      # a push by a wall: one px
    add('pcut %d %d'%(0xDE1C,0x86));add('pbig %d %d'%(0xDE20,0xDE20));add('pbig %d %d'%(0xDCE7,0xDCE7))
    for p in (0xDC64,0xDCF6): add('segment %d %d -1 %s'%(p,0xDE05,H([])));add('segend %d %d %d'%(p,0xDCE4,0xDF4B))      # the block test ends where a coin is taken, a block is hit or he is pushed: so it writes no byte of a sum and one version serves all tags
    CH='8057 8082 810E 8212 84C3 85F1 89E1 8A61 8A6B 8A6D 8A97 8F06 8F11 9131 AEDC AEEA AF01 AF93 B04A B069 B0E6 B0E9 B206 B21F B269 B329 B35A B36D B376 B3AC B74F BB51 BBFE BC27 BCED BD9B BE02 BE1F BED4 BF09 BF0F DF4B'+(' C26C B91E' if 'U' in opt else '')
    p=' '.join(str(int(x,16)) for x in CH.split());add('pcarry '+p);add('ptagged '+p)
    if 'U' in opt: add('segment %d %d -1 %s'%(0xC047,0xC222,H([])))      # a place's routine ends where the event begins: so it writes no byte of a sum and serves all kinds of runs
    if 'U' in opt: add('pcarry '+' '.join(str(x) for x in (0xC047,0xB624,0xB689,0xD6D9,0xD73E)))      # the fireballs' routines know R_i (a taken place has kind 2F), without the kind of the run
    SN=[NUM['S%d'%b] for b in R(4,8)]
    add('ptagat %d %d %s %s'%(0x80DB,0x773,H([0]),' '.join(['%d %d'%(NUM['S%d'%b],T[b]+39) for b in R(4,8)]+(['%d %d'%(NUM['P%d'%b],T6+39) for b in R(4,8)] if 'H' in opt else []))))
    for p,d in ((0xDE22,56),(0xBE37,112)): add('ptagat %d -1 %s %s'%(p,H([]),' '.join(['%d %d'%(NUM['S%d'%b],T[b]+11-WC-(d-56)) for b in R(4,8)]+(['%d %d'%(NUM['P%d'%b],T6+11-WC-(d-56)) for b in R(4,8)] if 'H' in opt else []))))      # BE37: still to come 14 bytes for the coin and 14 for the broken block
    k7=cls(0x773,[[6],[0]],(0xB15D,0xB1DC),(0xAEF6,0xAF92),(0x8150,0x8181),(0x8057,0x8057),(0xB74F,0xB7A3),(0x89E1,0x8A38),(0x8F06,0x8F5E),(0xBC27,0xBC48),(0xBED4,0xBF01),(0xBE05,0xBE1E),(0xBE40,0xBE40),(0xBD9E,0xBDE7),(0xBD75,0xBD83),(0xDCE7,0xDCE7),(0xDCF6,0xDCF6),(0xDE05,0xDE25),(0xDF4B,0xDF8A))
    for p in (0xAF01,0xB74F,0x89E1,0x8F06,0x8F11,0xBC27,0xBED4,0xDF4B): add('variant %d %d'%(p,k7))      # a coin was taken in this step (0773 = 06) or not
    k1=cls(0x301,[[0],R(1,255)],(0xDCE7,0xDCE7),(0xDCF6,0xDCF6),(0xDE05,0xDE25),(0xBBFE,0xBC48),(0x8F06,0x8F5E))      # the list is empty or not (after a hit in the same step)
    for p in (0xBBFE,0xBC27,0x8F06,0x8F11): add('variant %d %d'%(p,k1))
    unedrop([0x301,0x773],[0xBBFE,0xBC27,0x8F06,0x8F11,0xB74F,0x89E1,0xBED4,0xAF01,0xDF4B])
    C8=[v for v in range(256) if v%8==0];kc=cls(9,[C8,[v for v in range(256) if v%8]],(0x89E7,0x8A38),(0xAF3B,0xAF92),(0x8178,0x8181),(0x8057,0x8057),(0x8082,0x8119))
    add('variant %d %d'%(0x8082,kc));add('variant %d %d'%(0x810E,kc));unedrop([9],[0x8082,0x810E])
    cls(X,[R(8,255),[7],[5,6],[4],R(0,3)],(0x810E,0x8117))      # in the loop over the timers each one is counted once
    drop('widen 134 ');add('widen 134 2 %s %s'%(H(R(0x33,0xAD)),H(E)))
open(out,'w').write('\n'.join(L)+'\n')
