"""fallen2.py: the same Mario as in fallen.py, but known only through pairs, as a book knows him: (00CE,009F) and (009F,0433), optionally apart by the force 070A (90 | 60 70) and optionally with a third pair (00CE,0433). Everything the pairs allow is taken as possible, until nothing new comes. [CALCULATED]
Options: force=0|1 (apart by 070A), third=0|1, knock, stomp"""
import sys,collections
opt=dict(x.split('=') for x in sys.argv[1:]);on=lambda k,d='1':opt.get(k,d)=='1'
FORCE,THIRD,KNOCK,STOMP=on('force'),on('third','0'),on('knock'),on('stomp')
UPS=(0x20,0x1E,0x28)
A=collections.defaultdict(set);B=collections.defaultdict(set);C=collections.defaultdict(set)      # (class, height) -> speeds | (class, speed) -> fractions | (class, height) -> fractions
ch=[True]
def add(k,y,v):
    h=v>>8;f=v&255
    for S,i,x in ((A,(k,y),h),(B,(k,h),f),(C,(k,y),f)):
        if x not in S[i]: S[i].add(x);ch[0]=True
KL=lambda dn:('90' if dn==0x90 else '67') if FORCE else 'x'
DNS={'90':(0x90,),'67':(0x60,0x70),'x':(0x60,0x70,0x90)}
UPK={'90':(0x28,),'67':(0x20,0x1E),'x':UPS}
add(KL(0x90),0xB5,0x400)
for v0,dn in ((-0x400,0x70),(-0x400,0x60),(-0x500,0x90)): add(KL(dn),0xC0,v0)
bad=collections.Counter();ex={}
def note(t,*x):
    bad[t]+=1;ex.setdefault(t,x)
n=0
while ch[0]:
    ch[0]=False;n+=1
    for (k,y) in list(A):
        for h in list(A[k,y]):
            for fr in list(B[k,h]):
                if THIRD and fr not in C[k,y]: continue
                v=(h<<8)+fr
                for f in DNS[k]+(UPK[k] if h<0 else ()):
                    w=v+f
                    if w>=0x400 and (w&255)>=0x80: w=0x400
                    for c in ((0,1) if fr else (0,)):
                        z=y+h+c
                        if z<0xB1 or (w>=0 and (0xB0<=z<=0xB4 or 0xC0<=z<=0xC4)): continue
                        s='%s %02X/%02X.%02X +%02X -> %02X/%02X.%02X'%(k,y,h&255,fr,f,z,w>>8&255,w&255)
                        if w>>8==5: note('speed 05',s)
                        if z>=0xC5: note('height C5 or more',s);continue
                        if w<0 and 0xBE<=z<=0xCD: note('rising with the head in row B0',s)
                        add(k,z,w)
                        if STOMP and w>=0x100: add(k,z,-0x400+(w&255))
                        if KNOCK and w<0 and (z&15)>=4 and z<=0xBD: add(k,z,0x100+(w&255))
print(opt,'rounds',n,'|',dict(bad) or 'nothing bad');[print('   ',t,x[0]) for t,x in ex.items()]
if on('show','0'):
    for k in sorted({k for k,_ in A}):
        print('  force',k,'height: speeds  ',' '.join('%02X:%s'%(y,','.join('%02X'%(x&255) for x in sorted(A[k,y]))) for (q,y) in sorted(A) if q==k))
        print('  force',k,'speed: fractions',' '.join('%02X:%d(%02X-%02X)'%(h&255,len(B[k,h]),min(B[k,h]),max(B[k,h])) for (q,h) in sorted(B) if q==k))
