"""fallen3.py: like fallen2.py (what pairs of bytes know about a Mario below the first ground row), with groups that a book can keep apart.
 fall=1   speed exactly 4.00 is a group of its own (the one who fell through B5 -> B9 -> BD -> C1)
 force=1  apart by the force 070A (90 | 60 70)
 frac=N   0433 in N equal parts for speeds 01..04 (1 = not apart)
 third=1  a third pair (00CE,0433)
 knock= stomp=  as before. Result: what bad things the pairs still allow. [CALCULATED]"""
import sys,collections
opt=dict(x.split('=') for x in sys.argv[1:]);on=lambda k,d='1':opt.get(k,d)=='1'
FALL,FORCE,THIRD,KNOCK,STOMP=on('fall'),on('force'),on('third','0'),on('knock'),on('stomp');FR=int(opt.get('frac','1'))
A=collections.defaultdict(set);B=collections.defaultdict(set);C=collections.defaultdict(set);ch=[True]
KL=lambda dn:('90' if dn==0x90 else '67') if FORCE else 'x'
DNS={'90':(0x90,),'67':(0x60,0x70),'x':(0x60,0x70,0x90)};UPK={'90':(0x28,),'67':(0x20,0x1E),'x':(0x20,0x1E,0x28)}
def grp(k,v):
    if FALL and v==0x400: return k+' fall'
    if FR>1 and 0x100<=v<0x500: return '%s part%d'%(k,(v&255)*FR>>8)
    return k
def add(k,y,v):
    g=grp(k,v);h=v>>8;f=v&255
    for S,i,x in ((A,(g,y),h),(B,(g,h),f),(C,(g,y),f)):
        if x not in S[i]: S[i].add(x);ch[0]=True
add(KL(0x90),0xB5,0x400)
for v0,dn in ((-0x400,0x70),(-0x400,0x60),(-0x500,0x90)): add(KL(dn),0xC0,v0)
bad=collections.Counter();ex={}
def note(t,x): bad[t]+=1;ex.setdefault(t,x)
while ch[0]:
    ch[0]=False
    for (g,y) in list(A):
        k=g.split()[0]
        for h in list(A[g,y]):
            for fr in list(B[g,h]):
                if THIRD and fr not in C[g,y]: continue
                v=(h<<8)+fr
                for f in DNS[k]+(UPK[k] if h<0 else ()):
                    w=v+f
                    if w>=0x400 and (w&255)>=0x80: w=0x400
                    for c in ((0,1) if fr else (0,)):
                        z=y+h+c
                        if z<0xB1 or (w>=0 and (0xB0<=z<=0xB4 or 0xC0<=z<=0xC4)): continue
                        s='%s %02X/%02X.%02X +%02X -> %02X/%02X.%02X'%(g,y,h&255,fr,f,z,w>>8&255,w&255)
                        if w>>8==5: note('speed 05',s)
                        if z>=0xC5: note('height C5 or more',s);continue
                        if w<0 and 0xBE<=z<=0xCD: note('rising with the head in row B0',s)
                        add(k,z,w)
                        if STOMP and w>=0x100: add(k,z,-0x400+(w&255))
                        if KNOCK and w<0 and (z&15)>=4 and z<=0xBD: add(k,z,0x100+(w&255))
print(opt,'|',dict(bad) or 'nothing bad');[print('   ',t,x) for t,x in ex.items()]
if on('show','0'):
    for g in sorted({g for g,_ in A}):
        print('  ',g,'height: speeds  ',' '.join('%02X:%s'%(y,','.join('%02X'%(x&255) for x in sorted(A[g,y]))) for (q,y) in sorted(A) if q==g))
        print('  ',g,'speed: fractions',' '.join('%02X:%d(%02X-%02X)'%(h&255,len(B[g,h]),min(B[g,h]),max(B[g,h])) for (q,h) in sorted(B) if q==g))
