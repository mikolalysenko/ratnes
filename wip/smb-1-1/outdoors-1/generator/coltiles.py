"""coltiles.py: the 13 map tiles of every column 0-66 of 1-1: columns 0-23 from the map after the first step of play (start-map.txt, RUN), later ones from the column buffer 06A1-06AD of the loader's own states (chain2c.txt). cellsets(LO,HI) -> {cell: set of tiles} while the loader goes from state index LO to HI (4 x column + step); cell address of row r, column c: 0500 + 10r + (c mod 16) + D0 for c mod 32 >= 16"""
import sys;sys.dont_write_bytecode=True
import loadertab
PIECES={'a':(96,128),'b':(128,225),'c':(225,265),      # first and last loader state (4 x column + step) of a piece; the cuts at phase 7 (even columns): there the camera has only three values
        'a1':(96,129),'b1':(129,153),'b2':(153,193),'n':(193,225)}
def state(o):      # column, phase 071F, 06A0, label of the generator (phases (3)(2,7)(1,6)(0,4)(5,8))
    L=o//4;p={0:0,1:7,2:6,3:5}[o%4] if L%2==0 else {0:4,1:3,2:2,3:1}[o%4];return L,p,L%32,{3:0,2:1,7:1,1:2,6:2,0:3,4:3,5:4,8:4}[p]
G_=lambda p:0 if p==0 else 16 if p<=4 else 32
FB_=lambda p:-8 if p==0 else 3*p
def cam(o):      # the camera at a loader state (proof/camera/FACTS.md): least value, and how much 073D adds to it at the end of a step
    L,p,_,_=state(o);return 16*L+G_(p)-384,23-FB_(p)
def order(s): return 4*(16*s[0x725]+s[0x726])+((8-s[0x71F])%4)
def table():
    LC,LS,*_=loadertab.tables('chain2c.txt');D={}
    M={int(l.split()[0],16):int(l.split()[1],16) for l in open('start-map.txt')}
    for c in range(24):
        for r in range(13): D[c,r]={M[0x500+16*r+c%16+(0xD0 if c%32>=16 else 0)]}
    for s in LS:
        c=16*s[0x725]+s[0x726]
        if 24<=c<=67 and s[0x71F] in ((7,6,5) if c%2==0 else (3,2,1)):
            for r in range(13): t=s[0x6A1+r];D.setdefault((c,r),set()).add(t if t>=(0x10,0x51,0x88,0xC0)[t>>6] else 0)      # the loader puts 00 into the map for background tiles (below 10/51/88/C0)
    return D
def cell(c,r): return 0x500+16*r+c%16+(0xD0 if c%32>=16 else 0)
def cellsets(lo,hi,D=None):      # column c is drawn in the step that leads to state 4c+1
    D=D or table();S={}
    for j in range(32):
        cs=[c for c in range(j,68,32) if 4*c+1<=hi or c<24];old=[c for c in cs if 4*c+1<=lo or c<24]
        use=([max(old)] if old else [])+[c for c in cs if c not in old]
        for r in range(13):
            z=set() if old else {0}
            for c in use: z|=D[c,r]
            S[cell(j,r)]=z
    return S
if __name__=='__main__':
    D=table();print('columns with more than one tile in a row:',sorted({c for (c,r),v in D.items() if len(v)>1}))
    T={int(l.split()[0],16):{int(x,16) for x in l.split()[1:]} for l in open('tiles-o1.txt')}
    for n,lo,hi in (('all',96,265),('a',96,128),('b',128,225),('c',225,265)):
        S=cellsets(lo,hi,D);bad=[(('%03X'%c),sorted(S[c]-T[c])) for c in S if S[c]-T[c]];less=[c for c in S if T[c]-S[c]]
        hitc={c:sorted('%02X'%t for t in S[c] if t and t<(0x10,0x61,0x88,0xC4)[t>>6]) for c in S};
        print(n,'outside tiles-o1.txt:',bad[:6],'narrower cells',len(less),'| can be hit above the ground:',{'%03X'%c:v for c,v in hitc.items() if v and (c-0x500)%0xD0<0xB0},'| ground cells not 54:',sorted('%03X'%c for c in S if (c-0x500)%0xD0>=0xB0 and S[c]!={0x54}))
